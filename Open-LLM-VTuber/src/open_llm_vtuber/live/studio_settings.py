"""
API keys and Khin's voice, editable from Khin Studio (Pengaturan).

- API keys typed in the studio are saved to ~/.config/khin/keys.json (only readable by
  you, outside the project folder so they are never committed or overwritten by an
  upgrade). They override the same variables from ~/.zshenv. The browser never gets a
  key back, only whether it is set and its last 4 characters.
- The voice (ElevenLabs / Edge, voice, model) is written into conf.yaml, so it stays
  after a restart.
- Changes are applied to the running server right away (TTS / LLM re-created for every
  open connection), no restart needed.
"""

import asyncio
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiohttp
from loguru import logger

KEY_FILE = Path.home() / ".config" / "khin" / "keys.json"
CONF_FILE = "conf.yaml"

KEYS = [
    {"name": "GEMINI_API_KEY", "label": "Gemini", "use": "Otak utama Khin (yang mikir & jawab)",
     "link": "https://aistudio.google.com/apikey"},
    {"name": "XAI_API_KEY", "label": "Grok (xAI)", "use": "Otak cadangan yang bisa cari di X/Twitter + web",
     "link": "https://console.x.ai"},
    {"name": "GROQ_API_KEY", "label": "Groq", "use": "Otak cadangan + pengenal suara (chat suara)",
     "link": "https://console.groq.com/keys"},
    {"name": "ELEVENLABS_API_KEY", "label": "ElevenLabs", "use": "Suara Khin kalau pakai ElevenLabs",
     "link": "https://elevenlabs.io/app/settings/api-keys"},
    {"name": "FISH_API_KEY", "label": "Fish Audio", "use": "Suara Khin kalau pakai Fish Audio",
     "link": "https://fish.audio/app/api-keys"},
]
KEY_NAMES = {k["name"] for k in KEYS}
LLM_KEYS = {"GEMINI_API_KEY", "GROQ_API_KEY", "XAI_API_KEY"}

ELEVEN_MODELS = [
    {"id": "eleven_v3", "label": "v3 — paling ekspresif (agak lambat)"},
    {"id": "eleven_flash_v2_5", "label": "Flash v2.5 — paling cepat & hemat"},
    {"id": "eleven_multilingual_v2", "label": "Multilingual v2 — stabil, natural"},
    {"id": "eleven_turbo_v2_5", "label": "Turbo v2.5 — cepat"},
]

EDGE_FALLBACK_VOICES = [
    {"id": "id-ID-GadisNeural", "label": "Gadis (Indonesia, cewek)"},
    {"id": "id-ID-ArdiNeural", "label": "Ardi (Indonesia, cowok)"},
    {"id": "ms-MY-YasminNeural", "label": "Yasmin (Malaysia, cewek)"},
    {"id": "en-US-AvaMultilingualNeural", "label": "Ava (multibahasa, cewek)"},
    {"id": "en-US-EmmaMultilingualNeural", "label": "Emma (multibahasa, cewek)"},
    {"id": "ja-JP-NanamiNeural", "label": "Nanami (Jepang, cewek)"},
]

FISH_MODELS = [
    {"id": "s3-pro", "label": "S3 Pro — terbaru & paling natural"},
    {"id": "s2.1-pro", "label": "S2.1 Pro — stabil"},
    {"id": "s2.1-pro-free", "label": "S2.1 Pro Free — gratis (terbatas)"},
    {"id": "drama-3", "label": "Drama 3 — dramatis"},
    {"id": "s2-pro", "label": "S2 Pro"},
]
FISH_LATENCY = [
    {"id": "balanced", "label": "Seimbang"},
    {"id": "low", "label": "Paling cepat"},
    {"id": "normal", "label": "Kualitas terbaik (lebih lambat)"},
]

