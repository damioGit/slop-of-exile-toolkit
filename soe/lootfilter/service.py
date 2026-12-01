"""Filter files on disk: the game's filter folder, the toolkit's copy of a filter, settings, refresh.

The player's own filter is never written. Picking a filter makes "<name> (SoE).filter" next to it: a copy with the
price tiers at the top and the player's edits. That copy is what the player selects in the game's options, and
what the hourly refresh rewrites (tiers only; edits stay).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from soe.i18n import t
from soe.lootfilter import tiers as T
from soe.lootfilter.filterfile import FilterFile, _q, style_of

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = Path(os.environ.get("SOE_FILTER_SETTINGS") or ROOT / "data" / "user" / "lootfilter.json")
SUFFIX = " (SoE)"
ONLINE = " (online)"   # filters followed on pathofexile.com, which the game saves in OnlineFilters
UNDO_MAX = 50
_undo: dict[str, dict] = {}  # filter -> {"undo": [texts], "redo": [texts], "now": the text we wrote last}
_lock = threading.Lock()


def _documents() -> Path:
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:  # CSIDL_PERSONAL
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def settings() -> dict:
    try:
        d = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("folder", None)
    d.setdefault("source", None)        # the player's filter the copy is made from
    d.setdefault("tiers", T.DEFAULT_TIERS)
    d.setdefault("auto_refresh", True)
    d.setdefault("exceptional", False)  # a block for bases with extra sockets
    d.setdefault("refreshed", None)
    return d


def save_settings(d: dict) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(d, indent=1), encoding="utf-8")


def folder() -> Path:
    f = settings().get("folder")
    return Path(f) if f else _documents() / "My Games" / "Path of Exile 2"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig", errors="replace")


def _write(p: Path, text: str) -> None:
    tmp = p.with_suffix(".filter.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


def _online() -> dict[str, Path]:
    """Followed filters: {name: file}. The game keeps them under a code, with the name in a "#name:" line."""
    d, out = folder() / "OnlineFilters", {}
    for p in sorted(d.iterdir()) if d.is_dir() else []:
        try:
            with open(p, encoding="utf-8-sig", errors="replace") as fh:
                head = [fh.readline().strip() for _ in range(12)]
        except OSError:
            continue
        if head[0] != "#Online Item Filter":
            continue
        name = next((h[6:] for h in head if h.startswith("#name:")), "")
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip() or p.stem
        if name + ONLINE in out:
            name = f"{name} {p.stem}"
        out[name + ONLINE] = p
    return out


def _path(name: str) -> Path:
    p = folder() / f"{name}.filter"
    if not p.exists() and name.endswith(ONLINE):
        p = _online().get(name, p)
    if p.parent not in (folder(), folder() / "OnlineFilters") or not p.exists():
        raise ValueError(f"no filter named {name}")
    return p


def _without_header(text: str) -> str:
    """A followed filter as a local one: the game's own lines about the download (name, version, hash) go."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "#Online Item Filter":
        return text
    i = 1
    while i < len(lines) and re.match(r"#\w+:", lines[i]):
        i += 1
    return "".join(lines[i:])


def files() -> list[dict]:
    d = folder()
    out = [{"name": n, "file": n, "size": p.stat().st_size, "modified": p.stat().st_mtime, "copy": False, "online": True}
           for n, p in _online().items()]
    for p in sorted(d.glob("*.filter")) if d.is_dir() else []:
        st = p.stat()
        out.append({"name": p.stem, "file": p.name, "size": st.st_size, "modified": st.st_mtime,
                    "copy": p.stem.endswith(SUFFIX)})
    return out


def copy_path(source: str) -> Path:
    stem = source[:-len(SUFFIX)] if source.endswith(SUFFIX) else source
    return folder() / f"{stem}{SUFFIX}.filter"


def make_copy(source: str, prices) -> dict:
    """Create (or refresh) the copy of `source` with price tiers. An existing copy keeps the player's edits."""
    with _lock:
        cfg = settings()
        if source.endswith(SUFFIX):
            raise ValueError(f"no filter named {source}")
        src = _path(source)
        dst = copy_path(source)
        base = _read(dst) if dst.exists() else _without_header(_read(src))
        sec, info = T.section(prices, cfg["tiers"], cfg["exceptional"])
        text = T.apply(base, sec)
        h = _history(dst.stem, base)
        _write(dst, text)
        # undo and redo go back to the player's edits, never to old prices
        h.update(undo=[T.apply(x, sec) for x in h["undo"]], redo=[T.apply(x, sec) for x in h["redo"]], now=text)
        cfg.update(source=source, refreshed=time.time())
        save_settings(cfg)
        return {"file": dst.name, **info}


