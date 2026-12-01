"""The game's skill trees that Path of Building does not have, fetched when needed into data/trees.

- passive skills: GGG's own export (github.com/grindinggear/poe2-skilltree-export). It connects PoB's numbers with
  the text ids that .build files use.
- atlas and Genesis trees: RePoE (repoe-fork.github.io/poe2), read from the game's files.

Neither states a licence for the data, so it is never committed: every copy of the toolkit fetches its own, asks
again after a week, and keeps the old copy when the site does not answer. SOE_TREES=offline never asks.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TTL = 7 * 86400
RETRY = 600  # after a failed request
UA = "SlopOfExileToolkit (local PoE2 build tool)"
_REPOE = "https://repoe-fork.github.io/poe2/passive_skill_trees/"
SOURCES = {
    "passives": "https://raw.githubusercontent.com/grindinggear/poe2-skilltree-export/main/data.json",
    "atlas": _REPOE + "Atlas.min.json",
    "genesis": _REPOE + "BrequelTree.min.json",
    "texts": "https://repoe-fork.github.io/poe2/stat_translations/stat_descriptions.min.json",
}
# start node of an atlas tree -> (id, English, Polish); one the list does not know gets its own id as the name
ATLAS_TREES = {
    "AtlasGenericStart": ("atlas", "Atlas", "Atlas"),
    "AtlasBreachStart": ("breach", "Breach", "Breach"),
    "AtlasDeliriumStart": ("delirium", "Delirium", "Delirium"),
    "AtlasRitualStart": ("ritual", "Ritual", "Ritual"),
    "AtlasExpeditionStart": ("expedition", "Expedition", "Expedition"),
    "AtlasAbyssStart": ("abyss", "Abyss", "Abyss"),
    "AtlasIncursionStart": ("temple", "Temple", "Świątynia"),
    "BrequelTreeCurrencyStartNode": ("g-currency", "Genesis: currency", "Genesis: waluta"),
    "BrequelTreeAmuletsStartNode": ("g-amulets", "Genesis: amulets", "Genesis: amulety"),
    "BrequelTreeBeltsStartNode": ("g-belts", "Genesis: belts", "Genesis: pasy"),
    "BrequelTreeRingsStartNode": ("g-rings", "Genesis: rings", "Genesis: pierścienie"),
    "BrequelTreeBreachstonesStartNode": ("g-breachstones", "Genesis: breachstones", "Genesis: breachstone'y"),
}
_lock = threading.Lock()
_mem: dict[str, tuple[float, object]] = {}
_failed: dict[str, float] = {}


class NoData(RuntimeError):
    pass


def folder() -> Path:
    return Path(os.environ.get("SOE_TREES_DIR") or ROOT / "data" / "trees")


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def raw(name: str, force: bool = False) -> dict:
    """The source's JSON: the saved copy, or a new one when that is a week old."""
    f = folder() / f"{name}.json"
    with _lock:
        have = f.exists()
        fresh = have and not force and time.time() - f.stat().st_mtime < TTL
        wait = not force and time.time() - _failed.get(name, 0) < RETRY
        if not fresh and not wait and os.environ.get("SOE_TREES", "").lower() != "offline":
            try:
                data = _get(SOURCES[name])
                parsed = json.loads(data)
                if not (parsed if isinstance(parsed, list) else parsed.get("nodes") or parsed.get("passives")):
                    raise ValueError("no nodes")
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_bytes(data)
                os.replace(tmp, f)
                _failed.pop(name, None)
                return parsed
            except (urllib.error.URLError, OSError, ValueError, AttributeError) as e:
                _failed[name] = time.time()
                print(f"tree data ({name}) not updated:", type(e).__name__)
        if not have:
            raise NoData(name)
        return json.loads(f.read_text(encoding="utf-8"))


def _cached(key: str, name: str, make):
    """What `make` works out from a source, until its file changes."""
    data = None
    f = folder() / f"{name}.json"
    if not f.exists() or time.time() - f.stat().st_mtime >= TTL:
        data = raw(name)
    stamp = f.stat().st_mtime
    hit = _mem.get(key)
    if hit and hit[0] == stamp and data is None:
        return hit[1]
    out = make(data if data is not None else raw(name))
    _mem[key] = (stamp, out)
    return out


def plain(text: str) -> str:
    """The game's text without its link marks: [Shown], [Key|Shown]."""
    return re.sub(r"\[(?:[^\]|]*\|)?([^\]]*)\]", r"\1", text or "")


# ---- passive skills
def passive_ids() -> dict[int, str]:
    """PoB's node number -> the game's text id ("strength89")."""
    return _cached("ids", "passives", lambda d: {int(k): n["id"] for k, n in d["nodes"].items()
                                                 if str(k).isdigit() and n.get("id")})


def ascendancies() -> dict[str, dict]:
    """{"Warrior1": {"name": "Titan", "class": "Warrior"}}, only the released ones (the others have no name)."""
    return _cached("asc", "passives", lambda d: {
        a["id"]: {"name": a["name"], "class": c["name"]}
        for c in d["classes"] for a in c.get("ascendancies") or [] if a.get("name")})


