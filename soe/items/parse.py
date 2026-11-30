"""Item text copied in game (Ctrl+C or Ctrl+Alt+C) -> a structured item.

The game copies an item as blocks separated by "--------":

    Item Class: Rings
    Rarity: Rare
    Doom Loop
    Sapphire Ring
    --------
    Requirements:
    Level: 45
    --------
    Item Level: 79
    --------
    +20% to Cold Resistance (implicit)
    --------
    +120 to maximum Mana
    --------
    Corrupted

Mod lines carry a suffix that says where they come from: (implicit), (rune), (enchant), (crafted),
(fractured), (desecrated). Ctrl+Alt+C adds a header line before each mod, such as
`{ Prefix Modifier "Hale" (Tier: 5) — Life }`, and the roll range after each number: `+89(80-99) to maximum Life`.

`parse()` returns a dict (see `Item`); `pob_text()` turns it into Path of Building's item text so the item can be
measured in the build.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SEP = "--------"
SOURCES = ("implicit", "rune", "enchant", "crafted", "fractured", "desecrated")
_SUFFIX = re.compile(r"\s*\((" + "|".join(SOURCES) + r")\)\s*$", re.I)
_RANGE = re.compile(r"(\d+(?:\.\d+)?)\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
_ADV_KIND = re.compile(r"^\{\s*(Prefix|Suffix|Implicit|Unique|Corrupted|Desecrated|Crafted)", re.I)
_ADV_NAME = re.compile(r'"([^"]*)"')
_ADV_TIER = re.compile(r"\((?:Tier|Rank):\s*(\d+)\)", re.I)
_NOT_MODS = re.compile(r"^(Requirements:|Level:|Str:|Dex:|Int:|Item Level:|Quality|Sockets:|Stack Size:|"
                       r"Rarity:|Item Class:|Waystone Tier:|Note:|Energy Shield:|Armour:|Evasion Rating:|"
                       r"Physical Damage:|Elemental Damage:|Fire Damage:|Cold Damage:|Lightning Damage:|"
                       r"Chaos Damage:|Critical Hit Chance:|Attacks per Second:|Reload Time:|Block chance:|"
                       r"Spirit:|Charm Slots:|Limited to:|Radius:|Lasts|Consumes|Currently has|Requires|"
                       r"Place into|Right click|Can be used|Travel to|Grants Skill:|Experience:|Mana Cost:|"
                       r"Cost:|Cast Time:|Reservation:|Cooldown Time:|Can only|Item Level)", re.I)
# Item Class -> PoB slot(s) to compare against
CLASS_SLOTS = {
    "rings": ["Ring 1", "Ring 2"], "amulets": ["Amulet"], "belts": ["Belt"], "body armours": ["Body Armour"],
    "helmets": ["Helmet"], "gloves": ["Gloves"], "boots": ["Boots"],
    "shields": ["Weapon 2"], "foci": ["Weapon 2"], "quivers": ["Weapon 2"], "bucklers": ["Weapon 2"],
}
WEAPON_CLASSES = ("staves", "staff", "quarterstaves", "wands", "sceptres", "bows", "crossbows", "spears",
                  "one hand maces", "two hand maces", "flails", "daggers", "claws", "one hand swords",
                  "two hand swords", "one hand axes", "two hand axes", "talismans", "warstaves")


@dataclass
class Mod:
    text: str                 # clean text, no ranges, no source suffix
    source: str = "explicit"  # explicit / implicit / rune / enchant / crafted / fractured / desecrated
    kind: str | None = None   # prefix / suffix (advanced copy only)
    name: str | None = None   # affix name (advanced copy only)
    tier: int | None = None
    ranges: list[tuple[float, float, float]] = field(default_factory=list)  # (value, min, max) per number
    affix: int | None = None  # advanced copy: lines with the same number are one mod
    game_kind: str | None = None  # prefix / suffix as the game itself says it (never worked out)

    def as_dict(self) -> dict:
        return {"text": self.text, "source": self.source, "kind": self.kind, "name": self.name, "tier": self.tier,
                "ranges": [list(r) for r in self.ranges], "affix": self.affix, "game_kind": self.game_kind}


def _blocks(text: str) -> list[list[str]]:
    out, cur = [], []
    for ln in text.replace("\r", "").split("\n"):
        ln = ln.strip()
        if ln == SEP:
            if cur:
                out.append(cur)
            cur = []
        elif ln:
            cur.append(ln)
    if cur:
        out.append(cur)
    return out


def _num(s: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def _mod(line: str, adv: tuple | None) -> Mod:
    src = "explicit"
    m = _SUFFIX.search(line)
    if m:
        src = m.group(1).lower()
        line = line[:m.start()]
    ranges = [(float(a), float(b), float(c)) for a, b, c in _RANGE.findall(line)]
    text = _RANGE.sub(r"\1", line).strip()
    mod = Mod(text=text, source=src, ranges=ranges)
    if adv:
        kind, name, tier, affix = adv
        if kind and kind.lower() in ("prefix", "suffix"):
            mod.kind = mod.game_kind = kind.lower()
        mod.affix = affix
        if kind and kind.lower() == "desecrated" and src == "explicit":
            mod.source = "desecrated"
        mod.name, mod.tier = name or None, int(tier) if tier else None
    return mod


def parse(text: str) -> dict:
    """Game item text -> {'class','rarity','name','base','ilvl','quality','corrupted','unidentified','sockets',
    'stack','level','mods':[...],'props':{...}}. Raises ValueError when the text is not an item."""
    blocks = _blocks(text)
    if not blocks or not any(ln.startswith("Rarity:") for ln in blocks[0]):
        raise ValueError("not an item copied from the game (Ctrl+C on an item)")
    head = blocks[0]
    item: dict = {"class": None, "rarity": None, "name": None, "base": None, "ilvl": None, "quality": 0,
                  "corrupted": False, "unidentified": False, "mirrored": False, "sockets": 0, "stack": None,
                  "level": None, "tier": None, "req": {}, "props": {}, "mods": [], "note": None}
    names = []
    for ln in head:
        if ln.startswith("Item Class:"):
            item["class"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("Rarity:"):
            item["rarity"] = ln.split(":", 1)[1].strip()
        else:
            names.append(ln)
    if len(names) >= 2:
        item["name"], item["base"] = names[0], names[1]
    elif names:
        item["name"] = item["base"] = names[0]

    mods: list[Mod] = []
    headers = 0
    for blk in blocks[1:]:
        first = blk[0]
        if first == "Requirements:":
            for ln in blk[1:]:
                k, _, v = ln.partition(":")
                n = _num(v)
                if n is not None:
                    item["req"][k.strip().lower()] = int(n)
            continue
        if first.startswith("Item Level:"):
            item["ilvl"] = int(_num(first) or 0)
            continue
        if first in ("Corrupted", "Unidentified", "Mirrored") or all(ln in ("Corrupted", "Unidentified", "Mirrored")
                                                                       for ln in blk):
            for ln in blk:
                item[ln.lower()] = True
            continue
        if first.startswith("Note:"):
            item["note"] = first.split(":", 1)[1].strip()
            continue
        # property block: "Key: value" lines (quality, armour, sockets, stack size, gem level...)
        gear = item["rarity"] in ("Normal", "Magic", "Rare", "Unique")
        rest = blk[1:] if (":" not in first and len(blk) > 1) else blk
        type_line = rest is not blk and all(":" in ln and not ln.startswith("{") for ln in rest) and \
            _NOT_MODS.match(rest[0]) and not _SUFFIX.search(first)
        if type_line:
            item["props"]["type"] = first  # "Spear": the line above Quality / Physical Damage / ...
            blk = rest
            first = blk[0]
        if (all(":" in ln and not ln.startswith("{") for ln in blk) and _NOT_MODS.match(first)) or not gear:
            for ln in blk:
                if ":" not in ln:
                    continue
                k, _, v = ln.partition(":")
                k, v = k.strip(), v.strip()
                low = k.lower()
                if low.startswith("quality"):
                    item["quality"] = int(_num(v) or 0)
                elif low == "sockets":
                    item["sockets"] = len(v.split())
                elif low == "stack size":
                    item["stack"] = int(_num(v.replace(",", "")) or 0)
                elif low == "level" and item["level"] is None:
                    item["level"] = int(_num(v) or 0)
                elif low == "waystone tier":
                    item["tier"] = int(_num(v) or 0)
                item["props"][k] = re.sub(r"\s*\((augmented|unmet)\)", "", v)
            continue
        if _NOT_MODS.match(first) and len(blk) <= 2 and not any(_SUFFIX.search(ln) for ln in blk):
            continue  # flavour/usage text and other single lines
        # mod block (or flavour text on uniques: dropped below when it has no number and no known shape)
        adv = None
        for ln in blk:
            if ln.startswith("{") and ln.endswith("}"):
                k, n, tr = _ADV_KIND.search(ln), _ADV_NAME.search(ln), _ADV_TIER.search(ln)
                headers += 1
                adv = (k and k.group(1), n and n.group(1), tr and tr.group(1), headers)
                continue
            if _NOT_MODS.match(ln):
                continue
            mods.append(_mod(ln, adv))
    # unique flavour text: the last mod block of a unique without numbers and in quotes or prose
    if item["rarity"] == "Unique":
        mods = [m for m in mods if not (m.source == "explicit" and not re.search(r"\d", m.text)
                                        and m.text[:1] in ('"', "'", "“"))]
    if item["rarity"] not in ("Normal", "Magic", "Rare", "Unique"):
        mods = []  # currency, gems, fragments: their text is a description, not mods
    item["mods"] = [m.as_dict() for m in mods]
    return item


def base_type(item: dict, kb=None) -> str | None:
    """The base type. Magic names wrap the base ("Hale Sapphire Ring of the Whelpling"): find the longest
    known base inside the name."""
    if item["rarity"] != "Magic" or kb is None:
        return item["base"]
    name = item["base"] or ""
    rows = kb._rows("SELECT name FROM bases WHERE ? LIKE '%' || name || '%' ORDER BY length(name) DESC LIMIT 1",
                    (name,))
    return rows[0]["name"] if rows else name


def slots_for(item: dict, kb=None) -> list[str]:
    cls = (item.get("class") or "").lower()
    if cls in CLASS_SLOTS:
        return CLASS_SLOTS[cls]
    if cls in WEAPON_CLASSES or (cls.endswith("s") and cls[:-1] in WEAPON_CLASSES):
        return ["Weapon 1"]
    if kb is not None:
        b = kb.base(base_type(item, kb) or "")
        if b:
            t = b["type"]
            for key, slots in CLASS_SLOTS.items():
                if key.rstrip("s").startswith(t.lower().rstrip("s")):
                    return slots
            if t in ("Shield", "Focus", "Quiver"):
                return ["Weapon 2"]
            if t not in ("Jewel", "Flask", "Charm"):
                return ["Weapon 1"]
    return []


def pob_text(item: dict, kb=None) -> str:
    """Path of Building's item text (the format `whatif(item_raw=...)` takes)."""
    rarity = (item["rarity"] or "Rare").upper()
    lines = [f"Rarity: {rarity}"]
    base = base_type(item, kb)
    if rarity in ("RARE", "UNIQUE") and item["name"] and item["name"] != item["base"]:
        lines.append(item["name"])
    lines.append(base or "")
    if item.get("ilvl"):
        lines.append(f"Item Level: {item['ilvl']}")
    if item.get("quality"):
        lines.append(f"Quality: {item['quality']}")
    imp = [m for m in item["mods"] if m["source"] in ("implicit", "rune", "enchant")]
    exp = [m for m in item["mods"] if m["source"] not in ("implicit", "rune", "enchant")]
    lines.append(f"Implicits: {len(imp)}")
    lines += [m["text"] for m in imp]
    lines += [("{crafted}" if m["source"] == "crafted" else "") + m["text"] for m in exp]
    if item.get("corrupted"):
        lines.append("Corrupted")
    return "\n".join(lines)
