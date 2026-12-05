"""Khin Studio characters: pick which avatar is live and what she is called.

characters.json (project root):
    {"active": "batgirl",
     "characters": [{"id": "batgirl", "name": "Khin", "model": "BatGirl", "kind": "live2d",
                     "view": {"zoom": 1, "x": 0, "y": 0}}, ...]}

- model: the model_dict.json entry the frontend loads. A 2D puppet character uses a hidden
  Live2D proxy (its model_dict entry) for the expression / lip-sync / motion pipeline, and
  live_puppet.js draws the puppet on top (see model_dict "render2d").
- name: the AI uses it as its own name. The persona texts are written with "Khin"; the word
  is swapped for the active name when the system prompt is built.
- view: zoom / x / y of the avatar on /live, kept per character.
"""

import json
import os
import re
from typing import Any, Dict, List, Optional

from loguru import logger

CHAR_FILE = "characters.json"
CONF_FILE = "conf.yaml"
PERSONA_NAME = "Khin"   # the name the persona texts are written with

DEFAULT = {
    "active": "batgirl",
    "characters": [
        {"id": "batgirl", "name": "Khin", "model": "BatGirl", "kind": "live2d"},
        {"id": "ababa2d", "name": "Ababa", "model": "ababa2d", "kind": "2d"},
    ],
}


def _load() -> Dict[str, Any]:
    try:
        with open(CHAR_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data.get("characters"), list) and data["characters"]:
            return data
    except (OSError, ValueError):
        pass
    return json.loads(json.dumps(DEFAULT))


def _save(data: Dict[str, Any]) -> None:
    with open(CHAR_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def _find(data: Dict[str, Any], cid: str) -> Optional[Dict[str, Any]]:
    for c in data["characters"]:
        if c.get("id") == cid:
            return c
    return None


def active() -> Dict[str, Any]:
    data = _load()
    return _find(data, data.get("active", "")) or data["characters"][0]


def active_name() -> str:
    name = str(active().get("name") or "").strip()
    return name or PERSONA_NAME


def state() -> Dict[str, Any]:
    data = _load()
    return {"active": active().get("id"), "characters": data["characters"]}


def clean_name(name: Any) -> str:
    name = re.sub(r"[\r\n\t'\"\\{}<>\[\]]", "", str(name or "")).strip()
    return name[:24]


def apply_name(text: str) -> str:
    """Persona / prompt texts say "Khin"; use the active character's name instead."""
    name = active_name()
    if not text or name == PERSONA_NAME:
        return text
    return re.sub(rf"\b{PERSONA_NAME}\b", name, text)


# ---------------------------------------------------------------- changes
def _set_conf(model: str, name: str) -> None:
    from .studio_settings import _set_block_value

    with open(CONF_FILE, encoding="utf-8") as f:
        text = f.read()
    text = _set_block_value(text, "character_config", "live2d_model_name", model)
    text = _set_block_value(text, "character_config", "character_name", name)
    with open(CONF_FILE, "w", encoding="utf-8") as f:
        f.write(text)


def update(body: Dict[str, Any], view_state: Dict[str, Any]) -> Dict[str, Any]:
    """Rename characters and/or switch the active one.

    body: {"names": {id: name}, "active": id}
    view_state: current /live zoom/x/y, stored on the character being left.
    Returns {"switched": bool, "renamed": bool, "view": {...} | None}.
    """
    data = _load()
    renamed = False
    for cid, name in (body.get("names") or {}).items():
        c = _find(data, str(cid))
        name = clean_name(name)
        if c is not None and name and c.get("name") != name:
            c["name"] = name
            renamed = True

    switched, new_view = False, None
    want = str(body.get("active") or "")
    old = _find(data, data.get("active", "")) or data["characters"][0]
    if want and want != old.get("id"):
        new = _find(data, want)
        if new is None:
            raise ValueError("Karakter tidak ditemukan")
        old["view"] = {k: view_state.get(k) for k in ("zoom", "x", "y")}
        data["active"] = want
        new_view = new.get("view") or {"zoom": 1.0, "x": 0.0, "y": 0.0}
        switched = True

    _save(data)
    cur = _find(data, data["active"]) or data["characters"][0]
    _set_conf(cur["model"], cur.get("name") or PERSONA_NAME)
    logger.info(f"Characters: active={cur['id']} name={cur.get('name')} (switched={switched}, renamed={renamed})")
    return {"switched": switched, "renamed": renamed, "view": new_view}


async def apply_to_running_server(model_changed: bool) -> Dict[str, Any]:
    """Live-apply: new avatar model on every connection, and the new name in the system prompt."""
    from ..websocket_handler import WebSocketHandler
    from . import persona_modes

    cur = active()
    handler = getattr(WebSocketHandler, "current", None)
    contexts = []
    if handler is not None:
        contexts = [handler.default_context_cache] + list(handler.client_contexts.values())
    for ctx in contexts:
        try:
            ctx.character_config.character_name = cur.get("name") or PERSONA_NAME
            if model_changed:
                ctx.init_live2d(cur["model"])
        except Exception as e:
            logger.error(f"Characters: could not switch a connection: {e}")
    # system prompt (name + the model's expression list)
    return await persona_modes.apply_to_running_server()


def model_entry(model: str) -> Optional[Dict[str, Any]]:
    try:
        with open("model_dict.json", encoding="utf-8") as f:
            for m in json.load(f):
                if m.get("name") == model:
                    return m
    except (OSError, ValueError):
        pass
    return None


def live_init() -> Dict[str, Any]:
    """What /live needs to know about the active character (3D model, name)."""
    cur = active()
    entry = model_entry(cur.get("model", "")) or {}
    return {"id": cur.get("id"), "name": cur.get("name"), "kind": cur.get("kind", "live2d"),
            "render2d": entry.get("render2d")}


def ensure_file() -> None:
    if not os.path.exists(CHAR_FILE):
        _save(json.loads(json.dumps(DEFAULT)))
