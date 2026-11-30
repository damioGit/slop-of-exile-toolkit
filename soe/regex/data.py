"""Mod lines the in-game search box can see, per context (vendor gear, waystones, tablets, relics).

The regex builder needs every line that can appear on items of a context, so a pattern for the lines you want
can be checked against all the lines you do not want.

- gear: the knowledge base (PoB's mods, all item mods), base type names and item classes
- waystones: poe2db "Waystones" page, tables "Waystones Mods" and "Desecrated Waystone Mods"
- tablets: poe2db "Tablet" page, table "Precursor Towers Mods"
- relics: poe2db "Relics" page (the same ModsView data as gear pages)

Lines are normalised: lower case, every number or range replaced by "#". poe2db pages are cached in
data/poe2db/_regex_<context>.json for 7 days.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.error

from soe.kb import poe2db

CONTEXTS = ("gear", "waystone", "tablet", "relic")
_NUM = re.compile(r"[+-]?\(?-?\d+(?:\.\d+)?(?:\s*[-–—�]\s*-?\d+(?:\.\d+)?)?\)?")
_mem: dict[str, list[str]] = {}


def norm(line: str) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", "", line or "")).replace(" ", " ")
    s = _NUM.sub("#", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _table_lines(page_html: str, tab_id: str) -> list[str]:
    i = page_html.find(f'id="{tab_id}"')
    if i < 0:
        return []
    nxt = re.compile(r'id="[^"]+" class="tab-pane').search(page_html, i + len(tab_id) + 6)
    blk = page_html[i:nxt.start() if nxt else None]
    lines = []
    for row in re.findall(r"<tr>(.*?)</tr>", blk, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if not cells:
            continue
        for part in re.split(r"<br\s*/?>", cells[-1]):
            n = norm(part)
            if n:
                lines.append(n)
    return lines


def _poe2db_lines(ctx: str) -> list[str]:
    f = poe2db.DIR / f"_regex_{ctx}.json"
    data = None
    if f.exists():
        data = json.loads(f.read_text(encoding="utf-8"))
    if (data is None or data.get("format") != poe2db.FORMAT or time.time() - data.get("fetched", 0) > poe2db.TTL) and not poe2db.offline():
        try:
            if ctx == "relic":
                d = poe2db.page_data("Relics")
                lines = [norm(ln) for m in (d or {}).get("normal", []) for ln in m["text"].split(" / ")]
            else:
                page, tabs = {"waystone": ("Waystones", ["WaystonesMods", "DesecratedWaystoneMods"]),
                              "tablet": ("Tablet", ["PrecursorTowersMods"])}[ctx]
                raw = poe2db._get(f"https://poe2db.tw/us/{page}").decode("utf-8", "replace")
                lines = [ln for tab in tabs for ln in _table_lines(raw, tab)]
            if lines:
                data = {"format": poe2db.FORMAT, "fetched": time.time(), "lines": sorted(set(lines))}
                poe2db.DIR.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except (urllib.error.URLError, OSError, TimeoutError, ValueError, KeyError):
            pass
    return (data or {}).get("lines", [])


def _gear_lines(kb) -> list[str]:
    rows = kb._rows("SELECT DISTINCT text FROM mods WHERE domain IN ('Item', 'Desecrated', 'Corruption', 'Runes')")
    lines = {norm(ln) for r in rows for ln in re.split(r"\n| / ", r["text"] or "")}
    lines |= {norm(r["name"]) for r in kb._rows("SELECT name FROM bases WHERE hidden = 0")}
    lines |= {norm(f"Rarity: {r}") for r in ("Normal", "Magic", "Rare", "Unique")}
    return sorted(x for x in lines if x)


# property lines the search box also sees (the regex must not hit them by accident)
PROPERTIES = {
    "gear": ["Item Class: #", "Quality: +#%", "Armour: #", "Evasion Rating: #", "Energy Shield: #", "Requirements:",
             "Level: #", "Str: #", "Dex: #", "Int: #", "Item Level: #", "Sockets: S S", "Physical Damage: #",
             "Elemental Damage: #", "Critical Hit Chance: #%", "Attacks per Second: #", "Reload Time: #",
             "Block chance: #%", "Spirit: #", "Charm Slots: #", "Corrupted", "Unidentified", "Mirrored"],
    "waystone": ["Waystone (Tier #)", "Waystone Tier: #", "Area Level: #", "Revives Available: #", "Item Quantity: +#%",
                 "Item Rarity: +#%", "Monster Pack Size: +#%", "Magic Monsters: +#%", "Rare Monsters: +#%",
                 "Waystone Drop Chance: +#%", "Corrupted", "Unidentified", "Item Level: #"],
    "tablet": ["Uses Remaining: #", "Item Level: #", "Corrupted", "Unidentified"],
    "relic": ["Item Level: #", "Corrupted", "Unidentified"],
}


def lines(ctx: str, kb=None) -> list[str]:
    if ctx not in CONTEXTS:
        raise ValueError(f"unknown context {ctx}")
    if ctx not in _mem:
        if ctx == "gear":
            if kb is None:
                from soe.kb.query import KB
                kb = KB()
            _mem[ctx] = _gear_lines(kb)
        else:
            got = _poe2db_lines(ctx)
            if not got:
                return []
            _mem[ctx] = got
        _mem[ctx] = sorted(set(_mem[ctx]) | {norm(p) for p in PROPERTIES[ctx]})
    return _mem[ctx]