# ---- stat texts (the Genesis trees come without them)
_HANDLERS = {"negate": lambda v: -v, "divide_by_one_hundred": lambda v: v / 100,
             "divide_by_one_hundred_1dp": lambda v: round(v / 100, 1), "divide_by_ten_1dp": lambda v: v / 10,
             "per_minute_to_per_second": lambda v: v / 60}


def _line(entry: dict, stats: dict) -> str | None:
    """One translation filled in with the stats' values; None when it needs a step we do not know."""
    vals = [stats.get(i, 0) for i in entry["ids"]]
    for v in entry.get("English") or []:
        fits = True
        for c, x in zip(v.get("condition") or [], vals):
            inside = (c.get("min") is None or x >= c["min"]) and (c.get("max") is None or x <= c["max"])
            fits &= inside != bool(c.get("negated"))
        if not fits:
            continue
        shown = []
        for x, how, steps in zip(vals, v.get("format") or [], v.get("index_handlers") or [[]] * len(vals)):
            if how == "ignore":
                shown.append("")
                continue
            if how not in ("#", "+#") or any(s not in _HANDLERS for s in steps):
                return None
            for s in steps:
                x = _HANDLERS[s](x)
            shown.append(("+" if how == "+#" and x > 0 else "") + f"{round(x, 2):g}")
        try:
            return plain(v["string"].format(*shown))
        except (IndexError, KeyError, ValueError):
            return None
    return None


def stat_lines(stats: dict, entries: dict[str, dict]) -> tuple[list[str], int]:
    """(texts, how many stats have none). `entries`: stat id -> its translation."""
    lines, missing, done = [], 0, set()
    for sid in stats:
        e = entries.get(sid)
        if e is None:
            missing += 1
        elif id(e) not in done:  # one translation can speak for several stats
            done.add(id(e))
            text = _line(e, stats)
            if text is None:
                missing += 1
            else:
                lines += [x for x in text.split("\n") if x.strip()]
    return lines, missing


def _texts(need: set[str]) -> dict[str, dict]:
    try:
        data = raw("texts")
    except NoData:
        return {}
    return {i: e for e in data if isinstance(e, dict) for i in e.get("ids") or [] if i in need}


# ---- atlas trees
def _trees(data: dict) -> list[dict]:
    from soe.i18n import t

    passives = {int(k): v for k, v in data["passives"].items()}
    radii, per_orbit = data["orbit_radii"], data["skills_per_orbit"]
    untold = {s for p in passives.values() if not p.get("stat_text") for s in p.get("stats") or {}}
    entries = _texts(untold) if untold else {}
    nodes, near, edges = {}, defaultdict(set), []
    for gi, g in enumerate(data["groups"]):
        for p in g["passives"]:
            info, orbit = passives.get(p["hash"]), p["radius"]
            if not info or orbit >= len(radii) or orbit >= len(per_orbit):
                continue
            a = 2 * math.pi * p["position_clockwise"] / per_orbit[orbit]
            kind = "keystone" if info.get("is_keystone") else "notable" if info.get("is_notable") else "small"
            lines, missing = [plain(x) for s in info.get("stat_text") or [] for x in s.split("\n") if x.strip()], 0
            if not lines:
                lines, missing = stat_lines(info.get("stats") or {}, entries)
            nodes[p["hash"]] = {
                "h": p["hash"], "id": info["id"], "name": plain(info.get("name")), "kind": kind,
                "stats": lines, "unknown": missing,
                "x": round(g["x"] + radii[orbit] * math.sin(a), 1), "y": round(g["y"] - radii[orbit] * math.cos(a), 1),
                "gx": round(g["x"], 1), "gy": round(g["y"], 1), "ring": (gi, orbit) if orbit else None}
    for g in data["groups"]:
        for p in g["passives"]:
            for c in p.get("connections") or []:
                a, b = p["hash"], c
                if a in nodes and b in nodes and a != b and b not in near[a]:
                    near[a].add(b)
                    near[b].add(a)
                    edges.append((a, b))
    out = []
    for root in data["roots"]:
        if root not in nodes:
            continue
        seen, todo = set(), [root]
        while todo:
            h = todo.pop()
            if h not in seen:
                seen.add(h)
                todo += near[h]
        key = nodes[root]["id"].rstrip("_")
        tid, en, pl = ATLAS_TREES.get(key, (key.lower(), key, key))
        # arc: the two nodes sit on one circle, so the line between them follows it
        out.append({"id": tid, "name": t(en, pl), "root": root,
                    "nodes": [{k: v for k, v in nodes[h].items() if k not in ("ring", "gx", "gy", "id")} for h in sorted(seen)],
                    "edges": [[a, b] + ([nodes[a]["gx"], nodes[a]["gy"]]
                                        if nodes[a]["ring"] and nodes[a]["ring"] == nodes[b]["ring"] else [])
                              for a, b in edges if a in seen]})
    return out


def atlas_trees() -> list[dict]:
    """The atlas tree, the trees of its mechanics and the Genesis trees. A source without data is left out; with
    none of them, NoData."""
    from soe.i18n import lang

    out, missing = [], 0
    for name in ("atlas", "genesis"):
        try:
            out += _cached(f"{name}-{lang()}", name, _trees)
        except (NoData, KeyError, TypeError, IndexError) as e:
            print(f"tree data ({name}) not usable:", type(e).__name__, e)
            missing += 1
    if missing == 2:
        raise NoData("atlas")
    return out
