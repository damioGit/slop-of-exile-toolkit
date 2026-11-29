"""Filter files on disk: the game's filter folder, the toolkit's copy of a filter, settings, refresh.

The player's own filter is never written. Picking a filter makes "<name> (SoE).filter" next to it: a copy with the
price tiers at the top and the player's edits. That copy is what the player selects in the game's options, and
what the hourly refresh rewrites (tiers only; edits stay).
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from soe.lootfilter import tiers as T
from soe.lootfilter.filterfile import FilterFile, _q, style_of

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = Path(os.environ.get("SOE_FILTER_SETTINGS") or ROOT / "data" / "user" / "lootfilter.json")
SUFFIX = " (SoE)"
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


def files() -> list[dict]:
    d = folder()
    out = []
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
        src = folder() / f"{source}.filter"
        if source.endswith(SUFFIX) or not src.exists():
            raise ValueError(f"no filter named {source}")
        dst = copy_path(source)
        base = _read(dst) if dst.exists() else _read(src)
        sec, info = T.section(prices, cfg["tiers"])
        _write(dst, T.apply(base, sec))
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
    p = folder() / f"{name}.filter"
    if not p.exists():
        raise ValueError(f"no filter named {name}")
    return FilterFile(_read(p), name)


def summary(name: str) -> dict:
    ff = load(name)
    blocks = []
    for i, b in enumerate(ff.blocks):
        conds = [" ".join([k] + ([op] if op else []) + [_q(v) for v in vals]) for k, op, vals in b.conditions]
        blocks.append({"i": i, "kind": b.kind, "line": b.line, "section": b.section, "comment": b.comment,
                       "conditions": [c if len(c) < 160 else c[:157] + "..." for c in conds],
                       "style": style_of(b.actions), "continue": b.cont, "soe": "SoE tier" in b.comment})
    return {"name": name, "copy": name.endswith(SUFFIX), "blocks": blocks}


def edit(name: str, i: int, change: dict) -> dict:
    """Change one block of the toolkit's copy: Show/Hide, font size, colours, sound, effect, minimap icon."""
    if not name.endswith(SUFFIX):
        raise ValueError("edits go to the toolkit's copy of a filter; make the copy first")
    with _lock:
        ff = load(name)
        if not 0 <= i < len(ff.blocks):
            raise ValueError("no such block")
        b = ff.blocks[i]
        if change.get("kind") in ("Show", "Hide", "Minimal"):
            b.kind = change["kind"]
            b.dirty = True
        for key in ("SetFontSize", "SetTextColor", "SetBorderColor", "SetBackgroundColor", "PlayAlertSound",
                    "PlayEffect", "MinimapIcon"):
            if key in change:
                v = change[key]
                b.set_action(key, None if v in (None, "", []) else (v if isinstance(v, list) else [v]))
        _write(folder() / f"{name}.filter", ff.text())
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
