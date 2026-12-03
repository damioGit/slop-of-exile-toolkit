"""One file with the player's settings: hotkeys, the wheel, patterns, notes, links, price rules, filter settings and
speedruns. To move to another computer or to go back.

Left out: paths that only fit this computer (the game log, the filter folder), the loaded build and downloaded data.
Restoring first writes the current settings to data/user/backups, so a restore can be undone.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from soe.i18n import t

ROOT = Path(__file__).resolve().parents[1]
KIND = "slop-of-exile-toolkit-settings"
VERSION = 1
KEEP = 10
LOCAL = {"campaign": ("client_log",), "lootfilter": ("folder",)}  # keys that stay on this computer


def files() -> dict[str, Path]:
    from soe import atlasplan, links, notes, stash
    from soe.desktop import config
    from soe.game import service
    from soe.kb import sheets
    from soe.lootfilter import service as lootfilter
    from soe.prices import ninja, rules
    from soe.regex import slots

    return {"desktop": config.SETTINGS, "regex": slots.FILE, "notes": notes.FILE, "links": links.file(), "stash": stash.file(), "atlas": atlasplan.file(), "marks": sheets.marks_file(),
            "price_rules": rules._file(), "prices": ninja._settings_file(),
            "price_overrides": ninja.Prices._overrides_file(None), "lootfilter": lootfilter.SETTINGS, "campaign": service.tracker().file}


def _read(p: Path) -> dict | None:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def export() -> dict:
    parts = {}
    for name, p in files().items():
        d = _read(p)
        if d is not None:
            parts[name] = {k: v for k, v in d.items() if k not in LOCAL.get(name, ())}
    return {"kind": KIND, "version": VERSION, "made": time.strftime("%Y-%m-%d %H:%M"), "parts": parts}


def _write(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def restore(data: dict, folder: Path | None = None) -> dict:
    """Replace the settings found in the file; parts it does not have stay as they are."""
    from soe.game import service

    parts = data.get("parts") if isinstance(data, dict) and data.get("kind") == KIND else None
    if not isinstance(parts, dict) or data.get("version") != VERSION:
        raise ValueError(t("This is not a settings file of this toolkit.", "To nie jest plik ustawień tego toolkitu."))
    known = files()
    parts = {k: v for k, v in parts.items() if k in known}
    if not parts or not all(isinstance(v, dict) for v in parts.values()):
        raise ValueError(t("The settings file is empty or damaged.", "Plik ustawień jest pusty albo uszkodzony."))
    folder = folder or known["desktop"].parent / "backups"
    safety = folder / f"before-restore-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1000:03d}.json"
    _write(safety, export())
    for old in sorted(folder.glob("before-restore-*.json"))[:-KEEP]:
        old.unlink(missing_ok=True)
    tracker = service.tracker()
    for name, d in parts.items():
        local = {k: v for k, v in (_read(known[name]) or {}).items() if k in LOCAL.get(name, ())}
        new = {**{k: v for k, v in d.items() if k not in LOCAL.get(name, ())}, **local}
        if name == "campaign":  # the tracker holds it in memory and would write the old one back
            tracker.replace(new)
        else:
            _write(known[name], new)
    return {"restored": sorted(parts), "safety": str(safety)}
