"""
Screen mode for Khin Studio: the studio page sends the latest frame of the shared
screen here, and the proxy attaches it to messages going to the AI, so Khin can see
what is on screen when she answers the host, TikTok comments, or talks by herself.
"""

import time
from typing import Any, Dict, Optional

# A frame older than this is treated as stale (screen share stopped or tab closed).
FRESH_SECONDS = 15


class ScreenShare:
    def __init__(self) -> None:
        self.frame: Optional[str] = None  # data:image/jpeg;base64,...
        self.updated = 0.0
        self.all_messages = True  # also comments / proactive talk, not only the host

    def set_frame(self, data_url: str, all_messages: bool) -> None:
        self.frame = data_url
        self.updated = time.time()
        self.all_messages = all_messages

    def stop(self) -> None:
        self.frame = None
        self.updated = 0.0

    @property
    def active(self) -> bool:
        return self.frame is not None and time.time() - self.updated < FRESH_SECONDS

    def attach(self, message: Dict[str, Any]) -> Dict[str, Any]:
        """Return the message with the current screen frame added (if screen mode is on)."""
        if not self.active or message.get("images"):
            return message
        kind = message.get("type")
        if kind not in ("text-input", "ai-speak-signal"):
            return message
        if not self.all_messages and not message.get("from_host"):
            return message
        return {
            **message,
            "images": [{"source": "screen", "data": self.frame, "mime_type": "image/jpeg"}],
        }


SCREEN = ScreenShare()
