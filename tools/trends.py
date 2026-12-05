#!/usr/bin/env python3
"""Khin trends collector: what is viral in Indonesia right now, every 15 minutes.

Sources
  - Google Trends Indonesia  (trends.google.com RSS, geo=ID)
  - X / Twitter trending     (trends24.in/indonesia)
  - News                     (detik, kompas, tribun)
  - TikTok trending + memes  (Gemini with Google Search: TikTok's own API needs a login)

Gemini (Google Search grounding) turns all of it into three short lines:
  Meme: ...
  Berita: ...
  Viral: ...
which are written to trends_today.txt (next to this script) and sent to Open-LLM-VTuber
(POST /studio/api/trends), where they are added to Khin's prompt as "[TRENDS HARI INI]".

Usage
  python trends.py           # once
  python trends.py --loop    # every 15 minutes (the Khin server starts this itself)

Keys: GEMINI_API_KEY from the environment or ~/.config/khin/keys.json (never printed).
Only the standard library is used.
"""

import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_FILE = os.path.join(HERE, "trends_today.txt")
RAW_FILE = os.path.join(HERE, "trends_raw.json")
LOG_FILE = os.path.join(HERE, "trends.log")
SERVER = os.environ.get("KHIN_SERVER", "http://localhost:12393")
INTERVAL = 15 * 60
GEMINI_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite"]
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
WIB = dt.timezone(dt.timedelta(hours=7))


def log(msg: str) -> None:
    line = f"{dt.datetime.now(WIB):%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if os.path.getsize(LOG_FILE) > 500_000:      # keep the log small
            with open(LOG_FILE, encoding="utf-8") as f:
                tail = f.readlines()[-500:]
            with open(LOG_FILE, "w", encoding="utf-8") as f:
                f.writelines(tail)
    except OSError:
        pass


def gemini_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "")
    try:
        with open(os.path.expanduser("~/.config/khin/keys.json"), encoding="utf-8") as f:
            key = json.load(f).get("GEMINI_API_KEY") or key
    except (OSError, ValueError):
        pass
    return key


