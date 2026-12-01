"""The player's own links: saved trade searches, builds, anything (data/user/links.json).

A link is {"id", "title", "url", "group"}. Only https links are kept, because they open in the player's browser.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from pathlib import Path
from urllib.parse import quote, urlsplit

from soe.i18n import t

ROOT = Path(__file__).resolve().parents[1]
MAX = 500
_lock = threading.Lock()


def file() -> Path:
    return Path(os.environ.get("SOE_LINKS_FILE") or ROOT / "data" / "user" / "links.json")


def load() -> list[dict]:
    try:
        d = json.loads(file().read_text(encoding="utf-8")).get("links", [])
        return d if isinstance(d, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def _write(links: list[dict]) -> None:
    f = file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"links": links}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def _line(s, n: int) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def save(link: dict) -> dict:
    """Add a link, or change the one with the same id. The same address is kept once."""
    url = str(link.get("url") or "").strip()
    try:
        parts = urlsplit(url)
        ok = parts.scheme == "https" and bool(parts.hostname) and not re.search(r"\s", url) and len(url) <= 2000
    except ValueError:
        ok = False
    if not ok:
        raise ValueError(t("The address must start with https://", "Adres musi zaczynać się od https://"))
    rec = {"id": str(link.get("id") or uuid.uuid4().hex[:8]), "title": _line(link.get("title"), 80) or parts.hostname,
           "url": url, "group": _line(link.get("group"), 40)}
    with _lock:
        links = load()
        at = next((i for i, x in enumerate(links) if x.get("id") == rec["id"]), None)
        if at is None:
            at = next((i for i, x in enumerate(links) if x.get("url") == url), None)
            if at is not None:
                rec["id"] = links[at]["id"]
        if at is not None:
            links[at] = rec
        elif len(links) >= MAX:
            raise ValueError(t("Too many links: remove some first.", "Za dużo linków: najpierw jakieś usuń."))
        else:
            links.append(rec)
        _write(links)
    return rec


def delete(link_id: str) -> None:
    with _lock:
        _write([x for x in load() if x.get("id") != link_id])


def defaults(league: str) -> list[dict]:
    lg = quote(league)
    return [
        {"title": t("Official trade", "Oficjalny trade"), "url": f"https://www.pathofexile.com/trade2/search/poe2/{lg}"},
        {"title": t("Bulk exchange", "Wymiana hurtowa"), "url": f"https://www.pathofexile.com/trade2/exchange/poe2/{lg}"},
        {"title": t("GGG build planner", "Planer buildów GGG"), "url": "https://pathofexile2.com/my-account/builds"},
        {"title": "poe2db", "url": "https://poe2db.tw/us/"},
        {"title": "PoE2 Wiki", "url": "https://www.poe2wiki.net/"},
        {"title": "poe.ninja", "url": "https://poe.ninja/poe2/economy"},
        {"title": t("Patch notes", "Lista zmian w patchach"), "url": "https://www.pathofexile.com/forum/view-forum/2212"},
    ]
