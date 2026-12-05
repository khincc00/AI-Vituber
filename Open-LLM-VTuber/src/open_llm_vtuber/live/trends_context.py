"""Today's memes / news / viral topics for Khin ("[TRENDS HARI INI]").

~/AI-VTuber/trends.py collects them every 15 minutes, writes trends_today.txt and POSTs the
text to /studio/api/trends. The text is added to the system prompt of every connection, so
Khin can talk about it (and the idle prompt of the "trendi" mode picks topics from it).

The server also starts trends.py --loop itself (see start_collector) so it runs whenever
Khin is live.
"""

import atexit
import os
import subprocess
import sys
import time
from typing import Any, Dict, Optional

from loguru import logger

TRENDS_DIR = os.path.expanduser(os.environ.get("KHIN_TRENDS_DIR", "~/AI-VTuber"))
TRENDS_FILE = os.path.join(TRENDS_DIR, "trends_today.txt")
SCRIPT = os.path.join(TRENDS_DIR, "trends.py")
MAX_AGE = 6 * 3600          # older than this = stale, not used

_state: Dict[str, Any] = {"text": "", "at": 0.0}
_proc: Optional[subprocess.Popen] = None


def _load_file() -> None:
    try:
        st = os.stat(TRENDS_FILE)
        with open(TRENDS_FILE, encoding="utf-8") as f:
            text = f.read().strip()
        if text and st.st_mtime > _state["at"]:
            _state.update(text=text, at=st.st_mtime)
    except OSError:
        pass


def current() -> str:
    if not _state["text"]:
        _load_file()
    if not _state["text"] or time.time() - _state["at"] > MAX_AGE:
        return ""
    return _state["text"]


def status() -> Dict[str, Any]:
    text = current()
    return {"text": text, "updated": _state["at"], "age_min": round((time.time() - _state["at"]) / 60, 1) if text else None}


def set_text(text: str) -> None:
    text = (text or "").strip()[:4000]
    if text:
        _state.update(text=text, at=time.time())
        logger.info(f"Trends updated ({len(text)} chars)")


def prompt_block() -> str:
    text = current()
    if not text:
        return ""
    return (
        "\n\n[TRENDS HARI INI] (update otomatis tiap 15 menit, ini yang lagi rame SEKARANG di Indonesia)\n"
        f"{text}\n"
        "Pakai info ini kalau nyambung sama obrolan, atau buat bahan ngomong pas sepi. "
        "Kalau ditanya hal yang nggak ada di sini, searching dulu, jangan ngarang."
    )


def start_collector() -> None:
    """Run ~/AI-VTuber/trends.py --loop in the background while the server runs."""
    global _proc
    if _proc is not None or not os.path.exists(SCRIPT):
        if not os.path.exists(SCRIPT):
            logger.info(f"Trends collector not found ({SCRIPT}), skipped")
        return
    try:
        _proc = subprocess.Popen([sys.executable, SCRIPT, "--loop"], cwd=TRENDS_DIR,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ.copy())
        atexit.register(stop_collector)
        logger.info(f"Trends collector started (pid {_proc.pid}, every 15 min)")
    except OSError as e:
        logger.warning(f"Could not start the trends collector: {e}")


def stop_collector() -> None:
    global _proc
    if _proc is not None and _proc.poll() is None:
        _proc.terminate()
    _proc = None
