"""
Song requests for TikTok live (same behaviour as the Khin Android app).

- Viewers type "!lagu judul" (also !request, !req, !sr, !song, !play, !putar, with / or .)
  or paste a YouTube link. The song is searched on YouTube and queued.
- At most MAX_SONGS in the queue and MAX_SONGS_PER_VIEWER per viewer.
- When nobody has requested anything, songs from the auto playlist play; a request
  replaces an auto song right away.
- The /live avatar page plays the music with the YouTube player (see live_music.js)
  and turns it down while Khin talks.
- Settings (on/off, auto play, playlist, volume) are saved in song_settings.json.
"""

import asyncio
import json
import os
import random
import re
import time
from collections import deque
from dataclasses import asdict, dataclass
from typing import Callable, Deque, List, Optional, Tuple

import httpx
from loguru import logger

MAX_SONGS = 20
MAX_SONGS_PER_VIEWER = 2
MAX_SONG_SECONDS = 10 * 60
SETTINGS_PATH = "song_settings.json"

DEFAULT_AUTO_PLAYLIST = """Mariya Takeuchi Plastic Love
Miki Matsubara Mayonaka no Door Stay With Me
Tatsuro Yamashita Ride on Time
Anri Remember Summer Days
Taeko Ohnuki 4:00 AM
Junko Yagami Bay City
Tomoko Aran Midnight Pretenders
Meiko Nakahara Fantasy
Mai Yamane Tasogare
Yurie Kokubu Just A Joke
Fujii Kaze Shinunoga E-Wa
YOASOBI Yoru ni Kakeru
Vaundy Odoriko
Official HIGE DANdism Pretender
Kenshi Yonezu Lemon
Aimyon Kimi wa Rock wo Kikanai
Yorushika Tada Kimi ni Hare"""

_SONG_CMD = re.compile(r"^\s*[!/.](lagu|request|req|sr|song|play|putar)\s+(.+)$", re.IGNORECASE)
_VIDEO_ID = re.compile(r"(?:youtu\.be/|[?&]v=|/shorts/|/embed/|/live/)([A-Za-z0-9_-]{11})")
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)


def parse_song_command(text: str) -> Optional[str]:
    """'!lagu tulus hati-hati di jalan' -> 'tulus hati-hati di jalan', otherwise None."""
    m = _SONG_CMD.match(text.strip())
    if not m:
        return None
    query = m.group(2).strip()[:120]
    return query or None


def extract_video_id(text: str) -> Optional[str]:
    m = _VIDEO_ID.search(text)
    return m.group(1) if m else None


def parse_duration(text: str) -> Optional[int]:
    """'3:45' -> 225, '1:02:03' -> 3723."""
    total = 0
    for part in re.split(r"[:.]", text.strip()):
        if not part.isdigit():
            return None
        total = total * 60 + int(part)
    return total


def parse_search_html(html: str, max_seconds: int = MAX_SONG_SECONDS) -> Optional[Tuple[str, str]]:
    """First normal video (not live, at most max_seconds long) on a YouTube results page."""
    found = parse_search_results(html, max_seconds, limit=1)
    return found[0] if found else None


