"""What the player's stash is worth, from items they copy themselves (data/user/stash.json).

No screen reading and no account: while the stash overlay is open, every Ctrl+C the player presses on an item adds
it here (soe/desktop/app.py). Only items with a market price: currency, fragments, runes, gems, uniques... A rare's
price needs a trade search, which this list never makes.

Each league has its own list: {"items": {key: {"name", "qty", "at"}}, "saved": [{"at", "divine"}]}. Prices are
looked up when the list is shown, so it follows the market.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from soe.i18n import t
from soe.items.parse import parse

ROOT = Path(__file__).resolve().parents[1]
MAX_QTY = 1_000_000
MAX_ITEMS = 1000
MAX_SAVED = 200
_lock = threading.RLock()
_undo: list[tuple[str, dict]] = []  # (league, its items before the change)


def file() -> Path:
    return Path(os.environ.get("SOE_STASH_FILE") or ROOT / "data" / "user" / "stash.json")


def _read() -> dict:
    try:
        d = json.loads(file().read_text(encoding="utf-8"))
        return d if isinstance(d.get("leagues"), dict) else {"leagues": {}}
    except (OSError, ValueError, AttributeError):
        return {"leagues": {}}


def _league(d: dict, league: str) -> dict:
    lg = d["leagues"].setdefault(league, {})
    lg.setdefault("items", {})
    lg.setdefault("saved", [])
    return lg


def _write(d: dict) -> None:
    f = file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def _change(prices, fn) -> None:
    """Change the items of the league in use; the change can be undone."""
    with _lock:
        d = _read()
        items = _league(d, prices.league)["items"]
        before = json.loads(json.dumps(items))
        fn(items)
        if items != before:
            _write(d)
            _undo.append((prices.league, before))
            del _undo[:-50]


def add(text: str, prices, add_up: bool = False) -> dict:
    """One copied item. The same item again replaces its number (a stack that grew), or adds to it (`add_up`: more
    stacks of it)."""
    from soe.prices.pricecheck import _ninja

    item = parse(text)
    price = None if item.get("unidentified") else _ninja(item, prices)
    if not price:
        raise ValueError(t(f"{item['name'] or item['base']}: no market price, so it is not counted.",
                           f"{item['name'] or item['base']}: brak ceny rynkowej, więc nie jest liczony."))
    name, qty = price["name"], int(item.get("stack") or 1)

    def put(items):
        if name not in items and len(items) >= MAX_ITEMS:
            raise ValueError(t("The list is full.", "Lista jest pełna."))
        old = items.get(name, {}).get("qty", 0) if add_up else 0
        items[name] = {"name": name, "qty": min(MAX_QTY, old + qty), "at": time.time()}

    _change(prices, put)
    return view(prices, last=name)


def set_qty(name: str, qty: int, prices) -> dict:
    """Change an item's number; 0 takes it off the list."""
    def put(items):
        if name in items:
            if qty <= 0:
                del items[name]
            else:
                items[name]["qty"] = min(MAX_QTY, int(qty))

    _change(prices, put)
    return view(prices)


def clear(prices) -> dict:
    _change(prices, lambda items: items.clear())
    return view(prices)


def undo(prices) -> dict:
    with _lock:
        at = next((i for i in range(len(_undo) - 1, -1, -1) if _undo[i][0] == prices.league), None)
        if at is None:
            raise ValueError(t("Nothing to take back.", "Nie ma czego cofnąć."))
        d = _read()
        _league(d, prices.league)["items"] = _undo.pop(at)[1]
        _write(d)
    return view(prices)


def save_total(prices) -> dict:
    """Remember today's total, to compare with later."""
    v = view(prices)
    with _lock:
        d = _read()
        saved = _league(d, prices.league)["saved"]
        saved.append({"at": time.time(), "divine": v["total"]})
        del saved[:-MAX_SAVED]
        _write(d)
    return view(prices)


def view(prices, last: str | None = None) -> dict:
    from soe.prices.pricecheck import _fmt

    with _lock:
        lg = _league(_read(), prices.league)
    rows, total = [], 0.0
    for it in lg["items"].values():
        p = prices.price(it["name"])
        worth = p["divine"] * it["qty"] if p else None
        total += worth or 0
        rows.append({**it, "each": _fmt(prices, p["divine"]) if p else None, "divine": worth,
                     "text": _fmt(prices, worth) if p else None, "last": it["name"] == last})
    rows.sort(key=lambda r: -(r["divine"] or 0))
    saved = lg["saved"][-1] if lg["saved"] else None
    return {"league": prices.league, "items": rows, "total": round(total, 4), "text": _fmt(prices, total),
            "unpriced": sum(r["divine"] is None for r in rows), "undo": any(lg_ == prices.league for lg_, _ in _undo),
            "saved": {**saved, "text": _fmt(prices, saved["divine"])} if saved else None}