# Gemini TTS prebuilt voices (name, character, gender)
GEMINI_VOICES = [
    ("Leda", "muda", "cewek"), ("Kore", "tegas", "cewek"), ("Aoede", "santai", "cewek"),
    ("Zephyr", "cerah", "cewek"), ("Autonoe", "cerah", "cewek"), ("Callirrhoe", "kalem", "cewek"),
    ("Despina", "halus", "cewek"), ("Erinome", "jelas", "cewek"), ("Laomedeia", "ceria", "cewek"),
    ("Achernar", "lembut", "cewek"), ("Gacrux", "dewasa", "cewek"), ("Pulcherrima", "lugas", "cewek"),
    ("Vindemiatrix", "lembut", "cewek"), ("Sulafat", "hangat", "cewek"),
    ("Puck", "ceria", "cowok"), ("Fenrir", "semangat", "cowok"), ("Charon", "informatif", "cowok"),
    ("Orus", "tegas", "cowok"), ("Enceladus", "berbisik", "cowok"), ("Iapetus", "jelas", "cowok"),
    ("Umbriel", "kalem", "cowok"), ("Algieba", "halus", "cowok"), ("Algenib", "serak", "cowok"),
    ("Rasalgethi", "informatif", "cowok"), ("Alnilam", "tegas", "cowok"), ("Schedar", "datar", "cowok"),
    ("Achird", "ramah", "cowok"), ("Zubenelgenubi", "santai", "cowok"), ("Sadachbia", "hidup", "cowok"),
    ("Sadaltager", "berwawasan", "cowok"),
]

SAMPLE_TEXT = "Halo semuanya, aku Khin! Makasih banget udah mampir ke live aku ya, jangan lupa follow!"


# ------------------------------------------------------------------- API keys

def _read_key_file() -> Dict[str, str]:
    try:
        data = json.loads(KEY_FILE.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if k in KEY_NAMES and isinstance(v, str) and v}
    except (OSError, ValueError):
        return {}


def load_saved_keys() -> None:
    """Called at server start, before conf.yaml is read: studio keys win over ~/.zshenv."""
    for name, value in _read_key_file().items():
        os.environ[name] = value


def key_status() -> List[Dict[str, Any]]:
    saved = _read_key_file()
    out = []
    for k in KEYS:
        value = os.environ.get(k["name"], "")
        out.append({
            **k,
            "set": bool(value),
            "hint": ("…" + value[-4:]) if len(value) >= 8 else "",
            "source": "studio" if k["name"] in saved else ("env" if value else ""),
        })
    return out


def save_key(name: str, value: str) -> None:
    if name not in KEY_NAMES:
        raise ValueError("Nama API key tidak dikenal")
    value = value.strip()
    if any(c.isspace() for c in value) or len(value) > 300:
        raise ValueError("Format API key tidak valid")
    data = _read_key_file()
    if value:
        data[name] = value
    else:
        data.pop(name, None)
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(KEY_FILE.parent, 0o700)
    tmp = KEY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(KEY_FILE)
    if value:
        os.environ[name] = value


async def test_key(name: str, value: Optional[str] = None) -> Dict[str, Any]:
    """Ask the provider whether the key works (a free 'list models/voices' request)."""
    key = (value or "").strip() or os.environ.get(name, "")
    if not key:
        return {"ok": False, "message": "Belum ada API key"}
    if name == "GEMINI_API_KEY":
        url, headers = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", {"x-goog-api-key": key}
    elif name == "GROQ_API_KEY":
        url, headers = "https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {key}"}
    elif name == "XAI_API_KEY":
        url, headers = "https://api.x.ai/v1/models", {"Authorization": f"Bearer {key}"}
    elif name == "ELEVENLABS_API_KEY":
        url, headers = "https://api.elevenlabs.io/v2/voices?page_size=1", {"xi-api-key": key}
    elif name == "FISH_API_KEY":
        url, headers = "https://api.fish.audio/model?self=true&page_size=1", {"Authorization": f"Bearer {key}"}
    else:
        return {"ok": False, "message": "Nama API key tidak dikenal"}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
            async with s.get(url, headers=headers) as r:
                if r.status == 200:
                    return {"ok": True, "message": "API key jalan"}
                body = await r.text()
                if "missing_permissions" in body:
                    # ElevenLabs keys can be limited to text-to-speech only: still a valid key
                    return {"ok": True, "message": "API key jalan (izinnya terbatas, tapi bisa dipakai)"}
                if r.status in (400, 401, 403):
                    return {"ok": False, "message": "API key ditolak (salah atau nggak punya izin)"}
                if r.status == 429:
                    return {"ok": True, "message": "API key benar, tapi lagi kena limit"}
                return {"ok": False, "message": f"Server {r.status}"}
    except Exception as e:
        return {"ok": False, "message": f"Nggak bisa ngecek: {e}"}


