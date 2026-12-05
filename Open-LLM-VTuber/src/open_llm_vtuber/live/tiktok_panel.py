"""
TikTok Live control panel.

Routes:
- GET  / , /studio, /tiktok    Khin Studio: one left panel (TikTok, chat, settings, music)
                               and a live preview of the avatar (portrait/landscape, zoom).
- GET  /classic                The original Open-LLM-VTuber web UI.
- GET/POST /studio/api/view    Avatar view settings (zoom, position, caption, background...).
- GET/POST /studio/api/persona Khin's personality mode (live/persona_modes.py).
- GET  /tiktok/api/status      Connection state and recent live events (JSON).
- POST /tiktok/api/connect     Start reading a TikTok live: {"username": "..."}.
- POST /tiktok/api/disconnect  Stop reading the TikTok live.
- GET  /live                   The avatar page, switched to the proxy connection so
                               replies to TikTok comments play here (use in OBS).
- GET  /tiktok/api/music       Song request state (?player=1 from the /live player).
- POST /tiktok/api/music/...   settings, request, skip, pause, remove, ended, failed.
"""

import asyncio
import json
import os
import re
from urllib.parse import quote
from typing import Any, Dict, Optional

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from loguru import logger
from pydantic import BaseModel

from ..config_manager.live import TikTokLiveConfig
from . import persona_modes, studio_settings
from .screen_share import SCREEN
from .song_request import SONGS
from .tiktok_live import TIKTOKLIVE_AVAILABLE, TikTokLivePlatform


class ConnectRequest(BaseModel):
    username: str


