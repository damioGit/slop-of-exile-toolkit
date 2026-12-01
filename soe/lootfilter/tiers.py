"""Price tiers from poe.ninja written into a filter, between two marker lines at its top.

Currency-like items (currency, essences, runes, soul cores, fragments, omens, uncut gems...) are tiered by their
own price; uniques by base type, using the most valuable uncorrupted unique on that base (the filter cannot tell
uniques on one base apart). Only valuable tiers get blocks; everything else falls through to the player's filter.
The same section is replaced on every refresh, so prices follow the market while the rest of the filter stays.
"""
from __future__ import annotations

import time

from soe.prices.ninja import EXCHANGE_TYPES, UNIQUE_TYPES

BEGIN = "#### Slop of Exile Toolkit: price tiers (BEGIN, rewritten on refresh) ####"
END = "#### Slop of Exile Toolkit: price tiers (END) ####"
# exchange categories that drop as stackable/ground items the filter knows by BaseType
# (uncut gems are priced per level, which BaseType cannot tell apart; lineage supports drop as gems)
EXCHANGE_FOR_FILTER = [t for t in EXCHANGE_TYPES if t not in ("LineageSupportGems", "UncutGems")]

DEFAULT_TIERS = [
    {"id": "S", "min_divine": 1.0, "style": {
        "SetFontSize": [45], "SetTextColor": [255, 0, 0, 255], "SetBorderColor": [255, 0, 0, 255],
        "SetBackgroundColor": [255, 255, 255, 255], "PlayAlertSound": [6, 300], "PlayEffect": ["Red"],
        "MinimapIcon": [0, "Red", "Star"]}},
    {"id": "A", "min_divine": 0.25, "style": {
        "SetFontSize": [42], "SetTextColor": [255, 255, 255, 255], "SetBorderColor": [255, 255, 255, 255],
        "SetBackgroundColor": [200, 60, 0, 240], "PlayAlertSound": [1, 300], "PlayEffect": ["Orange"],
        "MinimapIcon": [1, "Orange", "Diamond"]}},
    {"id": "B", "min_divine": 0.05, "style": {
        "SetFontSize": [38], "SetTextColor": [0, 0, 0, 255], "SetBorderColor": [0, 0, 0, 255],
        "SetBackgroundColor": [230, 200, 60, 230], "PlayAlertSound": [2, 200], "PlayEffect": ["Yellow"],
        "MinimapIcon": [2, "Yellow", "Circle"]}},
]


# Exceptional bases have one socket more than a normal base of their kind (PoB's limit, 4 or 3, also counts the one
# from corruption). Only class names seen in real filters: a name the game does not know could break the filter.
EXCEPTIONAL = {3: ["Body Armours", "Bows", "Crossbows", "Quarterstaves", "Staves", "Two Hand Maces"],
               2: ["Helmets", "Gloves", "Boots", "Shields", "Bucklers", "Foci", "Wands", "Sceptres", "Spears", "One Hand Maces"]}
EXCEPTIONAL_STYLE = {
    "SetFontSize": [42], "SetTextColor": [255, 255, 255, 255], "SetBorderColor": [90, 220, 190, 255],
    "SetBackgroundColor": [12, 74, 66, 240], "PlayAlertSound": [2, 200], "PlayEffect": ["Cyan"],
    "MinimapIcon": [1, "Cyan", "Hexagon"]}


def _exceptional() -> list[str]:
    style = [f"  {k} " + " ".join(str(x) for x in v) for k, v in EXCEPTIONAL_STYLE.items()]
    lines = []
    for n, classes in EXCEPTIONAL.items():
        lines += [f"Show # SoE exceptional sockets ({n}+)", "  Corrupted False", "  Rarity <= Rare", f"  Sockets >= {n}",
                  f"  Class == {_q(classes)}", *style, ""]
    return lines


def _values(prices, typ: str) -> dict[str, float]:
    kind = "exchange" if typ in EXCHANGE_TYPES else "stash"
    data = prices._load(kind, typ) or {}
    out: dict[str, float] = {}
    if kind == "exchange":
        names = {i["id"]: i["name"] for i in data.get("items", [])}
        for ln in data.get("lines", []):
            n = names.get(ln["id"])
            if n and ln.get("primaryValue") is not None:
                out[n] = ln["primaryValue"]
    else:
        for ln in data.get("lines", []):
            base, v = ln.get("baseType"), ln.get("primaryValue")
            if base and v is not None and not ln.get("corrupted") and (ln.get("listingCount") or 0) >= 3:
                out[base] = max(out.get(base, 0), v)
    return out


def assign(prices, tiers: list[dict] | None = None) -> dict:
    """{"currency": {tier: [names]}, "uniques": {tier: [bases]}} for tiers sorted by min_divine, best first."""
    tiers = sorted(tiers or DEFAULT_TIERS, key=lambda t: t["min_divine"], reverse=True)

    def bucket(values: dict[str, float]) -> dict[str, list]:
        out = {t["id"]: [] for t in tiers}
        for name, v in sorted(values.items(), key=lambda kv: -kv[1]):
            tier = next((t["id"] for t in tiers if v >= t["min_divine"]), None)
            if tier:
                out[tier].append(name)
        return out

    cur: dict[str, float] = {}
    for typ in EXCHANGE_FOR_FILTER:
        cur.update(_values(prices, typ))
    uni: dict[str, float] = {}
    for typ in UNIQUE_TYPES:
        for b, v in _values(prices, typ).items():
            uni[b] = max(uni.get(b, 0), v)
    return {"currency": bucket(cur), "uniques": bucket(uni), "tiers": tiers}


def _q(names: list[str]) -> str:
    return " ".join('"' + n.replace('"', "") + '"' for n in names)


def section(prices, tiers: list[dict] | None = None, exceptional: bool = False) -> tuple[str, dict]:
    a = assign(prices, tiers)
    lines = [BEGIN, f"# poe.ninja, league {prices.league}, {time.strftime('%Y-%m-%d %H:%M')}. "
                    "Edit the tiers in the toolkit, not here.", ""]
    counts = {}
    for t in a["tiers"]:
        style = [f"  {k} " + " ".join(str(x) for x in v) for k, v in t["style"].items()]
        cur, uni = a["currency"][t["id"]], a["uniques"][t["id"]]
        counts[t["id"]] = {"currency": len(cur), "uniques": len(uni), "min_divine": t["min_divine"]}
        if cur:
            lines += [f"Show # SoE tier {t['id']}: currency and other stackables worth {t['min_divine']}+ div",
                      f"  BaseType == {_q(cur)}", *style, ""]
        if uni:
            lines += [f"Show # SoE tier {t['id']}: uniques worth {t['min_divine']}+ div (best unique on the base)",
                      "  Rarity == Unique", f"  BaseType == {_q(uni)}", *style, ""]
    if exceptional:
        lines += _exceptional()
    lines.append(END)
    return "\n".join(lines), {"tiers": counts, "league": prices.league}


def apply(text: str, sec: str) -> str:
    """Put the section at the top of the filter, replacing an earlier one."""
    nl = "\r\n" if "\r\n" in text else "\n"
    body = text.replace("\r\n", "\n")
    if BEGIN in body and END in body:
        i, j = body.index(BEGIN), body.index(END) + len(END)
        body = body[:i] + sec + body[j:]
    else:
        body = sec + "\n\n" + body
    return body.replace("\n", nl)


def strip(text: str) -> str:
    body = text.replace("\r\n", "\n")
    if BEGIN in body and END in body:
        i, j = body.index(BEGIN), body.index(END) + len(END)
        body = (body[:i] + body[j:]).lstrip("\n")
    return body