# ---------------------------------------------------------------------- voice

def _block_value(text: str, block: str, field: str) -> Optional[str]:
    lines = text.splitlines()
    start = _find_block(lines, block)
    if start is None:
        return None
    indent = len(lines[start]) - len(lines[start].lstrip())
    for line in lines[start + 1:]:
        if line.strip() and not line.lstrip().startswith("#"):
            if len(line) - len(line.lstrip()) <= indent:
                break
            m = re.match(rf"\s*{re.escape(field)}:\s*['\"]?([^'\"#]*?)['\"]?\s*(#.*)?$", line)
            if m:
                return m.group(1).strip()
    return None


def _find_block(lines: List[str], block: str) -> Optional[int]:
    for i, line in enumerate(lines):
        if re.match(rf"\s*{re.escape(block)}:\s*(#.*)?$", line):
            return i
    return None


def _set_block_value(text: str, block: str, field: str, value: str) -> str:
    """Replace `field: '...'` inside the yaml block `block:`, keeping indentation and comments."""
    lines = text.splitlines(keepends=True)
    start = _find_block(lines, block)
    if start is None:
        raise ValueError(f"{block} tidak ada di conf.yaml")
    indent = len(lines[start]) - len(lines[start].lstrip())
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if line.strip() and not line.lstrip().startswith("#"):
            if len(line) - len(line.lstrip()) <= indent:
                break
            m = re.match(rf"(\s*{re.escape(field)}:\s*)(['\"]?)[^'\"#\n]*?\2(\s*#.*)?(\r?\n)?$", line)
            if m:
                lines[i] = f"{m.group(1)}'{value}'{m.group(3) or ''}{m.group(4) or ''}"
                return "".join(lines)
    raise ValueError(f"{block}.{field} tidak ada di conf.yaml")


def voice_state() -> Dict[str, Any]:
    text = Path(CONF_FILE).read_text(encoding="utf-8")

    def v(block: str, field: str, default: str) -> str:
        return _block_value(text, block, field) or default

    return {
        "engine": v("tts_config", "tts_model", "edge_tts"),
        "eleven_voice_id": v("elevenlabs_tts", "voice_id", ""),
        "eleven_model_id": v("elevenlabs_tts", "model_id", "eleven_v3"),
        "edge_voice": v("edge_tts", "voice", "id-ID-GadisNeural"),
        "fish_reference_id": v("fish_api_tts", "reference_id", ""),
        "fish_model": v("fish_api_tts", "model", "s3-pro"),
        "fish_latency": v("fish_api_tts", "latency", "balanced"),
        "gemini_voice": v("gemini_tts", "voice", "Leda"),
        "gemini_model": v("gemini_tts", "model", "gemini-3.8-flash-tts"),
        "gemini_style": v("gemini_tts", "style", ""),
        "eleven_models": ELEVEN_MODELS,
        "fish_models": FISH_MODELS,
        "fish_latencies": FISH_LATENCY,
        "gemini_voices": [{"id": n, "label": f"{n} ({c}, {g})"} for n, c, g in GEMINI_VOICES],
    }