def parse_search_results(
    html: str, max_seconds: int = MAX_SONG_SECONDS, limit: int = 6
) -> List[Tuple[str, str]]:
    """
    Normal videos (not live, at most max_seconds long) on a YouTube results page, in order.
    Field order inside a videoRenderer changes between YouTube versions, so each field
    is looked up inside the renderer's block instead of relying on its position.
    """
    out: List[Tuple[str, str]] = []
    marker = '"videoRenderer":{'
    starts = [m.start() for m in re.finditer(re.escape(marker), html)]
    for n, at in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(html)
        block = html[at : min(end, at + 30000)]
        v = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', block)
        t = re.search(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', block)
        if not v or not t:
            continue
        try:
            title = json.loads('"' + t.group(1) + '"')
        except ValueError:
            title = t.group(1)
        len_at = block.find('"lengthText"')
        if len_at < 0:
            continue  # live stream or premiere
        d = re.compile(r'"simpleText":"([0-9:.]+)"').search(block, len_at)
        seconds = parse_duration(d.group(1)) if d else None
        if seconds is None or seconds > max_seconds:
            continue
        out.append((v.group(1), title))
        if len(out) >= limit:
            break
    return out


class SongNotFound(Exception):
    pass


async def youtube_find(query: str) -> Tuple[str, str]:
    """(video_id, title) for a link or a search. Uses YOUTUBE_API_KEY when set."""
    headers = {
        "User-Agent": _UA,
        "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
        "Cookie": "CONSENT=YES+1; SOCS=CAI",
    }
    async with httpx.AsyncClient(headers=headers, timeout=15, follow_redirects=True) as http:
        vid = extract_video_id(query)
        if vid:
            r = await http.get(
                "https://www.youtube.com/oembed",
                params={"format": "json", "url": f"https://www.youtube.com/watch?v={vid}"},
            )
            if r.status_code in (401, 403):
                raise SongNotFound("video ini nggak boleh diputar di luar YouTube")
            if r.status_code != 200:
                raise SongNotFound("video nggak ketemu")
            return vid, r.json().get("title", "video YouTube")

        key = os.getenv("YOUTUBE_API_KEY", "").strip()
        if key:
            r = await http.get(
                "https://www.googleapis.com/youtube/v3/search",
                params={"part": "snippet", "type": "video", "videoEmbeddable": "true",
                        "maxResults": 1, "q": query, "key": key},
            )
            r.raise_for_status()
            items = r.json().get("items") or []
            if not items:
                raise SongNotFound("lagu nggak ketemu")
            title = (items[0]["snippet"].get("title", "")
                     .replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'"))
            return items[0]["id"]["videoId"], title

        # YouTube sometimes serves a page layout without normal video results; ask again
        candidates: List[Tuple[str, str]] = []
        for hl in ("id", "en", "id"):
            r = await http.get("https://www.youtube.com/results", params={"search_query": query, "hl": hl})
            r.raise_for_status()
            candidates = parse_search_results(r.text)
            if candidates:
                break
            await asyncio.sleep(0.5)
        if not candidates:
            raise SongNotFound("lagu nggak ketemu")
        # Many official uploads (often Japanese labels) block playing outside YouTube;
        # oEmbed answers 401/403 for those, so take the first one that may be embedded.
        for vid, title in candidates:
            check = await http.get(
                "https://www.youtube.com/oembed",
                params={"format": "json", "url": f"https://www.youtube.com/watch?v={vid}"},
            )
            if check.status_code == 200:
                return vid, title
        raise SongNotFound("semua hasilnya nggak boleh diputar di luar YouTube")


@dataclass
class Song:
    id: str
    title: str
    by: str
    by_key: str = ""
    auto: bool = False


class SongManager:
    """Queue and player state. The /live page polls state() and reports ended/failed."""

    def __init__(self, finder: Callable = youtube_find, settings_path: str = SETTINGS_PATH):
        self._find = finder
        self._settings_path = settings_path
        self.requests_enabled = True
        self.auto_play = True
        self.auto_playlist = DEFAULT_AUTO_PLAYLIST
        self.volume = 60
        self._load_settings()

        self.token = 0
        self.current: Optional[Song] = None
        self.paused = False
        self.queue: List[Song] = []
        self._recent_auto: Deque[str] = deque()
        self._auto_task: Optional[asyncio.Task] = None
        # Recent song activity, shown in the control panel
        self.events: Deque[dict] = deque(maxlen=30)

    def log(self, kind: str, text: str) -> None:
        logger.info(f"[Song] {text}")
        self.events.append({"time": time.strftime("%H:%M:%S"), "kind": kind, "text": text})

    # ------------------------------------------------------------ settings

    def _load_settings(self) -> None:
        try:
            with open(self._settings_path, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            return
        self.requests_enabled = bool(s.get("requests_enabled", self.requests_enabled))
        self.auto_play = bool(s.get("auto_play", self.auto_play))
        self.auto_playlist = str(s.get("auto_playlist", self.auto_playlist))
        self.volume = max(0, min(100, int(s.get("volume", self.volume))))

    def _save_settings(self) -> None:
        data = {"requests_enabled": self.requests_enabled, "auto_play": self.auto_play,
                "auto_playlist": self.auto_playlist, "volume": self.volume}
        try:
            with open(self._settings_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as e:
            logger.warning(f"Could not save song settings: {e}")

    def update_settings(self, **kw) -> None:
        if "requests_enabled" in kw:
            self.requests_enabled = bool(kw["requests_enabled"])
        if "volume" in kw:
            self.volume = max(0, min(100, int(kw["volume"])))
        if "auto_playlist" in kw:
            self.auto_playlist = str(kw["auto_playlist"])
        if "auto_play" in kw:
            self.auto_play = bool(kw["auto_play"])
            if not self.auto_play:
                if self._auto_task:
                    self._auto_task.cancel()
                if self.current and self.current.auto:
                    self.skip()
        self._save_settings()
        if self.auto_play:
            self.start_auto_play()

    def playlist_lines(self) -> List[str]:
        return [line.strip() for line in self.auto_playlist.splitlines() if line.strip()]

    # ---------------------------------------------------------------- state

    def state(self) -> dict:
        return {
            "token": self.token,
            "id": self.current.id if self.current else "",
            "paused": self.paused,
            "volume": self.volume,
            "current": asdict(self.current) if self.current else None,
            "queue": [asdict(s) for s in self.queue],
            "requests_enabled": self.requests_enabled,
            "auto_play": self.auto_play,
            "auto_playlist": self.auto_playlist,
            "default_playlist": DEFAULT_AUTO_PLAYLIST,
            "events": list(self.events),
        }

    def _play(self, song: Optional[Song]) -> None:
        self.token += 1
        self.current = song
        self.paused = False

    # ------------------------------------------------------------- requests

    async def request(self, query: str, by: str, by_key: str = "", from_chat: bool = False) -> Optional[str]:
        """
        Find and queue a song. Returns a short instruction for Khin to confirm out
        loud (chat requests only), or None when nothing should be said.
        """
        if from_chat:
            mine = sum(1 for s in self.queue if s.by_key == by_key)
            mine += 1 if self.current and self.current.by_key == by_key else 0
            if by_key and mine >= MAX_SONGS_PER_VIEWER:
                self.log("info", f"Request {by} ditolak: udah punya {MAX_SONGS_PER_VIEWER} lagu di antrean")
                return None
            if len(self.queue) >= MAX_SONGS:
                self.log("info", f"Antrean lagu penuh ({MAX_SONGS})")
                return None
        self.log("song", f'Nyari lagu "{query}" (dari {by})...')
        try:
            vid, title = await self._find(query)
        except Exception as e:  # noqa: BLE001 - any search failure is reported the same way
            why = str(e) if isinstance(e, SongNotFound) else "pencarian YouTube error"
            self.log("error", f'Lagu "{query}" gagal: {why}')
            if from_chat and isinstance(e, SongNotFound):
                return f'{by} request lagu "{query}" tapi {why}. Bilang singkat dan suruh coba judul lain, 1 kalimat.'
            return None
        position = self._add(Song(vid, title, by, by_key))
        self.log("song", f"Memutar: {title}" if position == 0 else f"Antrean #{position}: {title}")
        if not from_chat:
            return None
        where = "dan langsung diputar sekarang." if position == 0 else f", masuk antrean nomor {position}."
        return f'{by} request lagu "{title}" {where}\nKonfirmasi singkat dengan semangat, sebut namanya, 1 kalimat.'

    def _add(self, song: Song) -> int:
        """0 when the song starts right away, otherwise its place in the queue."""
        if self.current is None or (self.current.auto and not song.auto):
            if self._auto_task:
                self._auto_task.cancel()
            self._play(song)
            return 0
        self.queue.append(song)
        return len(self.queue)

    def skip(self) -> None:
        nxt = self.queue.pop(0) if self.queue else None
        self._play(nxt)
        if nxt:
            self.log("song", f"Memutar: {nxt.title}")
        else:
            self.start_auto_play()

    def toggle_pause(self) -> None:
        if self.current:
            self.paused = not self.paused

    def remove(self, index: int) -> None:
        if 0 <= index < len(self.queue):
            self.queue.pop(index)

    def ended(self, token: int) -> None:
        """From the player. Old tokens are ignored so one 'ended' never skips two songs."""
        if token == self.token:
            self.skip()

    def failed(self, token: int, code: int) -> None:
        if token != self.token:
            return
        why = {101: "pemilik video melarang diputar di luar YouTube",
               150: "pemilik video melarang diputar di luar YouTube",
               100: "video sudah dihapus / private"}.get(code, f"error pemutar {code}")
        self.log("error", f'Lagu "{self.current.title if self.current else "?"}" dilewati: {why}')
        self.skip()

    # ------------------------------------------------------------ auto play

    def start_auto_play(self) -> None:
        """Nothing playing and nothing requested: play a song from the auto playlist."""
        if not self.auto_play or self.current is not None or self.queue:
            return
        if self._auto_task and not self._auto_task.done():
            return
        lines = self.playlist_lines()
        if not lines:
            return
        try:
            self._auto_task = asyncio.get_running_loop().create_task(self._auto_pick(lines))
        except RuntimeError:
            pass  # no event loop (called outside the server)

    async def _auto_pick(self, lines: List[str]) -> None:
        fresh = [q for q in lines if q not in self._recent_auto] or lines
        for query in random.sample(fresh, min(3, len(fresh))):
            try:
                vid, title = await self._find(query)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                self.log("error", f'Lagu otomatis "{query}" gagal: {e}')
                continue
            if self.current is not None or self.queue or not self.auto_play:
                return
            self._recent_auto.append(query)
            while len(self._recent_auto) > min(4, len(lines) - 1):
                self._recent_auto.popleft()
            self._play(Song(vid, title, "otomatis", auto=True))
            self.log("song", f"Lagu otomatis: {title}")
            return


# One player for the whole server (the /live page and the TikTok reader share it).
SONGS = SongManager()
