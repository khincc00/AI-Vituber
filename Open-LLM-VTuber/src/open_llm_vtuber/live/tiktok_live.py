import asyncio
import json
import time
import traceback
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

import websockets
from loguru import logger

from .live_interface import LivePlatformInterface
from .song_request import SONGS, parse_song_command

try:
    from TikTokLive import TikTokLiveClient
    from TikTokLive.events import (
        CommentEvent,
        ConnectEvent,
        GiftEvent,
        JoinEvent,
        LiveEndEvent,
    )
    from TikTokLive.client.errors import UserNotFoundError, UserOfflineError

    TIKTOKLIVE_AVAILABLE = True
except ImportError as e:
    TIKTOKLIVE_AVAILABLE = False
    logger.warning(f"TikTokLive import failed: {e}")


DEFAULT_PROXY_URL = "ws://localhost:12393/proxy-ws"
OFFLINE_RETRY_SECONDS = 30
# A dropped connection during a live is retried quickly
ERROR_RETRY_SECONDS = 5
MAX_COMMENT_CHARS = 200
MAX_NAMES_IN_GREETING = 5
MAX_GIFTS_PER_BATCH = 5
# When this many comments are waiting, answer several in one reply so none fall far behind
BUSY_CHAT_THRESHOLD = 3
MAX_COMMENTS_PER_BATCH = 3
FEED_SIZE = 60
DISPATCH_TICK_SECONDS = 0.3
# If the server never confirms a reply started/ended, stop waiting after this long.
START_TIMEOUT_SECONDS = 15
BUSY_TIMEOUT_SECONDS = 90


def _display_name(user: Any) -> str:
    """Best available display name for a TikTok user."""
    if user is None:
        return "seseorang"
    name = getattr(user, "nickname", "") or getattr(user, "unique_id", "") or ""
    name = " ".join(str(name).split())
    return name[:40] or "seseorang"


def _user_key(user: Any) -> str:
    """Stable identity for a TikTok user (username, falling back to nickname)."""
    if user is None:
        return ""
    key = getattr(user, "unique_id", "") or getattr(user, "nickname", "") or ""
    return str(key).strip().lower()


# Viewers who sent at least one coin, per streamer. Kept at module level so a
# reconnect during the same server run still remembers who already gave a gift.
_GIFTERS_BY_STREAMER: Dict[str, Set[str]] = {}