ENGINES = ("elevenlabs_tts", "edge_tts", "fish_api_tts", "gemini_tts")
# body key -> (yaml block, field)
VOICE_FIELDS = {
    "eleven_voice_id": ("elevenlabs_tts", "voice_id"),
    "eleven_model_id": ("elevenlabs_tts", "model_id"),
    "edge_voice": ("edge_tts", "voice"),
    "fish_reference_id": ("fish_api_tts", "reference_id"),
    "fish_model": ("fish_api_tts", "model"),
    "fish_latency": ("fish_api_tts", "latency"),
    "gemini_voice": ("gemini_tts", "voice"),
    "gemini_model": ("gemini_tts", "model"),
}
_STYLE = re.compile(r"^[^'\"#\n\r\\]{0,200}$")


def _clean_style(value: Any) -> str:
    value = str(value or "").strip()
    if not _STYLE.match(value):
        raise ValueError("Gaya bicara jangan pakai tanda kutip atau #, maksimal 200 huruf")
    return value


_SAFE = re.compile(r"^[A-Za-z0-9_\-:.]{1,80}$")


def save_voice(body: Dict[str, Any]) -> None:
    text = Path(CONF_FILE).read_text(encoding="utf-8")
    new = text
    engine = body.get("engine")
    if engine is not None:
        if engine not in ENGINES:
            raise ValueError("Mesin suara tidak dikenal")
        new = _set_block_value(new, "tts_config", "tts_model", engine)
    for key, (block, field) in VOICE_FIELDS.items():
        if body.get(key) is not None:
            value = str(body[key]).strip()
            if key == "fish_reference_id" and value == "":
                pass  # empty = Fish Audio default voice
            elif not _SAFE.match(value):
                raise ValueError(f"Nilai {field} tidak valid")
            if key == "fish_latency" and value not in {x["id"] for x in FISH_LATENCY}:
                raise ValueError("Latency tidak valid")
            new = _set_block_value(new, block, field, value)
    if body.get("gemini_style") is not None:
        new = _set_block_value(new, "gemini_tts", "style", _clean_style(body["gemini_style"]))
    if new != text:
        backup = CONF_FILE + ".bak-sebelum-pengaturan-studio"
        if not os.path.exists(backup):
            shutil.copyfile(CONF_FILE, backup)
        Path(CONF_FILE).write_text(new, encoding="utf-8")


async def fish_voices(query: str = "") -> Dict[str, Any]:
    """Your own Fish Audio voices, or public voices matching `query` (Indonesian first)."""
    key = os.environ.get("FISH_API_KEY", "")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    query = query.strip()[:60]
    if query:
        params = {"page_size": "30", "title": query, "sort_by": "score"}
    elif key:
        params = {"page_size": "100", "self": "true"}
    else:
        return {"ok": False, "voices": [], "message": "Isi API key Fish Audio dulu buat lihat suara kamu, atau cari suara publik"}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            async with s.get("https://api.fish.audio/model", headers=headers, params=params) as r:
                if r.status != 200:
                    return {"ok": False, "voices": [], "message": f"Fish Audio menolak ({r.status})"}
                data = await r.json()
    except Exception as e:
        return {"ok": False, "voices": [], "message": f"Nggak bisa ambil daftar suara: {e}"}
    voices = []
    for m in data.get("items", []):
        if m.get("type") not in (None, "tts") or m.get("state") not in (None, "trained"):
            continue
        samples = m.get("samples") or []
        langs = ", ".join(m.get("languages") or [])
        voices.append({
            "id": m.get("_id"), "name": m.get("title") or m.get("_id"),
            "desc": langs, "preview": samples[0].get("audio", "") if samples else "",
        })
    if not voices:
        return {"ok": True, "voices": [], "message": "Nggak ada suara" + (" yang cocok" if query else " di akun kamu. Coba cari suara publik.")}
    return {"ok": True, "voices": voices}