class TikTokManager:
    """Owns the single running TikTok live client inside the server process."""

    def __init__(self, config: TikTokLiveConfig, proxy_url: str, proxy_enabled: bool):
        self.config = config
        self.proxy_url = proxy_url
        self.proxy_enabled = proxy_enabled
        self.platform: Optional[TikTokLivePlatform] = None
        self.task: Optional[asyncio.Task] = None
        # Serializes connect/disconnect so clicks from several panel tabs can never
        # leave two readers running (every comment would then be answered twice).
        self._lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    async def connect(self, username: str) -> None:
        async with self._lock:
            p = self.platform
            if (
                self.running
                and p is not None
                and p.username.lower() == username.lower()
                and p.state in ("connecting", "live", "offline")
            ):
                logger.info(f"TikTok panel: @{username} is already being read, not starting a second reader")
                return
            await self._stop()
            self.platform = TikTokLivePlatform(
                username=username,
                greet_interval_seconds=self.config.greet_interval_seconds,
                max_comment_age_seconds=self.config.max_comment_age_seconds,
                max_pending_comments=self.config.max_pending_comments,
                proxy_url=self.proxy_url,
            )
            self.task = asyncio.create_task(self.platform.run())
            logger.info(f"TikTok panel: started reading live of @{self.platform.username}")

    async def disconnect(self) -> None:
        async with self._lock:
            await self._stop()

    async def _stop(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await asyncio.wait_for(self.task, timeout=10)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass
        self.task = None

    def status(self) -> dict:
        p = self.platform
        return {
            "available": TIKTOKLIVE_AVAILABLE,
            "proxy_enabled": self.proxy_enabled,
            "running": self.running,
            "username": p.username if p else "",
            "state": p.state if p else "idle",
            "events": list(p.feed) if p else [],
            "default_username": self.config.username,
        }


VIEW_FILE = "live_studio.json"
BG_DIR = "backgrounds"
BG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
BG_MAX_BYTES = 15 * 1024 * 1024

# Background presets for /live: (id, label, css). Images in backgrounds/ are added as "img:<file>".
BG_PRESETS = [
    ("transparent", "Tanpa background", "transparent"),
    ("green", "Green screen", "#00b140"),
    ("blue", "Blue screen", "#0047bb"),
    ("dark", "Gelap", "#0f1115"),
    ("white", "Putih", "#ffffff"),
    ("pink", "Pink pastel", "#ffd6e5"),
    ("sunset", "Senja", "linear-gradient(160deg,#ffb88c 0%,#ff6a88 55%,#8e44ad 100%)"),
    ("galaxy", "Galaksi", "radial-gradient(ellipse at 30% 20%,#5b2a86 0%,#1a1033 55%,#05040c 100%)"),
    ("ocean", "Laut", "linear-gradient(180deg,#4facfe 0%,#00c6fb 50%,#005bea 100%)"),
    ("pastel", "Pastel", "linear-gradient(135deg,#a8edea 0%,#fed6e3 100%)"),
    ("mint", "Mint", "linear-gradient(160deg,#d4fc79 0%,#96e6a1 100%)"),
    ("tiktok", "TikTok", "linear-gradient(135deg,#25f4ee 0%,#111 45%,#111 55%,#fe2c55 100%)"),
]



def _bg_images() -> list:
    try:
        names = sorted(n for n in os.listdir(BG_DIR) if n.lower().endswith(BG_EXTS) and not n.startswith("."))
    except OSError:
        return []
    return names


def _bg_css(value: str) -> str:
    """CSS background for a stored background value (preset id, img:<file> or color:#rrggbb)."""
    for pid, _label, css in BG_PRESETS:
        if value == pid:
            return css
    if value.startswith("img:"):
        name = value[4:]
        if name in _bg_images():
            return f'url("/bg/{quote(name)}") center / cover no-repeat'
    if re.fullmatch(r"color:#[0-9a-fA-F]{6}", value):
        return value[6:]
    return "transparent"


def _valid_bg(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    return value in [p[0] for p in BG_PRESETS] or (
        value.startswith("img:") and value[4:] in _bg_images()
    ) or bool(re.fullmatch(r"color:#[0-9a-fA-F]{6}", value))


def _bg_list() -> list:
    items = [{"id": pid, "label": label, "css": css} for pid, label, css in BG_PRESETS]
    for name in _bg_images():
        items.append({"id": "img:" + name, "label": os.path.splitext(name)[0].replace("-", " "),
                      "css": _bg_css("img:" + name), "image": True})
    return items


class ViewSettings:
    """How the avatar looks on /live (OBS) and in the studio preview. Saved to live_studio.json."""

    def __init__(self, config: TikTokLiveConfig):
        self.data: Dict[str, Any] = {
            "orientation": "portrait",
            "zoom": 1.0,
            "x": 0.0,
            "y": 0.0,
            "caption": False,
            "background": "transparent",
            "proactive_idle_seconds": int(config.proactive_idle_seconds),
            "mic": bool(config.live_page_mic),
        }
        try:
            with open(VIEW_FILE, encoding="utf-8") as f:
                self.update(json.load(f), save=False)
        except (OSError, ValueError):
            pass

    def update(self, body: Dict[str, Any], save: bool = True) -> None:
        d = self.data
        try:
            if body.get("orientation") in ("portrait", "landscape"):
                d["orientation"] = body["orientation"]
            if "zoom" in body:
                d["zoom"] = round(min(5.0, max(0.2, float(body["zoom"]))), 3)
            for k in ("x", "y"):
                if k in body:
                    d[k] = round(min(3.0, max(-3.0, float(body[k]))), 4)
            if "caption" in body:
                d["caption"] = bool(body["caption"])
            if _valid_bg(body.get("background")):
                d["background"] = body["background"]
            if "proactive_idle_seconds" in body:
                d["proactive_idle_seconds"] = min(600, max(0, int(body["proactive_idle_seconds"])))
            if "mic" in body:
                d["mic"] = bool(body["mic"])
        except (TypeError, ValueError):
            pass
        if save:
            try:
                with open(VIEW_FILE, "w", encoding="utf-8") as f:
                    json.dump(d, f, indent=2)
            except OSError as e:
                logger.warning(f"Could not save {VIEW_FILE}: {e}")

    def state(self) -> Dict[str, Any]:
        d = dict(self.data)
        d["background_css"] = _bg_css(d["background"])
        # /live reloads itself when these change (they are read once at page start)
        from . import characters

        d["reload_key"] = f"{d['proactive_idle_seconds']}-{int(d['mic'])}-{characters.active().get('id')}"
        return d


_asr = None

# Whisper tends to "hear" these in silence or noise; never send them to the AI.
_HALLUCINATIONS = {
    "terima kasih", "terima kasih.", "terima kasih telah menonton", "terima kasih sudah menonton",
    "thank you.", "thank you", "thanks for watching!", "thanks for watching.", "you", "...",
    "sampai jumpa di video selanjutnya", "subtitle by", "selamat menonton",
}


def _transcribe(data: bytes) -> str:
    """Groq Whisper (key from GROQ_API_KEY), Indonesian. Client is created on first use."""
    global _asr
    import io
    import wave

    import numpy as np

    if _asr is None:
        key = os.environ.get("GROQ_API_KEY", "")
        if not key:
            raise RuntimeError("GROQ_API_KEY belum di-set")
        from groq import Groq

        _asr = Groq(api_key=key)
    audio = np.frombuffer(data[: len(data) // 4 * 4], dtype="<f4").astype(np.float32)
    if audio.size == 0 or float(np.sqrt(np.mean(audio**2))) < 0.004:
        return ""  # silence
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(pcm.tobytes())
    text = _asr.audio.transcriptions.create(
        file=("audio.wav", buf.getvalue()),
        model="whisper-large-v3-turbo",
        language="id",
        # Spelling hint: the VTuber's name and live-stream words
        prompt="Ngobrol santai sama Khin, VTuber TikTok. Khin, live, gift, lagu.",
        response_format="text",
        temperature=0.0,
    )
    text = str(text or "").strip()
    # "Khin" is often heard as "Hin" / "Hhin" / "Kin"
    text = re.sub(r"\b(?:[KkHh]h*in)\b", "Khin", text)
    if text.lower().strip(" .!") in {h.strip(" .!") for h in _HALLUCINATIONS}:
        return ""
    return text


def _inline_script(name: str) -> str:
    path = os.path.join(os.path.dirname(__file__), name)
    try:
        with open(path, encoding="utf-8") as f:
            return "<script>" + f.read() + "</script>"
    except OSError:
        logger.warning(f"{name} not found, skipped on /live")
        return ""


def _live_motion_script() -> str:
    """Extra avatar movement for /live (sway, nods, gestures, dance on happy lines).

    khin_rig.js (arm/leg bending for rigs without arm parameters) goes first,
    live_motion.js drives it.
    """
    return _inline_script("khin_rig.js") + _inline_script("live_motion.js")


def _live_overlay_script() -> str:
    """Avatar-only layout, zoom/position, caption and background for /live."""
    return _inline_script("live_overlay.js")


def _studio_html() -> str:
    path = os.path.join(os.path.dirname(__file__), "studio.html")
    with open(path, encoding="utf-8") as f:
        return f.read()


def _live_music_script() -> str:
    """YouTube player for song requests on /live."""
    return _inline_script("live_music.js")


def _live_mode_script(proactive_idle_seconds: int, mic: bool) -> str:
    """
    Script injected into the avatar page: connect the frontend through the proxy,
    switch proactive speak on (talk by itself after N quiet seconds), and keep the
    microphone off unless enabled, so the AI's own voice does not interrupt it.
    """
    mic_json = "true" if mic else "false"
    proactive = json.dumps(
        {
            "allowProactiveSpeak": proactive_idle_seconds > 0,
            "idleSecondsToSpeak": max(1, proactive_idle_seconds),
            "allowButtonTrigger": False,
        }
    )
    return (
        "<script>try{localStorage.setItem('wsUrl',JSON.stringify("
        "(location.protocol==='https:'?'wss://':'ws://')+location.host+'/proxy-ws'));"
        "localStorage.setItem('baseUrl',JSON.stringify(location.origin));"
        f"localStorage.setItem('proactiveSpeakSettings',JSON.stringify({proactive}));"
        f"localStorage.setItem('micOn',JSON.stringify({mic_json}));"
        f"localStorage.setItem('autoStartMicOn',JSON.stringify({mic_json}));"
        f"localStorage.setItem('autoStartMicOnConvEnd',JSON.stringify({mic_json}));"
        "}catch(e){}</script>"
    )


def init_tiktok_panel_route(
    config: TikTokLiveConfig, proxy_url: str, proxy_enabled: bool
) -> APIRouter:
    router = APIRouter()
    manager = TikTokManager(config, proxy_url, proxy_enabled)
    view = ViewSettings(config)

    @router.get("/", response_class=HTMLResponse)
    @router.get("/studio", response_class=HTMLResponse)
    @router.get("/tiktok", response_class=HTMLResponse)
    async def studio_page():
        try:
            return HTMLResponse(_studio_html())
        except OSError:
            return HTMLResponse("studio.html not found", status_code=404)

    @router.get("/classic", response_class=HTMLResponse)
    async def classic_page():
        try:
            with open(os.path.join("frontend", "index.html"), encoding="utf-8") as f:
                return HTMLResponse(f.read())
        except OSError:
            return HTMLResponse("frontend/index.html not found", status_code=404)

    @router.get("/studio/api/view")
    async def view_state():
        return JSONResponse(view.state())

    # ------------------------------------------------------- voice & screen mode

    @router.post("/studio/api/screen")
    async def screen_frame(body: Dict[str, Any]):
        frame = str(body.get("frame", ""))
        if not frame.startswith("data:image/") or len(frame) > 6_000_000:
            return JSONResponse({"ok": False, "error": "Frame layar tidak valid"}, status_code=400)
        SCREEN.set_frame(frame, bool(body.get("all", True)))
        return JSONResponse({"ok": True})

    @router.post("/studio/api/screen/stop")
    async def screen_stop():
        SCREEN.stop()
        return JSONResponse({"ok": True})

    @router.post("/studio/api/transcribe")
    async def transcribe(request: Request):
        """Speech to text for the studio's voice chat: body = 16 kHz mono float32 PCM."""
        data = await request.body()
        if len(data) < 16000 * 4 * 0.3 or len(data) > 16000 * 4 * 60:
            return JSONResponse({"ok": True, "text": ""})
        try:
            text = await asyncio.to_thread(_transcribe, data)
        except Exception as e:
            logger.error(f"Studio voice chat: transcription failed: {e}")
            return JSONResponse({"ok": False, "error": f"Gagal mengenali suara: {e}"}, status_code=500)
        return JSONResponse({"ok": True, "text": text})

    # ------------------------------------------------------- API keys & voice

    @router.get("/studio/api/keys")
    async def keys_state():
        return JSONResponse(studio_settings.key_status())

    @router.post("/studio/api/keys")
    async def keys_save(body: Dict[str, Any]):
        global _asr
        name, value = str(body.get("name", "")), str(body.get("value", ""))
        try:
            if value.strip():
                check = await studio_settings.test_key(name, value)
                if not check["ok"] and "ditolak" in check["message"]:
                    return JSONResponse({"ok": False, "error": check["message"]}, status_code=400)
            studio_settings.save_key(name, value)
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        if name == "GROQ_API_KEY":
            _asr = None
        try:
            applied = await studio_settings.apply_to_running_server(llm=name in studio_settings.LLM_KEYS)
        except Exception as e:
            logger.error(f"Studio: applying new key failed: {e}")
            return JSONResponse({"ok": True, "warning": f"Tersimpan, tapi baru kepakai setelah restart: {e}",
                                 "keys": studio_settings.key_status()})
        return JSONResponse({"ok": True, "applied": applied, "keys": studio_settings.key_status()})

    @router.post("/studio/api/keys/test")
    async def keys_test(body: Dict[str, Any]):
        return JSONResponse(await studio_settings.test_key(str(body.get("name", "")), str(body.get("value", ""))))

    @router.get("/studio/api/trends")
    async def trends_get():
        from . import trends_context

        return JSONResponse(trends_context.status())

    @router.post("/studio/api/trends")
    async def trends_set(body: Dict[str, Any]):
        """trends.py sends today's memes / news here; every connection gets them in its prompt."""
        from . import trends_context

        trends_context.set_text(str(body.get("text", "")))
        try:
            applied = await persona_modes.apply_to_running_server()
        except Exception as e:
            logger.error(f"Trends: could not apply: {e}")
            return JSONResponse({"ok": False, "error": str(e)}, status_code=500)
        return JSONResponse({"ok": True, "applied": applied})

    @router.get("/studio/api/characters")
    async def characters_get():
        from . import characters

        return JSONResponse(characters.state())

    @router.post("/studio/api/characters")
    async def characters_save(body: Dict[str, Any]):
        from . import characters

        try:
            res = characters.update(body, view.state())
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        if res["view"]:
            view.update(res["view"])
        try:
            applied = await characters.apply_to_running_server(res["switched"])
        except Exception as e:
            logger.error(f"Studio: applying character failed: {e}")
            return JSONResponse({"ok": False, "error": f"Tersimpan, tapi gagal dipasang: {e}"}, status_code=500)
        return JSONResponse({"ok": True, **characters.state(), "view": view.state(), "applied": applied})

    @router.get("/studio/api/persona")
    async def persona_get():
        return JSONResponse({"mode": persona_modes.current_mode(), "modes": persona_modes.mode_list()})

    @router.post("/studio/api/persona")
    async def persona_save(body: Dict[str, Any]):
        try:
            persona_modes.save_mode(str(body.get("mode", "")))
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        try:
            applied = await persona_modes.apply_to_running_server()
        except Exception as e:
            logger.error(f"Studio: applying persona mode failed: {e}")
            return JSONResponse({"ok": False, "error": f"Tersimpan, tapi gagal dipasang: {e}"}, status_code=500)
        return JSONResponse({"ok": True, "mode": persona_modes.current_mode(), "applied": applied})

    @router.get("/studio/api/voice")
    async def voice_get():
        return JSONResponse(studio_settings.voice_state())

    @router.post("/studio/api/voice")
    async def voice_save(body: Dict[str, Any]):
        try:
            studio_settings.save_voice(body)
            applied = await studio_settings.apply_to_running_server(llm=False)
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        except Exception as e:
            logger.error(f"Studio: applying voice failed: {e}")
            return JSONResponse({"ok": False, "error": f"Gagal ganti suara: {e}"}, status_code=500)
        return JSONResponse({"ok": True, "applied": applied, "voice": studio_settings.voice_state()})

    @router.get("/studio/api/voice/eleven")
    async def voice_eleven_list():
        return JSONResponse(await studio_settings.eleven_voices())

    @router.get("/studio/api/voice/fish")
    async def voice_fish_list(q: str = ""):
        return JSONResponse(await studio_settings.fish_voices(q))

    @router.get("/studio/api/voice/gemini")
    async def voice_gemini_models():
        return JSONResponse(await studio_settings.gemini_models())

    @router.get("/studio/api/voice/edge")
    async def voice_edge_list():
        return JSONResponse(await studio_settings.edge_voices())

    @router.post("/studio/api/voice/test")
    async def voice_test(body: Dict[str, Any]):
        try:
            path = await studio_settings.test_voice(body)
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        except Exception as e:
            logger.error(f"Studio: voice test failed: {e}")
            return JSONResponse({"ok": False, "error": f"Gagal tes suara: {e}"}, status_code=500)
        return JSONResponse({"ok": True, "url": "/" + path.replace(os.sep, "/")})

    @router.get("/studio/api/backgrounds")
    async def backgrounds():
        return JSONResponse(_bg_list())

    @router.post("/studio/api/backgrounds/upload")
    async def background_upload(request: Request, name: str = "background.jpg"):
        base, ext = os.path.splitext(os.path.basename(name))
        ext = ext.lower()
        if ext not in BG_EXTS:
            return JSONResponse({"ok": False, "error": "Pakai gambar JPG, PNG, WEBP, atau GIF"}, status_code=400)
        data = await request.body()
        if not data or len(data) > BG_MAX_BYTES:
            return JSONResponse({"ok": False, "error": "Gambar kosong atau lebih dari 15 MB"}, status_code=400)
        safe = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-")[:60] or "background"
        filename, n = safe + ext, 2
        while os.path.exists(os.path.join(BG_DIR, filename)):
            filename, n = f"{safe}-{n}{ext}", n + 1
        os.makedirs(BG_DIR, exist_ok=True)
        with open(os.path.join(BG_DIR, filename), "wb") as f:
            f.write(data)
        view.update({"background": "img:" + filename})
        return JSONResponse({"ok": True, "id": "img:" + filename, "view": view.state()})

    @router.post("/studio/api/view")
    async def view_update(body: Dict[str, Any]):
        view.update(body)
        return JSONResponse(view.state())

    @router.get("/tiktok/api/status")
    async def status():
        return JSONResponse(manager.status())

    @router.post("/tiktok/api/connect")
    async def connect(req: ConnectRequest):
        username = req.username.strip().lstrip("@")
        if not username:
            return JSONResponse({"ok": False, "error": "Username kosong"}, status_code=400)
        if not TIKTOKLIVE_AVAILABLE:
            return JSONResponse(
                {"ok": False, "error": "Library TikTokLive belum terpasang (uv add TikTokLive)"},
                status_code=500,
            )
        if not proxy_enabled:
            return JSONResponse(
                {"ok": False, "error": "Set system_config.enable_proxy: true di conf.yaml lalu restart"},
                status_code=400,
            )
        await manager.connect(username)
        return JSONResponse({"ok": True})

    @router.post("/tiktok/api/disconnect")
    async def disconnect():
        await manager.disconnect()
        return JSONResponse({"ok": True})

    @router.get("/live", response_class=HTMLResponse)
    async def live_avatar_page(preview: int = 0):
        index_path = os.path.join("frontend", "index.html")
        try:
            with open(index_path, encoding="utf-8") as f:
                html = f.read()
        except OSError:
            return HTMLResponse("frontend/index.html not found", status_code=404)
        v = view.state()
        # The studio preview never opens the mic (OBS / the live page owns it).
        script = _live_mode_script(v["proactive_idle_seconds"], bool(v["mic"]) and not preview)
        from . import characters

        ch = characters.live_init()
        init = ("<script>window.__khinViewInit=" + json.dumps(v)
                + ";window.__khinCharacter=" + json.dumps(ch) + ";</script>")
        extra = _inline_script("live_puppet.js") if ch.get("render2d") else ""
        html = html.replace("<title>Open-LLM-Vtuber</title>", "<title>Khin Live</title>", 1)
        return HTMLResponse(
            html.replace(
                "<head>",
                "<head>" + init + script + _live_overlay_script() + _live_motion_script() + _live_music_script() + extra,
                1,
            )
        )

    # ------------------------------------------------------------- song requests

    @router.get("/tiktok/api/music")
    async def music_state(player: int = 0):
        if player:
            SONGS.start_auto_play()  # the /live page is open: fill silence from the playlist
        return JSONResponse(SONGS.state())

    @router.post("/tiktok/api/music/settings")
    async def music_settings(body: Dict[str, Any]):
        allowed = {"requests_enabled", "auto_play", "auto_playlist", "volume"}
        SONGS.update_settings(**{k: v for k, v in body.items() if k in allowed})
        return JSONResponse(SONGS.state())

    @router.post("/tiktok/api/music/request")
    async def music_request(body: Dict[str, Any]):
        query = str(body.get("query", "")).strip()[:200]
        if not query:
            return JSONResponse({"ok": False, "error": "Judul lagu kosong"}, status_code=400)
        await SONGS.request(query, "host")
        return JSONResponse(SONGS.state())

    @router.post("/tiktok/api/music/skip")
    async def music_skip():
        SONGS.skip()
        return JSONResponse(SONGS.state())

    @router.post("/tiktok/api/music/pause")
    async def music_pause():
        SONGS.toggle_pause()
        return JSONResponse(SONGS.state())

    @router.post("/tiktok/api/music/remove")
    async def music_remove(body: Dict[str, Any]):
        SONGS.remove(int(body.get("index", -1)))
        return JSONResponse(SONGS.state())

    @router.post("/tiktok/api/music/ended")
    async def music_ended(body: Dict[str, Any]):
        SONGS.ended(int(body.get("token", -1)))
        return JSONResponse({"ok": True})

    @router.post("/tiktok/api/music/failed")
    async def music_failed(body: Dict[str, Any]):
        SONGS.failed(int(body.get("token", -1)), int(body.get("code", 0)))
        return JSONResponse({"ok": True})

    return router

