"""
Fish Audio TTS (https://fish.audio) over its REST API.

POST {base_url}/v1/tts with a voice (reference_id) and model (s3-pro, s2.1-pro, ...).
If Fish Audio fails (no credit, rate limit, network), the sentence is spoken with
Edge TTS instead, so Khin never goes silent mid-stream.
"""

import threading
import time
from typing import Literal

import requests
from loguru import logger

from .edge_tts import TTSEngine as EdgeTTSEngine
from .tts_interface import TTSInterface

_FALLBACK_VOICE = "id-ID-GadisNeural"
_PARALLEL = threading.BoundedSemaphore(3)
_RETRIES = 2


def _real_key(value: str) -> str:
    """conf.yaml leaves '${FISH_API_KEY}' as-is when the variable is not set."""
    return "" if not value or value.startswith("${") else value


class TTSEngine(TTSInterface):
    file_extension: str = "mp3"

    def __init__(
        self,
        api_key: str,
        reference_id: str = "",
        latency: Literal["normal", "balanced", "low"] = "balanced",
        base_url: str = "https://api.fish.audio",
        model: str = "s3-pro",
        language: str = "id",
        speed: float = 1.0,
    ):
        self.api_key = _real_key(api_key)
        self.reference_id = reference_id
        self.latency = latency
        self.base_url = (base_url or "https://api.fish.audio").rstrip("/")
        self.model = model or "s3-pro"
        self.language = language
        self.speed = speed
        logger.info(f"Fish Audio TTS ready (model {self.model}, voice {reference_id or 'default'})")

    def _generate_once(self, text: str, file_name: str) -> str:
        body = {
            "text": text,
            "format": "mp3",
            "mp3_bitrate": 128,
            "latency": self.latency,
            "normalize": True,
        }
        if self.reference_id:
            body["reference_id"] = self.reference_id
        if self.language:
            body["language"] = self.language
        if self.speed and abs(self.speed - 1.0) > 0.01:
            body["prosody"] = {"speed": self.speed}
        r = requests.post(
            f"{self.base_url}/v1/tts",
            json=body,
            headers={"Authorization": f"Bearer {self.api_key}", "model": self.model},
            timeout=60,
            stream=True,
        )
        if r.status_code != 200:
            msg = r.text[:200]
            err = RuntimeError(f"Fish Audio {r.status_code}: {msg}")
            err.status_code = r.status_code  # type: ignore[attr-defined]
            raise err
        with open(file_name, "wb") as f:
            for chunk in r.iter_content(8192):
                if chunk:
                    f.write(chunk)
        return file_name

    def generate_audio(self, text, file_name_no_ext=None):
        file_name = self.generate_cache_file_name(file_name_no_ext, self.file_extension)
        last_error = None
        if self.api_key:
            for attempt in range(_RETRIES):
                with _PARALLEL:
                    try:
                        return self._generate_once(text, file_name)
                    except Exception as e:  # noqa: BLE001 - retried, then Edge TTS
                        last_error = e
                        status = getattr(e, "status_code", None)
                        if status is not None and status != 429 and status < 500:
                            break
                time.sleep(0.8 * (attempt + 1))
        else:
            last_error = "FISH_API_KEY belum diisi"
        logger.warning(f"Fish Audio failed ({last_error}), using Edge TTS for this sentence")
        if not hasattr(self, "_fallback"):
            self._fallback = EdgeTTSEngine(voice=_FALLBACK_VOICE, rate="+10%")
        return self._fallback.generate_audio(text, file_name_no_ext)