async def gemini_models() -> List[str]:
    key = os.environ.get("GEMINI_API_KEY", "")
    if key:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
                async with s.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                                 headers={"x-goog-api-key": key}) as r:
                    if r.status == 200:
                        names = [m["name"].split("/", 1)[1] for m in (await r.json()).get("models", [])
                                 if m["name"].endswith("tts") or "-tts" in m["name"]]
                        if names:
                            return sorted(names, key=lambda n: ("preview" in n, n), reverse=False)
        except Exception as e:
            logger.warning(f"Gemini TTS model list failed: {e}")
    return ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]


async def eleven_voices() -> Dict[str, Any]:
    key = os.environ.get("ELEVENLABS_API_KEY", "")
    if not key:
        return {"ok": False, "voices": [], "message": "Isi API key ElevenLabs dulu"}
    voices = []
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            token = None
            for _ in range(5):
                params = {"page_size": "100"}
                if token:
                    params["next_page_token"] = token
                async with s.get("https://api.elevenlabs.io/v2/voices", headers={"xi-api-key": key}, params=params) as r:
                    if r.status != 200:
                        body = await r.text()
                        if "voices_read" in body:
                            return {"ok": False, "voices": voices, "message":
                                    "Key ElevenLabs kamu nggak punya izin baca daftar suara. Tempel Voice ID "
                                    "manual di bawah, atau nyalain izin Voices (Read) di pengaturan API key ElevenLabs."}
                        if "invalid_api_key" in body:
                            return {"ok": False, "voices": voices, "message": "API key ElevenLabs salah"}
                        return {"ok": False, "voices": voices, "message": f"ElevenLabs menolak ({r.status})"}
                    data = await r.json()
                for v in data.get("voices", []):
                    labels = v.get("labels") or {}
                    desc = ", ".join(x for x in (labels.get("gender"), labels.get("accent"), labels.get("age"),
                                                 labels.get("description") or labels.get("descriptive")) if x)
                    voices.append({"id": v.get("voice_id"), "name": v.get("name"), "desc": desc,
                                   "category": v.get("category", ""), "preview": v.get("preview_url") or ""})
                token = data.get("next_page_token")
                if not data.get("has_more") or not token:
                    break
    except Exception as e:
        return {"ok": False, "voices": voices, "message": f"Nggak bisa ambil daftar suara: {e}"}
    return {"ok": True, "voices": voices}


_edge_cache: Optional[List[Dict[str, str]]] = None


async def edge_voices() -> List[Dict[str, str]]:
    global _edge_cache
    if _edge_cache:
        return _edge_cache
    try:
        import edge_tts

        all_voices = await asyncio.wait_for(edge_tts.list_voices(), 15)
        keep = ("id-ID", "ms-MY", "jv-ID", "su-ID", "ja-JP", "ko-KR")
        out = []
        for v in all_voices:
            loc, short = v.get("Locale", ""), v.get("ShortName", "")
            if loc.startswith(keep) or "Multilingual" in short:
                gender = "cewek" if v.get("Gender") == "Female" else "cowok"
                name = short.split("-")[-1].replace("Neural", "")
                out.append({"id": short, "label": f"{name} ({loc}, {gender})"})
        out.sort(key=lambda x: (not x["id"].startswith("id-ID"), x["id"]))
        _edge_cache = out or EDGE_FALLBACK_VOICES
    except Exception as e:
        logger.warning(f"Edge voices list failed: {e}")
        return EDGE_FALLBACK_VOICES
    return _edge_cache


def _test_file(ext: str) -> str:
    os.makedirs("cache", exist_ok=True)
    return os.path.join("cache", f"studio_voice_test_{int(time.time() * 1000)}.{ext}")


