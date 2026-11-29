"""Notes and whiteboards the player keeps next to the game (data/user/notes.json).

A list of pages; each page is text or a drawing (a PNG as a data URL, drawn in the page). Saved on every change.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from soe.i18n import t

ROOT = Path(__file__).resolve().parents[1]
FILE = Path(os.environ.get("SOE_NOTES_FILE") or ROOT / "data" / "user" / "notes.json")
MAX_TEXT = 200_000
MAX_DRAWING = 3_000_000  # a data URL of a PNG
_lock = threading.RLock()  # save() reads the pages under the same lock


def _read() -> list[dict]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8")).get("pages", [])
    except (OSError, ValueError):
        return []


def _write(pages: list[dict]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"pages": pages}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, FILE)


def pages(full: bool = False) -> list[dict]:
    with _lock:
        ps = _read()
    if not ps:
        ps = [{"id": "start", "kind": "text", "title": t("Notes", "Notatki"), "text": "", "updated": time.time()}]
    return ps if full else [{k: v for k, v in p.items() if k not in ("text", "drawing")} for p in ps]


def get(pid: str) -> dict | None:
    return next((p for p in pages(full=True) if p["id"] == pid), None)


def save(page: dict) -> dict:
    """Create or update a page: {"id"?, "kind": "text"|"board", "title", "text"? , "drawing"?}."""
    kind = page.get("kind") if page.get("kind") in ("text", "board") else "text"
    title = re.sub(r"\s+", " ", str(page.get("title") or "")).strip()[:60] or (t("Board", "Tablica") if kind == "board" else t("Notes", "Notatki"))
    rec = {"id": page.get("id") or uuid.uuid4().hex[:8], "kind": kind, "title": title, "updated": time.time()}
    if kind == "text":
        rec["text"] = str(page.get("text") or "")[:MAX_TEXT]
    else:
        d = str(page.get("drawing") or "")
        if d and (not d.startswith("data:image/png;base64,") or len(d) > MAX_DRAWING):
            raise ValueError("a drawing must be a PNG data URL under 3 MB")
        rec["drawing"] = d
    with _lock:
        ps = _read()  # the empty "start" page exists only until something is saved
        for i, p in enumerate(ps):
            if p["id"] == rec["id"]:
                ps[i] = rec
                break
        else:
            ps.append(rec)
        _write(ps)
    return rec


def delete(pid: str) -> None:
    with _lock:
        _write([p for p in _read() if p["id"] != pid])