class TikTokLivePlatform(LivePlatformInterface):
    """
    TikTok Live platform client.

    Reads comments, gifts and viewer joins from a TikTok live stream and forwards
    them to the VTuber through the proxy WebSocket as text input, one at a time:
    - Nothing is sent while the AI is talking; the next item goes out only after
      the server reports the previous reply finished (conversation-chain-end).
    - Priority: gift thank-yous, then comments from viewers who sent a gift,
      then all other comments (one comment per reply), then greetings.
    - Every comment is answered unless max_comment_age_seconds /
      max_pending_comments are set above 0 (0 = no limit).
    - Gifts are thanked once per gift streak (combo). Only viewers who sent at
      least one coin are greeted when they join; other joins are ignored.
    """

    def __init__(
        self,
        username: str,
        greet_interval_seconds: float = 15.0,
        max_comment_age_seconds: float = 0.0,
        max_pending_comments: int = 0,
        proxy_url: str = DEFAULT_PROXY_URL,
    ):
        if not TIKTOKLIVE_AVAILABLE:
            raise ImportError("TikTokLive library is required for TikTok live")

        self.username = username.strip().lstrip("@")
        self._greet_interval = max(1.0, greet_interval_seconds)
        # 0 (or less) means no limit: every comment is answered
        self._max_comment_age = max(0.0, float(max_comment_age_seconds or 0))
        self._max_pending_comments = max(0, int(max_pending_comments or 0))
        self._proxy_url = proxy_url

        self._websocket: Optional[websockets.WebSocketClientProtocol] = None
        self._connected = False
        self._running = False
        self._message_handlers: List[Callable[[Dict[str, Any]], None]] = []

        # (received_at, name, text, user_key)
        self._pending_comments: List[Tuple[float, str, str, str]] = []
        self._gifters = _GIFTERS_BY_STREAMER.setdefault(self.username.lower(), set())
        # AI talking state, from the server's conversation start/end signals
        self._ai_busy = False
        self._busy_since = 0.0
        self._awaiting_start = False
        self._last_greet = 0.0
        self._pending_joins: List[str] = []
        self._pending_gifts: List[Tuple[str, str, int]] = []
        # Ready-made prompts (song request confirmations), spoken right after gifts
        self._pending_notes: List[str] = []
        # A message whose send failed; it goes out first on the next try
        self._retry_message: Optional[str] = None
        # The AI is talking on its own (proactive speak); comments may cut it off
        self._proactive = False
        # Events created before this moment (history TikTok sends on connect) are skipped
        self._connected_at = 0.0
        self._client: Optional["TikTokLiveClient"] = None

        # Status and recent events, read by the control panel
        self.state = "idle"
        self.feed: Deque[Dict[str, Any]] = deque(maxlen=FEED_SIZE)

    # ---------------------------------------------------------------- status

    def _set_state(self, state: str) -> None:
        self.state = state
        logger.info(f"[TikTok] state: {state}")

    def _log_event(self, kind: str, text: str) -> None:
        self.feed.append({"time": time.strftime("%H:%M:%S"), "kind": kind, "text": text})

    # ------------------------------------------------------------------ proxy

    @property
    def is_connected(self) -> bool:
        try:
            if self._websocket is None or not self._connected:
                return False
            if hasattr(self._websocket, "closed"):
                return not self._websocket.closed
            if hasattr(self._websocket, "open"):
                return self._websocket.open
            return True
        except Exception:
            return False

    async def connect(self, proxy_url: str) -> bool:
        try:
            # max_size=None: the server broadcasts voice audio, and long ElevenLabs
            # sentences exceed the default 1 MB limit, which used to drop this connection.
            self._websocket = await websockets.connect(
                proxy_url, ping_interval=20, ping_timeout=10, close_timeout=5, max_size=None
            )
            self._connected = True
            logger.info(f"Connected to proxy at {proxy_url}")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to proxy: {e}")
            return False

    async def disconnect(self) -> None:
        self._running = False
        if self._client:
            try:
                await self._client.disconnect()
            except Exception as e:
                logger.debug(f"Error while stopping TikTok client: {e}")
            self._client = None
        if self._websocket:
            try:
                await self._websocket.close()
            except Exception as e:
                logger.debug(f"Error while closing WebSocket: {e}")
        self._connected = False
        logger.info("Disconnected from TikTok Live and proxy server")

    async def send_message(self, text: str) -> bool:
        """Send a text input to the VTuber through the proxy."""
        if not self.is_connected:
            logger.warning("Proxy not connected, reconnecting...")
            if not await self.connect(self._proxy_url):
                return False
        try:
            await self._websocket.send(json.dumps({"type": "text-input", "text": text}))
            logger.info(f"Sent to VTuber: {text}")
            return True
        except Exception as e:
            logger.error(f"Error sending message to proxy: {e}")
            self._connected = False
            return False

    async def register_message_handler(
        self, handler: Callable[[Dict[str, Any]], None]
    ) -> None:
        self._message_handlers.append(handler)

    async def handle_incoming_messages(self, message: Dict[str, Any]) -> None:
        """Track whether the AI is talking, then pass messages to handlers."""
        if message.get("type") == "full-text" and message.get("text") == "AI wants to speak something...":
            self._proactive = True
        if message.get("type") == "control":
            if message.get("text") == "conversation-chain-end":
                self._proactive = False
            if message.get("text") == "conversation-chain-start":
                self._ai_busy = True
                self._awaiting_start = False
                self._busy_since = time.time()
            elif message.get("text") == "conversation-chain-end":
                self._ai_busy = False
                self._awaiting_start = False
        for handler in self._message_handlers:
            try:
                await asyncio.to_thread(handler, message)
            except Exception as e:
                logger.error(f"Error in message handler: {e}")

    async def start_receiving(self) -> None:
        """
        Drain messages the server broadcasts to proxy clients (audio, text, etc.).
        They are not needed here, but must be read so the connection stays healthy.
        """
        while self._running:
            if not self.is_connected:
                await asyncio.sleep(1)
                continue
            try:
                data = json.loads(await self._websocket.recv())
                await self.handle_incoming_messages(data)
            except websockets.exceptions.ConnectionClosed as e:
                logger.warning(f"Proxy connection closed ({e}), reconnecting now")
                self._connected = False
                # Talking signals were missed while disconnected; the proxy queue still
                # keeps replies in order, so do not hold comments and gifts back.
                self._ai_busy = False
                self._awaiting_start = False
                self._proactive = False
                await self.connect(self._proxy_url)
            except Exception as e:
                logger.debug(f"Error receiving from proxy: {e}")
                await asyncio.sleep(1)

    # ----------------------------------------------------------- TikTok side

    async def _on_connect(self, _event: "ConnectEvent") -> None:
        self._set_state("live")
        self._connected_at = time.time()
        self._log_event("info", f"Terhubung ke live @{self.username} (chat lama nggak dibaca, mulai dari sekarang)")
        SONGS.start_auto_play()

    async def _on_comment(self, event: "CommentEvent") -> None:
        text = (getattr(event, "content", "") or getattr(event, "comment", "") or "").strip()
        if not text:
            return
        if self._is_history(event):
            return
        user = getattr(event, "user", None)
        name = _display_name(user)
        text = " ".join(text.split())[:MAX_COMMENT_CHARS]
        self._log_event("comment", f"{name}: {text}")
        query = parse_song_command(text)
        if query and SONGS.requests_enabled:
            asyncio.create_task(self._request_song(query, name, _user_key(user)))
            return
        self._pending_comments.append((time.time(), name, text, _user_key(user)))

    async def _request_song(self, query: str, name: str, key: str) -> None:
        try:
            note = await SONGS.request(query, name, key, from_chat=True)
        except Exception as e:  # noqa: BLE001 - a failed request must not stop the reader
            logger.error(f"[TikTok] song request failed: {e}")
            return
        if note:
            self._pending_notes.append(note)

    async def _on_join(self, event: "JoinEvent") -> None:
        if self._is_history(event):
            return
        user = getattr(event, "user", None)
        name = _display_name(user)
        # Only viewers who already sent a coin get greeted.
        if _user_key(user) in self._gifters:
            if name not in self._pending_joins:
                self._pending_joins.append(name)
            self._log_event("join", f"{name} masuk (pernah gift, disapa)")
        else:
            self._log_event("join", f"{name} masuk")

    async def _on_gift(self, event: "GiftEvent") -> None:
        user = getattr(event, "user", None)
        gift = getattr(event, "gift", None)
        # Every TikTok gift costs at least 1 coin, so any gift makes the sender a supporter.
        key = _user_key(user)
        if key:
            self._gifters.add(key)
        # Streakable gifts fire repeatedly during a combo; thank once when it ends.
        # Gifts from before we connected still count as support but are not thanked again.
        if getattr(event, "streaking", False) or self._is_history(event):
            return
        name = _display_name(user)
        gift_name = (getattr(gift, "name", "") or "gift").strip() or "gift"
        count = max(1, int(getattr(event, "repeat_count", 1) or 1))
        self._pending_gifts.append((name, gift_name, count))
        self._log_event("gift", f"{name} kirim {gift_name} x{count}")

    async def _on_live_end(self, _event: "LiveEndEvent") -> None:
        self._log_event("info", "Live selesai")
        self._set_state("live_ended")

    def _drop_stale_comments(self) -> None:
        """Optional backlog limits; both are off (0) by default so every comment is answered."""
        now = time.time()
        fresh = self._pending_comments
        if self._max_comment_age > 0:
            fresh = [c for c in fresh if now - c[0] <= self._max_comment_age]
        skipped = len(self._pending_comments) - len(fresh)
        if self._max_pending_comments > 0 and len(fresh) > self._max_pending_comments:
            skipped += len(fresh) - self._max_pending_comments
            fresh = fresh[-self._max_pending_comments :]
        if skipped:
            logger.info(f"[TikTok] skipped {skipped} old comment(s)")
        self._pending_comments = fresh

    def _pop_next_comment(self) -> Optional[Tuple[float, str, str, str]]:
        """Oldest comment from a viewer who sent a gift, otherwise the oldest comment."""
        for i, comment in enumerate(self._pending_comments):
            if comment[3] and comment[3] in self._gifters:
                return self._pending_comments.pop(i)
        return self._pending_comments.pop(0) if self._pending_comments else None

    def _has_pending(self) -> bool:
        return bool(self._retry_message or self._pending_gifts or self._pending_notes or self._pending_comments)

    def _is_history(self, event: Any) -> bool:
        """True for events created before we connected (TikTok replays recent chat on connect)."""
        common = getattr(event, "common", None)
        created = getattr(common, "create_time", 0) or 0
        if not created or not self._connected_at:
            return False
        seconds = created / 1000 if created > 1e11 else created
        return seconds < self._connected_at - 2

    def _next_message(self) -> Optional[str]:
        """Pick the next thing to say: gifts, then gifters' comments, other comments, greetings."""
        if self._retry_message:
            message, self._retry_message = self._retry_message, None
            return message
        self._drop_stale_comments()
        if self._pending_gifts:
            batch = self._pending_gifts[:MAX_GIFTS_PER_BATCH]
            del self._pending_gifts[:MAX_GIFTS_PER_BATCH]
            lines = " | ".join(
                f"penonton bernama {name} ngasih gift '{gift}'"
                + (f" sebanyak {count}" if count > 1 else "")
                for name, gift, count in batch
            )
            return (
                f"Ada gift masuk di live: {lines}\n"
                "Bilang makasih dengan HEBOH ke NAMA PENGIRIMNYA (bukan nama gift-nya), manjain dia kayak sultan, "
                "boleh pake aksi [jump] atau [dance]. Maksimal 2 kalimat."
            )
        if self._pending_notes:
            return self._pending_notes.pop(0)
        if len(self._pending_comments) >= BUSY_CHAT_THRESHOLD:
            batch = []
            while self._pending_comments and len(batch) < MAX_COMMENTS_PER_BATCH:
                batch.append(self._pop_next_comment())
            lines = "\n".join(
                f'- {name}'
                + (" (pendukung, udah kirim gift)" if key in self._gifters else "")
                + f': "{text}"'
                for _received, name, text, key in batch
            )
            return (
                f"Chat lagi rame, ada {len(batch)} komen sekaligus:\n{lines}\n"
                "Jawab SEMUANYA satu per satu, jangan ada yang dilewatin: tiap orang 1 kalimat, "
                "sebut namanya tanpa @, tanpa halo. Pendukung dijawab duluan."
            )
        comment = self._pop_next_comment()
        if comment:
            _received, name, text, key = comment
            if key in self._gifters:
                return (
                    f'{name} (dia pendukung live, udah kirim gift) komen: "{text}"\n'
                    "Jawab isinya dengan manis dan niat karena dia VIP, panggil namanya tanpa @, tanpa halo, maksimal 2 kalimat."
                )
            return (
                f'{name} (belum pernah kirim gift) komen: "{text}"\n'
                "Langsung jawab isinya, panggil namanya tanpa @, tanpa halo, maksimal 2 kalimat. "
                "Boleh roasting lucu atau selipin minta gift kalo pas, jangan tiap kali."
            )
        if self._pending_joins and time.time() - self._last_greet >= self._greet_interval:
            names = self._pending_joins
            self._pending_joins = []
            self._last_greet = time.time()
            shown = ", ".join(names[:MAX_NAMES_IN_GREETING])
            extra = len(names) - MAX_NAMES_IN_GREETING
            if extra > 0:
                shown += f", dan {extra} orang lainnya"
            return (
                f"{shown} (pendukung yang pernah kirim gift) baru masuk ke live. "
                "Sapa pake 'halo' dan 'selamat datang', sebut namanya, 1 kalimat aja."
            )
        return None

    async def _dispatch_loop(self) -> None:
        """Send one item at a time, only when the AI has finished talking."""
        while self._running:
            await asyncio.sleep(DISPATCH_TICK_SECONDS)
            now = time.time()
            # The AI's own filler talk does not block comments: the proxy interrupts it.
            if self._ai_busy and self._proactive and self._has_pending():
                self._ai_busy = False
                self._proactive = False
            if self._ai_busy:
                waited = now - self._busy_since
                limit = START_TIMEOUT_SECONDS if self._awaiting_start else BUSY_TIMEOUT_SECONDS
                if waited < limit:
                    continue
                logger.warning("[TikTok] no reply signal from server, continuing")
                self._ai_busy = False
                self._awaiting_start = False
            message = self._next_message()
            if not message:
                continue
            # Mark busy right away so nothing else is sent before the reply starts.
            self._ai_busy = True
            self._awaiting_start = True
            self._busy_since = now
            if not await self.send_message(message):
                self._ai_busy = False
                self._awaiting_start = False
                # Keep it: the same message is sent again on the next tick
                self._retry_message = message
                await asyncio.sleep(1)

    async def _watch_tiktok(self) -> None:
        """Connect to the TikTok live, waiting and retrying while the user is offline."""
        while self._running:
            client = TikTokLiveClient(unique_id=f"@{self.username}")
            client.add_listener(ConnectEvent, self._on_connect)
            client.add_listener(CommentEvent, self._on_comment)
            client.add_listener(JoinEvent, self._on_join)
            client.add_listener(GiftEvent, self._on_gift)
            client.add_listener(LiveEndEvent, self._on_live_end)
            self._client = client
            retry_seconds = OFFLINE_RETRY_SECONDS
            try:
                self._set_state("connecting")
                # Only chat from this (re)connection on: older messages TikTok replays are skipped
                self._connected_at = time.time()
                await client.connect()
            except UserOfflineError:
                self._set_state("offline")
                self._log_event(
                    "info",
                    f"@{self.username} belum live, coba lagi tiap {OFFLINE_RETRY_SECONDS} detik",
                )
            except UserNotFoundError:
                self._set_state("not_found")
                self._log_event("error", f"Akun @{self.username} tidak ditemukan")
                self._running = False
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._set_state("error")
                self._log_event("error", f"Koneksi TikTok putus, nyambung lagi dalam {ERROR_RETRY_SECONDS} detik ({e})")
                logger.warning(f"[TikTok] connection error: {e!r}")
                logger.debug(traceback.format_exc())
                retry_seconds = ERROR_RETRY_SECONDS
            finally:
                self._client = None
            if self._running:
                await asyncio.sleep(retry_seconds)

    async def run(self) -> None:
        self._running = True
        tasks: List[asyncio.Task] = []
        try:
            if not await self.connect(self._proxy_url):
                self._set_state("error")
                self._log_event(
                    "error", "Tidak bisa terhubung ke server VTuber (proxy-ws). Pastikan enable_proxy: true."
                )
                return
            tasks = [
                asyncio.create_task(self.start_receiving()),
                asyncio.create_task(self._dispatch_loop()),
            ]
            await self._watch_tiktok()
        except (KeyboardInterrupt, asyncio.CancelledError):
            logger.info("Shutting down TikTok live client")
        finally:
            self._running = False
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.disconnect()
            if self.state not in ("not_found", "error"):
                self._set_state("stopped")