def fetch(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "id-ID,id;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


# ------------------------------------------------------------------ sources
def google_trends(n: int = 15) -> list:
    root = ET.fromstring(fetch("https://trends.google.com/trending/rss?geo=ID"))
    ns = {"ht": "https://trends.google.com/trending/rss"}
    out = []
    for item in root.iter("item"):
        title = clean(item.findtext("title"))
        traffic = clean(item.findtext("ht:approx_traffic", namespaces=ns))
        news = [clean(x.findtext("ht:news_item_title", namespaces=ns)) for x in item.findall("ht:news_item", ns)][:1]
        out.append(f"{title} ({traffic})" + (f" - {news[0]}" if news and news[0] else ""))
    return out[:n]


def x_trends(n: int = 15) -> list:
    page = fetch("https://trends24.in/indonesia/")
    names = re.findall(r'class="?trend-link"?[^>]*>([^<]+)</a>', page)
    seen, out = set(), []
    for name in names:                       # first card = the latest hour
        name = clean(name)
        if name and name not in seen:
            seen.add(name)
            out.append(name)
        if len(out) >= n:
            break
    return out


def rss_titles(url: str, n: int) -> list:
    root = ET.fromstring(fetch(url))
    return [clean(i.findtext("title")) for i in root.iter("item")][:n]


def kompas(n: int) -> list:
    page = fetch("https://indeks.kompas.com/")
    titles = re.findall(r'<a[^>]+href="https://[a-z]+\.kompas\.com/read/[^"]+"[^>]*>\s*(?:<[^>]+>\s*)*([^<]{20,160})', page)
    out = []
    for t in titles:
        t = clean(t)
        if t and t not in out and "Kompas.com" not in t:
            out.append(t)
    return out[:n]


def news(n: int = 8) -> dict:
    out = {}
    for name, fn in (("detik", lambda: rss_titles("https://news.detik.com/rss", n)),
                     ("kompas", lambda: kompas(n)),
                     ("tribun", lambda: rss_titles("https://www.tribunnews.com/rss", n))):
        try:
            out[name] = fn()
        except Exception as e:      # one site down must not stop the others
            log(f"news {name} failed: {e}")
            out[name] = []
    return out


# ------------------------------------------------------------------ summary
PROMPT = """Kamu riset tren buat VTuber cewek Jaksel yang live di TikTok Indonesia. Sekarang {now} WIB.

Data mentah yang barusan diambil:
GOOGLE TRENDS INDONESIA: {gt}
X/TWITTER TRENDING INDONESIA: {xt}
BERITA TERBARU: {news}

Tugas:
1. SEARCH di Google: "tren TikTok Indonesia hari ini", "meme viral Indonesia hari ini", dan topik di atas yang belum jelas maksudnya.
2. Tulis PERSIS 3 baris, tanpa pembuka, tanpa markdown, tanpa link:
Meme: <4-6 meme / jokes / sound / tren lucu yang lagi viral HARI INI (termasuk TikTok), tiap item: nama + penjelasan super singkat, dipisah " | ">
Berita: <4-6 berita paling rame hari ini, tiap item 1 frasa singkat, dipisah " | ">
Viral: <5-8 topik / orang / hashtag yang lagi trending di X, TikTok, dan Google, tiap item + kenapa rame (singkat), dipisah " | ">
Pakai bahasa Indonesia santai. Hanya hal yang beneran ada di data / hasil search, jangan ngarang."""


def gemini_summary(raw: dict) -> str:
    key = gemini_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY belum ada")
    news_txt = " / ".join(f"{k}: " + " | ".join(v[:6]) for k, v in raw["news"].items() if v)
    prompt = PROMPT.format(now=f"{dt.datetime.now(WIB):%A %d %B %Y %H:%M}",
                           gt=" | ".join(raw["google"][:12]) or "-", xt=" | ".join(raw["x"][:15]) or "-",
                           news=news_txt or "-")
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"temperature": 0.6, "thinkingConfig": {"thinkingBudget": 0}}}
    last = None
    attempts = [(m, False) for m in GEMINI_MODELS]
    attempts.insert(1, (GEMINI_MODELS[0], True))      # retry once that insists on searching
    for model, insist in attempts:
        if insist:
            body["contents"][0]["parts"][0]["text"] = ("WAJIB pakai Google Search dulu sebelum jawab (cari meme & tren TikTok "
                                                         "Indonesia HARI INI), jangan cuma dari data mentah.\n\n" + prompt)
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.load(r)
            cand = d["candidates"][0]
            text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
            gm = cand.get("groundingMetadata") or {}
            queries = gm.get("webSearchQueries") or ([f"{len(gm['groundingChunks'])} sumber web"] if gm.get("groundingChunks") else None)
            lines = [l.strip(" *-") for l in text.splitlines() if re.match(r"\s*\**(Meme|Berita|Viral)\**\s*:", l)]
            if len(lines) >= 3 and not queries and not insist:
                last = f"{model}: answered without searching"
                log(f"summary skipped ({last}), asking again")
                fallback_lines = lines
                continue
            if len(lines) >= 3:
                log(f"summary by {model}, searched: {queries}")
                return "\n".join(re.sub(r"\*", "", l) for l in lines[:3])
            last = f"{model}: unexpected answer"
        except urllib.error.HTTPError as e:
            last = f"{model}: HTTP {e.code}"
        except Exception as e:
            last = f"{model}: {e}"
        log(f"summary failed ({last}), trying next")
    if "fallback_lines" in locals():               # no search happened, but the answer is usable
        return "\n".join(re.sub(r"\*", "", l) for l in fallback_lines[:3])
    raise RuntimeError(last or "gemini failed")


def plain_summary(raw: dict) -> str:
    """Without Gemini: straight from the sources."""
    heads = [t for v in raw["news"].values() for t in v[:2]]
    return "\n".join([
        "Meme: " + (" | ".join(x for x in raw["x"] if x.startswith("#"))[:400] or "-"),
        "Berita: " + (" | ".join(heads[:6]) or "-"),
        "Viral: " + (" | ".join(raw["x"][:6] + [g.split(" (")[0] for g in raw["google"][:4]]) or "-"),
    ])


# ------------------------------------------------------------------ run
def collect() -> str:
    raw = {"at": dt.datetime.now(WIB).isoformat()}
    for name, fn in (("google", google_trends), ("x", x_trends)):
        try:
            raw[name] = fn()
        except Exception as e:
            log(f"{name} failed: {e}")
            raw[name] = []
    raw["news"] = news()
    try:
        summary = gemini_summary(raw)
    except Exception as e:
        log(f"gemini summary unavailable ({e}), using the raw lists")
        summary = plain_summary(raw)
    raw["summary"] = summary
    stamp = f"(update {dt.datetime.now(WIB):%d %b %Y %H:%M} WIB)"
    text = f"{stamp}\n{summary}"
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    with open(RAW_FILE, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=1)
    log(f"saved {OUT_FILE} ({len(text)} chars): google={len(raw['google'])} x={len(raw['x'])} "
        f"news={sum(len(v) for v in raw['news'].values())}")
    return text


def send(text: str) -> None:
    req = urllib.request.Request(f"{SERVER}/studio/api/trends", data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            log(f"sent to Khin: {json.load(r)}")
    except Exception as e:
        log(f"Khin server not reachable ({e}); it reads trends_today.txt when it starts")


def main() -> None:
    loop = "--loop" in sys.argv
    while True:
        try:
            send(collect())
        except Exception as e:
            log(f"run failed: {e}")
        if not loop:
            break
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