async def test_voice(body: Dict[str, Any]) -> str:
    """Say a sample line with the given voice; returns the audio file path under cache/.
    Errors are raised (no silent Edge fallback), so the studio shows what went wrong."""
    from ..tts.tts_factory import TTSFactory

    cur = voice_state()
    pick = {k: (body.get(k) if body.get(k) is not None else cur.get(k)) for k in cur}
    engine = body.get("engine") or cur["engine"]
    for k in VOICE_FIELDS:
        val = str(pick.get(k) or "")
        if val and not _SAFE.match(val):
            raise ValueError("Pilihan suara tidak valid")

    if engine == "elevenlabs_tts":
        key = os.environ.get("ELEVENLABS_API_KEY", "")
        if not key:
            raise ValueError("Isi API key ElevenLabs dulu")
        from elevenlabs.client import ElevenLabs

        def run() -> str:
            client = ElevenLabs(api_key=key)
            audio = client.text_to_speech.convert(
                text=SAMPLE_TEXT, voice_id=pick["eleven_voice_id"], model_id=pick["eleven_model_id"],
                output_format="mp3_44100_128",
            )
            path = _test_file("mp3")
            with open(path, "wb") as f:
                for chunk in audio:
                    f.write(chunk)
            return path

        return await asyncio.to_thread(run)

    if engine == "fish_api_tts":
        key = os.environ.get("FISH_API_KEY", "")
        if not key:
            raise ValueError("Isi API key Fish Audio dulu")
        from ..tts.fish_api_tts import TTSEngine as Fish

        fish = Fish(api_key=key, reference_id=pick["fish_reference_id"] or "", model=pick["fish_model"],
                    latency=pick["fish_latency"], language="id")
        try:
            return await asyncio.to_thread(fish._generate_once, SAMPLE_TEXT, _test_file("mp3"))
        except Exception as e:
            status = getattr(e, "status_code", 0)
            if status == 402:
                raise ValueError("Saldo Fish Audio habis. Isi saldo atau pilih model S2.1 Pro Free") from e
            if status in (401, 403):
                raise ValueError("API key Fish Audio ditolak") from e
            raise

    if engine == "gemini_tts":
        key = os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise ValueError("Isi API key Gemini dulu")
        from ..tts.gemini_tts import TTSEngine as Gemini

        style = _clean_style(body.get("gemini_style") if body.get("gemini_style") is not None else cur["gemini_style"])
        gem = Gemini(api_key=key, model=pick["gemini_model"], voice=pick["gemini_voice"], style=style)
        try:
            return await asyncio.to_thread(gem._generate_once, SAMPLE_TEXT, _test_file("wav"))
        except Exception as e:
            if getattr(e, "status_code", 0) == 429:
                hours = getattr(e, "retry_after", 0) / 3600
                when = f" Reset sekitar {hours:.0f} jam lagi." if hours >= 1 else " Coba lagi sebentar lagi."
                raise ValueError(f"Kuota {pick['gemini_model']} habis (akun gratis: 100 kalimat/hari)."
                                 f"{when} Coba model lain, mis. gemini-3.8-flash-lite-tts.") from e
            raise

    tts = TTSFactory.get_tts_engine("edge_tts", voice=pick["edge_voice"], rate="+10%")
    return await tts.async_generate_audio(SAMPLE_TEXT, f"studio_voice_test_{int(time.time() * 1000)}")


# ---------------------------------------------------------------- apply live

async def apply_to_running_server(llm: bool) -> Dict[str, Any]:
    """Re-read conf.yaml (with the new keys/voice) and rebuild TTS (and the LLM if keys changed)."""
    from ..config_manager import read_yaml, validate_config
    from ..websocket_handler import WebSocketHandler

    config = validate_config(read_yaml(CONF_FILE))
    char = config.character_config
    handler = getattr(WebSocketHandler, "current", None)
    contexts = []
    if handler is not None:
        contexts = [handler.default_context_cache] + list(handler.client_contexts.values())
    done, errors = 0, []
    for ctx in contexts:
        try:
            ctx.init_tts(char.tts_config)
            if llm:
                await ctx.init_agent(char.agent_config, ctx.character_config.persona_prompt)
            done += 1
        except Exception as e:  # keep going for the other connections
            errors.append(str(e))
            logger.error(f"Studio settings: could not apply to a connection: {e}")
    logger.info(f"Studio settings applied to {done} connection(s) (llm={llm})")
    return {"applied": done, "errors": errors}
