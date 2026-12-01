"""Reference sheets for Expedition and the Trial of the Sekhemas, parsed from poe2db.tw.

Only facts from the game's files: what an effect does, where a room is, which runes give which reward. No tier list:
the player marks what they like (data/user/marks.json), and rewards are sorted by their market price.
Pages are fetched when a sheet is first opened and kept for a week (data/poe2db/_sheet_*.json), like the other
poe2db data; SOE_POE2DB=offline never asks. A part that cannot be read is left out, never guessed.
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import urllib.error
from pathlib import Path

from soe.kb import poe2db

FORMAT = 1
RETRY = 600
ROOT = Path(__file__).resolve().parents[2]
_lock = threading.Lock()  # one fetch at a time
_marks_lock = threading.RLock()
_failed: dict[str, float] = {}
NAMES = ("sekhemas", "expedition")


# ---- parsing
def text(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", s or "")
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return "\n".join(x for x in (re.sub(r"[ \t\r\xa0]+", " ", ln).strip() for ln in s.split("\n")) if x)


def tab(page: str, name: str) -> str:
    """The inside of one tab of a poe2db page."""
    m = re.search(rf'id="{re.escape(name)}" class="tab-pane[^>]*>', page)
    if not m:
        return ""
    end = re.search(r'<div id="[A-Za-z]\w*" class="tab-pane', page[m.end():])
    return page[m.end(): m.end() + end.start()] if end else page[m.end():]


def _cells(page: str, name: str) -> list[str]:
    parts = tab(page, name).split('<div class="flex-grow-1 ms-2">')[1:]
    return [p.split('<div class="col">')[0] for p in parts]


def _effects(page: str, name: str) -> list[dict]:
    """Boons and afflictions: a name, its kind ("Minor Boons") and what it does."""
    out = []
    for c in _cells(page, name):
        m = re.match(r"([^<]+)<div>([^<]*)</div>", c)
        effect = re.search(r'<div class="explicitMod">(.*)', c, re.S)
        if m and effect and "UNUSED" not in m[1]:  # left over in the game's files
            out.append({"name": text(m[1]), "kind": text(m[2]), "text": text(effect[1])})
    return out


def parse_sekhemas(page: str) -> dict:
    pledges = []
    for c in _cells(page, "Pledges"):
        m = re.match(r"([^<]+)<div", c)
        good = re.search(r'<div class="text-lightning">(.*?)</div>', c, re.S)
        bad = re.search(r'<div class="item_prophecy">(.*?)</div>', c, re.S)
        if m and good:
            # poe2db leaves some numbers as {0}
            pledges.append({"name": text(m[1]), "text": re.sub(r"\{\d+\}", "?", text(good[1])),
                            "price": re.sub(r"\{\d+\}", "?", text(bad[1])) if bad else ""})
    rooms: dict[tuple, list] = {}
    for c in _cells(page, "Rooms"):
        lines = text(c).split("\n")
        floor = next((x[7:] for x in lines if x.startswith("Floor: ")), None)
        if floor and not lines[0].startswith("Floor: "):
            what = "\n".join(x for x in lines[1:] if not x.startswith("Floor: "))
            rooms.setdefault((lines[0], what), []).append(floor)
    floors = []
    for c in _cells(page, "Floors"):
        lines = text(c).split("\n")
        if len(lines) > 1:
            floors.append({"name": lines[0], "text": "\n".join(lines[1:])})
    slots = [{"x": int(a), "y": int(b), "unlock": text(c)} for a, b, c in
             re.findall(r"<tr><td>(\d+)</td><td>(\d+)</td><td>(.*?)</td></tr>", tab(page, "RelicInventory"))]
    return {"boons": _effects(page, "Boon"), "afflictions": _effects(page, "Affliction"), "pledges": pledges,
            "rooms": [{"name": n, "text": w, "floors": list(dict.fromkeys(f))} for (n, w), f in rooms.items()],
            "floors": floors, "relic_slots": slots}


def _rows(page: str, name: str) -> list[list[str]]:
    return [re.findall(r"<td[^>]*>(.*?)</td>", r, re.S) for r in
            re.findall(r"<tr>(.*?)</tr>", tab(page, name).partition("<tbody")[2], re.S)]


def parse_expedition(page: str, logbook: str) -> dict:
    remnants, seen = [], set()
    for r in _rows(page, "RemnantMod"):
        if len(r) == 3 and text(r[2]) and (text(r[1]), text(r[2])) not in seen:
            seen.add((text(r[1]), text(r[2])))
            remnants.append({"level": int(text(r[0]) or 0), "kind": text(r[1]), "text": text(r[2])})
    mods = {}
    for r in _rows(logbook, "ExpeditionLogbookMod"):
        if len(r) >= 2 and text(r[1]):
            mods.setdefault(text(r[1]), int(text(r[0]) or 0))
    sites = [{"name": text(r[0]), "areas": text(r[1]).split("\n") if text(r[1]) else [], "text": text(r[2])}
             for r in _rows(logbook, "Areas") if len(r) == 3 and text(r[0])]
    return {"remnants": remnants, "logbook": [{"text": k, "level": v} for k, v in mods.items()], "sites": sites}


def parse_recipes(page: str) -> list[dict]:
    """[{"name", "level", "runes": [names in order]}] from Runeshape Combinations."""
    out, seen = [], set()
    for c in re.split(r'<div class="flex-grow-1 ms-2">', page)[1:]:
        head, sep, rest = c.partition('<span class="default small">Lv')
        runes = re.findall(r'<a href="([A-Za-z_]+_Rune)"><img', rest.split('<div class="flex-shrink-0">')[0])
        level = re.match(r"(\d+)", rest)
        names = text(head).split("\n")
        if sep and level and runes and names:
            rec = {"name": names[0], "level": int(level[1]), "runes": [r[:-5].replace("_", " ") for r in runes]}
            key = (rec["name"], rec["level"], *rec["runes"])
            if key not in seen:  # every recipe is also in its category's tab
                seen.add(key)
                out.append(rec)
    return out


def parse_rune(page: str) -> dict | None:
    """What a rune does, from its tooltip: {"who" ("Monsters gain"), "text"}."""
    for m in re.finditer(r'<div class="ItemRareSeparator"></div>(.*?)</div>', page, re.S):
        parts = re.findall(r"<rgb\([\d, ]+\)>\s*\{([^{}]+)\}", m[1])
        if len(parts) >= 3:
            return {"who": text(parts[1]).rstrip(":"), "text": text("\n".join(parts[2:]))}
    return None


# ---- fetching
def _page(name: str) -> str:
    return poe2db._get(f"https://poe2db.tw/us/{name}").decode("utf-8", "replace")


def _fetch(name: str) -> dict:
    if name == "sekhemas":
        d = parse_sekhemas(_page("Trial_of_the_Sekhemas"))
        if not d["boons"] or not d["afflictions"]:
            raise ValueError("no boons on the page")
        return d
    d = parse_expedition(_page("Expedition"), _page("Expedition_Logbook"))
    d["recipes"] = parse_recipes(_page("Runeshape_Combinations"))
    if not d["remnants"] and not d["recipes"]:
        raise ValueError("nothing on the pages")
    d["runes"] = []
    for r in sorted({r for x in d["recipes"] for r in x["runes"]}):
        rune = None
        try:  # one page each, half a second apart
            rune = parse_rune(_page(r.replace(" ", "_") + "_Rune"))
        except urllib.error.HTTPError as e:
            if e.code != 404:  # refused: stop asking
                raise
        d["runes"].append({"name": r, **(rune or {"who": "", "text": ""})})
    return d


def load(name: str) -> dict | None:
    """A sheet: the saved copy, or a new one when that is a week old. None when there is neither."""
    if name not in NAMES:
        raise ValueError(f"unknown sheet {name}")
    f = poe2db.DIR / f"_sheet_{name}.json"
    with _lock:
        try:
            have = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            have = None
        if have and (have.get("format") != FORMAT):
            have = None
        fresh = have and time.time() - have.get("fetched", 0) < poe2db.TTL
        if fresh or poe2db.offline() or time.time() - _failed.get(name, 0) < RETRY:
            return have
        try:
            d = {"format": FORMAT, "fetched": time.time(), **_fetch(name)}
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as e:
            print(f"sheet {name} not updated:", type(e).__name__, e)
            _failed[name] = time.time()
            return have
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)
        return d


def priced(d: dict, prices) -> dict:
    """The Expedition sheet with what each recipe's reward sells for now, dearest first."""
    from soe.prices.pricecheck import _fmt

    rows = []
    for r in d.get("recipes") or []:
        m = re.match(r"(\d+)\s*[x×]\s+(.*)", r["name"])
        end = re.match(r"(.+?)\s+[x×](\d+)$", r["name"])
        n, name = (int(m[1]), m[2]) if m else (int(end[2]), end[1]) if end else (1, r["name"])
        p = prices.price(name)
        div = p["divine"] * n if p else None
        rows.append({**r, "divine": div, "price": _fmt(prices, div) if div is not None else None})
    rows.sort(key=lambda r: (r["divine"] is None, -(r["divine"] or 0), r["name"]))
    return {**d, "recipes": rows, "league": prices.league}


# ---- the player's marks
def marks_file() -> Path:
    return Path(os.environ.get("SOE_MARKS_FILE") or ROOT / "data" / "user" / "marks.json")


def marks() -> dict[str, str]:
    try:
        m = json.loads(marks_file().read_text(encoding="utf-8")).get("marks")
        return {str(k): v for k, v in m.items() if v in ("good", "bad")} if isinstance(m, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def mark(key: str, value: str | None) -> dict[str, str]:
    """Mark an entry as "good" or "bad" for this player, or (None) take the mark off."""
    if not key or len(key) > 300 or value not in ("good", "bad", None):
        raise ValueError("a mark is good, bad or none")
    with _marks_lock:
        m = marks()
        m.pop(key, None)
        if value:
            if len(m) >= 2000:
                raise ValueError("too many marks")
            m[key] = value
        f = marks_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"marks": m}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, f)
        return m
