"""
Google Gemini TTS (same GEMINI_API_KEY as the LLM).

Calls models/{model}:generateContent with responseModalities AUDIO and a prebuilt
voice (Leda, Kore, Puck, ...). Only the text is sent: style instructions in the
prompt get read aloud now and then, so `style` is accepted but not used. Falls back
to Edge TTS on errors (also on the TTS model's rate limit).
"""

import base64
import re
import threading
import time
import wave

import requests
from loguru import logger

from .edge_tts import TTSEngine as EdgeTTSEngine
from .tts_interface import TTSInterface

_FALLBACK_VOICE = "id-ID-GadisNeural"
_PARALLEL = threading.BoundedSemaphore(3)
_RETRIES = 2
_API = "https://generativelanguage.googleapis.com/v1beta/models"


# model -> time when Gemini may be tried again after a quota error (shared by all engines)
_blocked_until: dict = {}


def _retry_after(r: requests.Response) -> float:
    """Seconds until the quota resets, from the 429 body (RetryInfo.retryDelay like '27959s')."""
    try:
        for d in r.json()["error"].get("details", []):
            m = re.match(r"([\d.]+)s", str(d.get("retryDelay", "")))
            if m:
                return float(m.group(1))
    except Exception:  # noqa: BLE001 - fall back to a minute
        pass
    return 60.0


class TTSEngine(TTSInterface):
    file_extension: str = "wav"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.8-flash-tts",
        voice: str = "Leda",
        style: str = "",
    ):
        self.api_key = "" if not api_key or api_key.startswith("${") else api_key
        self.model = model or "gemini-3.8-flash-tts"
        self.voice = voice or "Leda"
        self.style = (style or "").strip()
        logger.info(f"Gemini TTS ready (model {self.model}, voice {self.voice})")

    def _generate_once(self, text: str, file_name: str) -> str:
        # Only the text is sent. Any style instruction in the prompt ("style: text",
        # director's notes, speaker prompts) is sometimes read aloud by the TTS model
        # (checked with Whisper: 2-4 of 8-12 lines), so styles are not used.
        prompt = text
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}},
            },
        }
        r = requests.post(
            f"{_API}/{self.model}:generateContent",
            json=body,
            headers={"x-goog-api-key": self.api_key},
            timeout=60,
        )
        if r.status_code != 200:
            err = RuntimeError(f"Gemini TTS {r.status_code}: {r.text[:200]}")
            err.status_code = r.status_code  # type: ignore[attr-defined]
            if r.status_code == 429:
                err.retry_after = _retry_after(r)  # type: ignore[attr-defined]
            raise err
        part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        audio = base64.b64decode(part["data"])
        if audio[:4] == b"RIFF":
            with open(file_name, "wb") as f:
                f.write(audio)
        else:  # raw 16-bit PCM, e.g. "audio/L16;codec=pcm;rate=24000"
            m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
            with wave.open(file_name, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(int(m.group(1)) if m else 24000)
                wf.writeframes(audio)
        return file_name

    def generate_audio(self, text, file_name_no_ext=None):
        file_name = self.generate_cache_file_name(file_name_no_ext, self.file_extension)
        last_error = None
        now = time.time()
        if not self.api_key:
            last_error = "GEMINI_API_KEY belum diisi"
        elif now < _blocked_until.get(self.model, 0):
            # Quota used up: go straight to Edge instead of waiting on Gemini each sentence
            last_error = f"kuota {self.model} habis, coba lagi {int(_blocked_until[self.model] - now)} detik lagi"
        else:
            for attempt in range(_RETRIES):
                with _PARALLEL:
                    try:
                        return self._generate_once(text, file_name)
                    except Exception as e:  # noqa: BLE001 - retried, then Edge TTS
                        last_error = e
                        status = getattr(e, "status_code", None)
                        if status == 429:
                            wait = getattr(e, "retry_after", 60)
                            if wait > 10:  # daily / per-minute quota: skip Gemini until it resets
                                _blocked_until[self.model] = time.time() + wait
                                logger.warning(f"Gemini TTS quota for {self.model} used up, Edge TTS for the next {int(wait)}s")
                                break
                        elif status is not None and status < 500:
                            break
                time.sleep(0.8 * (attempt + 1))
        logger.warning(f"Gemini TTS failed ({str(last_error)[:160]}), using Edge TTS for this sentence")
        if not hasattr(self, "_fallback"):
            self._fallback = EdgeTTSEngine(voice=_FALLBACK_VOICE, rate="+10%")
        return self._fallback.generate_audio(text, file_name_no_ext)