def refresh(prices) -> dict | None:
    """Rewrite the tiers of the current copy (hourly from the desktop app). None when there is nothing to do."""
    cfg = settings()
    if not cfg.get("auto_refresh") or not cfg.get("source") or not copy_path(cfg["source"]).exists():
        return None
    return make_copy(cfg["source"], prices)


def load(name: str) -> FilterFile:
    return FilterFile(_read(_path(name)), name)


def _history(name: str, text: str) -> dict:
    """Undo and redo of one copy. A file changed outside the toolkit starts a new history: going back would lose
    that change."""
    h = _undo.get(name)
    if h is None or h["now"] != text:
        h = _undo[name] = {"undo": [], "redo": [], "now": text}
    return h


def summary(name: str) -> dict:
    ff = load(name)
    blocks = []
    for i, b in enumerate(ff.blocks):
        conds = [" ".join([k] + ([op] if op else []) + [_q(v) for v in vals]) for k, op, vals in b.conditions]
        blocks.append({"i": i, "kind": b.kind, "line": b.line, "section": b.section, "comment": b.comment,
                       "conditions": [c if len(c) < 160 else c[:157] + "..." for c in conds],
                       "style": style_of(b.actions), "continue": b.cont, "soe": b.comment.startswith("SoE ")})
    h = _undo.get(name)
    if h and h["now"] != ff.source:
        h = None
    return {"name": name, "copy": name.endswith(SUFFIX), "blocks": blocks,
            "undo": len(h["undo"]) if h else 0, "redo": len(h["redo"]) if h else 0}


def go_back(name: str, redo: bool = False) -> dict:
    """Undo (or redo) the last change of the toolkit's copy."""
    if not name.endswith(SUFFIX):
        raise ValueError("only the toolkit's copy of a filter is edited here")
    with _lock:
        text = _read(_path(name))
        h = _history(name, text)
        take, put = ("redo", "undo") if redo else ("undo", "redo")
        if not h[take]:
            raise ValueError(t("Nothing to take back.", "Nie ma czego cofnąć.") if not redo else
                             t("Nothing to bring back.", "Nie ma czego przywrócić."))
        new = h[take][-1]
        _write(folder() / f"{name}.filter", new)
        h[take].pop()
        h[put].append(text)
        h["now"] = new
    return summary(name)


def edit(name: str, i: int, change: dict, whole_section: bool = False) -> dict:
    """Change one block of the toolkit's copy: Show/Hide, font size, colours, sound, effect, minimap icon.
    whole_section: the same change for every block under the same heading (never the price tiers above it)."""
    if not name.endswith(SUFFIX):
        raise ValueError("edits go to the toolkit's copy of a filter; make the copy first")
    with _lock:
        ff = load(name)
        if not 0 <= i < len(ff.blocks):
            raise ValueError("no such block")
        b = ff.blocks[i]
        blocks = [x for x in ff.blocks if x.section == b.section and x.comment[:4] != "SoE "] if whole_section and \
            b.section and b.comment[:4] != "SoE " else [b]
        for b in blocks:
            if change.get("kind") in ("Show", "Hide", "Minimal"):
                b.kind = change["kind"]
                b.dirty = True
            for key in ("SetFontSize", "SetTextColor", "SetBorderColor", "SetBackgroundColor", "PlayAlertSound",
                        "PlayEffect", "MinimapIcon"):
                if key in change:
                    v = change[key]
                    b.set_action(key, None if v in (None, "", []) else (v if isinstance(v, list) else [v]))
        old, new = ff.source, ff.text()
        if new != old:
            h = _history(name, old)
            _write(folder() / f"{name}.filter", new)
            h["undo"] = (h["undo"] + [old])[-UNDO_MAX:]
            h["redo"], h["now"] = [], new
    return summary(name)


def test_item(name: str, item_text: str, area_level: int | None = None, kb=None) -> dict:
    from soe.items.parse import base_type, parse

    item = parse(item_text)
    item["base_type"] = base_type(item, kb)
    ff = load(name)
    m = ff.match(item, area_level)
    m["style_view"] = style_of(m["style"])
    m["item"] = {"name": item["name"], "base": item["base_type"], "rarity": item["rarity"], "class": item["class"]}
    return m
