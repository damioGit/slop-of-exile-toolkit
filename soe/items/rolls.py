"""What can still roll on an item copied in game.

The plain copy (Ctrl+C) lists lines, not mods: a hybrid mod is two lines in one slot, two mods with the same stat are
added up into one line, and some lines can be a prefix or a suffix (item rarity on a ring). So `explain` looks for
every set of mods that gives exactly these lines, and everything after it (free slots, what can roll, its chance) is
worked out for each of them. When they agree there is one answer, otherwise a range.

Real items also have mods our data does not know (special sources, old values). When one or two lines are in the way,
`explain_loose` counts them as unknown mods of either side and says so: that answer is approximate. With more of them
there is no answer. A crafted mod may or may not take a slot (no source says), so every case counts.

The chances are for the next added mod (spawn weights from poe2db): Transmutation on a normal item, Augmentation or
Regal on a magic one, Exalted on a rare with a free slot. A full rare gets the Chaos Orb's, averaged over the mod it
removes.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from itertools import combinations, product

from soe.i18n import t
from soe.items.craft import affix_limits, can_roll, family, pool_by_group, special_limits
from soe.items.parse import base_type

SIDES = ("Prefix", "Suffix")
SIDE_SOURCES = ("implicit", "rune", "enchant")  # not in a prefix or suffix slot
MAX_CANDIDATES = 18   # more possible mods than this: too many sets to check
MAX_SETS = 400        # more explanations than this say nothing useful
_TOKEN = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(-?\d+(?:\.\d+)?)")
MAX_UNKNOWN = 2       # lines no known mod gives that may still be counted as unknown mods


def line_key(line: str) -> tuple[str, list[tuple[float, float]]]:
    """("+# to maximum life", [(low, high)]): the wording, and the bounds of every number in it."""
    bounds = []

    def sub(m):
        lo, hi = (float(m.group(1)), float(m.group(2))) if m.group(3) is None else (float(m.group(3)),) * 2
        bounds.append((min(lo, hi), max(lo, hi)))
        return "#"
    return re.sub(r"\s+", " ", _TOKEN.sub(sub, line)).strip().lower(), bounds


@dataclass(frozen=True)
class Cand:
    """One mod that could be on the item: all its tiers have the same lines."""
    side: str
    fams: frozenset
    keys: tuple             # the wording of each of its lines
    tiers: tuple            # per tier: per line: its bounds
    group: str
    adds_tags: tuple = ()


def candidates(kb, base: dict, groups: dict) -> list[Cand]:
    """Every mod of the base's pool, plus essence and desecrated ones (poe2db)."""
    from soe.items.crafter import _essence_index
    from soe.kb import poe2db

    rows = [(side, m.get("fams") or [family(grp)], m["text"], grp, m.get("adds_tags") or [])
            for (side, grp), tiers in groups.items() for m in tiers]
    rows += [(e["affix"], e["fams"], e["mod_text"], e["grp"], e.get("adds_tags") or [])
             for es in _essence_index(kb, base, 100).values() for e in es]
    rows += [(d["type"], d["fams"], d["text"], d["fams"][0], [])
             for d in (poe2db.for_base(base) or {}).get("desecrated", []) if d["fams"]]
    found: dict[tuple, dict] = {}
    for side, fams, text, grp, adds in rows:
        if side not in SIDES:
            continue
        parts = sorted((line_key(p) for p in text.split(" / ")), key=lambda p: p[0])
        keys = tuple(k for k, _ in parts)
        if len(set(keys)) != len(keys):
            continue
        rec = found.setdefault((side, frozenset(fams), keys), {"tiers": {}, "group": grp, "adds": set()})
        rec["tiers"][tuple(tuple(b) for _, b in parts)] = None
        rec["adds"].update(adds)
    return [Cand(side, fams, keys, tuple(r["tiers"]), r["group"], tuple(sorted(r["adds"])))
            for (side, fams, keys), r in found.items()]


def _fits(cands: list[Cand], values: dict[str, list[float]], boost: float) -> bool:
    """Can these mods together give these lines? Lines two mods share are added up."""
    for pick in product(*(c.tiers for c in cands)):
        total: dict[str, list] = {}
        for c, tier in zip(cands, pick):
            for key, bounds in zip(c.keys, tier):
                total.setdefault(key, []).append(bounds)
        if all(_line_fits(total.get(k), v, boost) for k, v in values.items()):
            return True
    return False


def _line_fits(parts: list | None, vals: list[float], boost: float) -> bool:
    if not parts or any(len(p) != len(vals) for p in parts):
        return False
    for i, v in enumerate(vals):
        bounds = [p[i] for p in parts]
        if all(lo == hi == v for lo, hi in bounds):
            continue  # a fixed number in the text ("per 10 Strength") need not be added up
        lo, hi = sum(b[0] for b in bounds), sum(b[1] for b in bounds)
        if boost:  # catalyst quality may have raised the value
            lo, hi = min(lo, lo * (1 + boost)), max(hi, hi * (1 + boost))
        if not lo - 1e-6 <= v <= hi + 1e-6:
            return False
    return True


def _connected(cands: list[Cand]) -> list[list[Cand]]:
    """Mods that share a line must be checked together, the others on their own."""
    out: list[list[Cand]] = []
    for c in cands:
        hit = [g for g in out if any(set(c.keys) & set(x.keys) for x in g)]
        out = [g for g in out if g not in hit] + [[x for g in hit for x in g] + [c]]
    return out


def _sets(lines: dict[str, list[float]], pool: list[Cand], limits: dict[str, int], boost: float) -> list[tuple] | None:
    """Every set of mods that gives exactly these lines. None = too many to check."""
    use = [c for c in pool if all(k in lines for k in c.keys)]
    if len(use) > MAX_CANDIDATES:
        return None
    cache: dict[frozenset, bool] = {}
    out: list[tuple] = []

    def check(chosen: list[Cand]) -> bool:
        if set().union(*(c.keys for c in chosen)) != set(lines):
            return False
        for g in _connected(chosen):
            k = frozenset(g)
            if k not in cache:
                cache[k] = _fits(g, {x: lines[x] for c in g for x in c.keys}, boost)
            if not cache[k]:
                return False
        return True

    def walk(i: int, chosen: list[Cand], count: Counter, fams: frozenset):
        if len(out) > MAX_SETS:
            return
        if i == len(use):
            if chosen and check(chosen):
                out.append(tuple(chosen))
            return
        c = use[i]
        if count[c.side] < limits[c.side] and not c.fams & fams:
            count[c.side] += 1
            walk(i + 1, [*chosen, c], count, fams | c.fams)
            count[c.side] -= 1
        walk(i + 1, chosen, count, fams)

    walk(0, [], Counter(), frozenset())
    return None if len(out) > MAX_SETS else out


def explain(item: dict, pool: list[Cand], limits: dict[str, int]) -> list[tuple] | None:
    """Every set of mods that gives exactly the item's lines: tuples of (Cand, fractured, line texts).
    [] = nothing explains it, None = too many possibilities."""
    boost = item.get("quality", 0) / 100 if (item.get("class") or "") in ("Rings", "Amulets") else 0
    plain: dict[str, list[float]] = {}
    texts: dict[str, str] = {}
    units: dict[tuple, dict] = {}   # lines known to be one mod: an advanced copy's header, a fractured mod...
    crafted = [m["text"] for m in item["mods"] if m["source"] == "crafted"]
    for m in item["mods"]:
        if m["source"] in SIDE_SOURCES or m["source"] == "crafted":
            continue
        key, bounds = line_key(m["text"])
        vals = [b[0] for b in bounds]
        if m.get("affix") is not None or m["source"] in ("fractured", "desecrated"):
            unit = (m["source"], m.get("affix"))
            u = units.setdefault(unit, {"lines": {}, "texts": [], "side": (m.get("game_kind") or "").capitalize() or None,
                                        "frac": m["source"] == "fractured"})
            if key in u["lines"]:
                return []
            u["lines"][key] = vals
            u["texts"].append(m["text"])
        else:
            if key in plain:
                return []  # the game adds equal stats up, so this is something we do not know
            plain[key] = vals
            texts[key] = m["text"]
    options: list[list[tuple]] = []  # for every unit, the mods it can be
    for u in units.values():
        opts = [((c, u["frac"], tuple(u["texts"])),) for c in pool
                if set(c.keys) == set(u["lines"]) and u["side"] in (None, c.side) and _fits([c], u["lines"], boost)]
        if not opts:
            return []
        options.append(opts)
    if plain:
        sets = _sets(plain, pool, limits, boost)
        if not sets:
            return sets
        options.append([tuple((c, False, tuple(texts[k] for k in c.keys)) for c in s) for s in sets])
    if crafted:  # one crafted mod, next to its own family if need be: a prefix, a suffix, or no slot at all
        options.append([()] + [((unknown_mod(side), False, tuple(crafted)),) for side in SIDES])
    n = 1
    for o in options:
        n *= len(o)
    if n > MAX_SETS * 4:
        return None
    out: dict[frozenset, tuple] = {}
    for combo in product(*options):
        mods = tuple(x for part in combo for x in part)
        count = Counter(c.side for c, _, _ in mods)
        fams = [f for c, _, _ in mods for f in c.fams]
        if len(set(fams)) == len(fams) and all(count[s] <= limits[s] for s in SIDES):
            out.setdefault(frozenset((c, fr) for c, fr, _ in mods), mods)
    return list(out.values())


def unknown_mod(side: str, fams=frozenset()) -> Cand:
    """A mod we only know to take a slot on this side."""
    return Cand(side, frozenset(fams), (), (), "")


def explain_loose(item: dict, pool: list[Cand], limits: dict[str, int]) -> tuple[list[tuple] | None, list[str]]:
    """Like `explain`, but when nothing fits, the fewest lines (at most two) that are in the way become unknown mods:
    (sets, those lines). With lines in the second part the sets are only approximate."""
    sets = explain(item, pool, limits)
    if sets or sets is None:
        return sets, []
    idx = [i for i, m in enumerate(item["mods"]) if m["source"] not in (*SIDE_SOURCES, "crafted")]
    by_key: dict[str, list[Cand]] = {}
    for c in pool:
        for k in c.keys:
            by_key.setdefault(k, []).append(c)
    for n in range(1, MAX_UNKNOWN + 1):
        found: dict[frozenset, tuple] = {}
        lines: list[str] = []
        for out in combinations(idx, n):
            rest = {**item, "mods": [m for i, m in enumerate(item["mods"]) if i not in out]}
            base = explain(rest, pool, limits) if any(i not in out for i in idx) else [()]
            if base is None:
                return None, []
            gone = [item["mods"][i] for i in out]
            if not base:
                continue
            fracs = [m["source"] == "fractured" for m in gone]
            # a known wording with an impossible value (+53% to Chaos Resistance) still takes its family
            fams = [frozenset().union(*(c.fams for c in by_key.get(line_key(m["text"])[0], []) if len(c.keys) == 1))
                    for m in gone]
            ways = [[((side, f),) for side in SIDES] for f in range(n)]
            extra = [tuple((unknown_mod(side, fams[f]), fracs[f], (gone[f]["text"],)) for part in way for side, f in part)
                     for way in product(*ways)]
            if n == 2 and gone[0]["source"] == gone[1]["source"]:  # or both lines are one mod
                extra += [((unknown_mod(side, fams[0] | fams[1]), fracs[0], tuple(m["text"] for m in gone)),)
                          for side in SIDES]
            hit = False
            for mods, add in product(base, extra):
                full = (*mods, *add)
                count = Counter(c.side for c, _, _ in full)
                if all(count[s] <= limits[s] for s in SIDES):
                    found.setdefault(frozenset((c, fr, ln) for c, fr, ln in full), full)
                    hit = True
            if hit:
                lines += [m["text"] for m in gone if m["text"] not in lines]
            if len(found) > MAX_SETS:
                return None, []
        if found:
            return list(found.values()), lines
    return [], []


def from_pob(raw: str, base: dict, rarity: str = "Rare") -> dict:
    """PoB's item text as the kind of item `explain` takes (only its mods and catalyst quality)."""
    from soe.advisor.checkup import split_item
    from soe.items.craft import _clean

    mods = []
    for i, ln in enumerate(split_item(raw)[2]):
        text = _clean(ln)
        if text and text not in ("Corrupted", "Mirrored", "Split", "Sanctified"):
            src = next((x for x in ("fractured", "desecrated", "crafted") if "{" + x + "}" in ln), "explicit")
            mods.append({"text": text, "source": src, "line": i})
    q = re.search(r"^CatalystQuality: (\d+)", raw, re.M)
    jewellery = base.get("type") in ("Ring", "Amulet")
    return {"mods": mods, "rarity": rarity, "class": base["type"] + "s" if jewellery else base.get("type") or "",
            "quality": int(q.group(1)) if q and jewellery else 0}


# ---- what can roll -----------------------------------------------------------------------------------------
def _chances(mods: list[Cand], sides: list[str], groups: dict, base_tags: set) -> dict[tuple, float]:
    """(side, group) -> chance that the next mod, added to one of these sides, is from the group."""
    fams = frozenset(f for c in mods for f in c.fams)
    tags = base_tags | {x for c in mods for x in c.adds_tags}
    weight = {}
    for (side, grp), tiers in groups.items():
        if side not in sides or frozenset(tiers[0].get("fams") or [family(grp)]) & fams:
            continue
        w = sum(m.get("w", 1) for m in tiers if m.get("weight_keys") is None or can_roll(m, tags))
        if w > 0:
            weight[(side, grp)] = w
    total = sum(weight.values())
    return {k: w / total for k, w in weight.items()}


def _open(mods, limits: dict[str, int]) -> dict[str, int]:
    count = Counter(c.side for c, _, _ in mods)
    return {s: limits[s] - count[s] for s in SIDES}


def analyse(item: dict, kb) -> dict | None:
    """What can still roll on the item. None for items that cannot get mods (currency, uniques, unknown bases)."""
    if kb is None or item["rarity"] not in ("Normal", "Magic", "Rare"):
        return None
    base = kb.base(base_type(item, kb) or "")
    if not base:
        return None
    all_groups = pool_by_group(kb, base["name"], 100)
    if not all_groups:
        return None
    for flag, why in (("corrupted", t("Corrupted: no more mods can be added.", "Skorumpowany: nie da się już dodać modów.")),
                      ("mirrored", t("Mirrored: no more mods can be added.", "Kopia z Mirrora: nie da się już dodać modów.")),
                      ("unidentified", t("Identify it first.", "Najpierw zidentyfikuj item."))):
        if item.get(flag):
            return {"possible": False, "why": why}
    if not item.get("ilvl"):
        return {"possible": False, "why": t("The item has no item level.", "Item nie ma poziomu (item level).")}
    rarity = item["rarity"]
    if rarity == "Magic" and special_limits(base):
        return {"possible": False, "why": t("This base changes how many mods fit, and no source says how that works on "
                                            "a magic item.", "Ta baza zmienia limit modów, a żadne źródło nie mówi, "
                                            "jak to działa na magicznym itemie.")}
    limits = affix_limits(base, rarity)
    unknown: list[str] = []
    if rarity == "Normal":
        sets: list | None = [()]
    else:
        sets, unknown = explain_loose(item, candidates(kb, base, all_groups), limits)
    if not sets:
        return {"possible": False, "unknown": True, "why":
                t("These lines fit too many different sets of mods.", "Te linie pasują do zbyt wielu różnych zestawów modów.")
                if sets is None else
                t("Too many of its lines come from mods we do not know, so the free slots are not known.",
                  "Za dużo linii pochodzi z nieznanych modów, więc nie wiadomo, ile jest wolnych miejsc.")}
    groups = pool_by_group(kb, base["name"], item["ilvl"])
    base_tags = set(base.get("tags") or [])
    opens = [_open(s, limits) for s in sets]
    if rarity == "Normal":
        rare, currency = affix_limits(base, "Rare"), "Orb of Transmutation"
        if special_limits(base):
            return {"possible": False, "why": t("This base changes how many mods fit, and no source says how that "
                                                "works on a magic item.", "Ta baza zmienia limit modów, a żadne "
                                                "źródło nie mówi, jak to działa na magicznym itemie.")}
    elif rarity == "Magic":
        rare = affix_limits(base, "Rare")
        # a magic item with both mods cannot take an Augmentation: the Regal Orb adds the next one
        full = all(not any(o.values()) for o in opens)
        currency = "Regal Orb" if full else "Orb of Augmentation"
    else:
        rare = limits
        currency = "Chaos Orb" if all(not any(o.values()) for o in opens) else "Exalted Orb"
    per_set = []
    for s, free in zip(sets, opens):
        mods = [c for c, _, _ in s]
        if currency == "Chaos Orb":
            removable = [i for i, (_, frac, _) in enumerate(s) if not frac]
            mean: Counter = Counter()
            for i in removable:
                left = mods[:i] + mods[i + 1:]
                for k, p in _chances(left, [mods[i].side], groups, base_tags).items():
                    mean[k] += p / len(removable)
            per_set.append(dict(mean))
        else:
            use = _open(s, rare) if currency == "Regal Orb" else free
            per_set.append(_chances(mods, [x for x in SIDES if use[x] > 0], groups, base_tags))
    rows = []
    for key in {k for p in per_set for k in p}:
        ps = [p.get(key, 0.0) for p in per_set]
        tiers = groups[key]
        total = sum(m.get("w", 1) for m in tiers)
        rows.append({"type": key[0], "group": key[1], "text": tiers[0]["text"],
                     "chance": [round(min(ps) * 100, 2), round(max(ps) * 100, 2)],
                     # how often a hit is the best tier this item level allows
                     "best_share": round(tiers[0].get("w", 1) / total * 100, 1) if total else 0,
                     "tiers": [{"tier": i, "text": m["text"], "level": m["level"] or 1}
                               for i, m in enumerate(tiers, 1)],
                     "all_tiers": len(all_groups.get(key) or tiers)})
    rows.sort(key=lambda r: (-r["chance"][1], r["text"]))
    from soe.kb import poe2db

    return {"possible": True, "unknown_lines": unknown, "currency": currency, "sets": len(sets), "limits": limits, "rows": rows,
            "open": {x: [min(o[x] for o in opens), max(o[x] for o in opens)] for x in SIDES},
            "open_total": [min(sum(o.values()) for o in opens), max(sum(o.values()) for o in opens)],
            "weights": "poe2db" if poe2db.for_base(base) else "equal"}


def sole_groups(item: dict, kb, base: dict) -> dict[str, tuple] | None:
    """Line text -> (side, group), for the lines that are one whole mod in every explanation (so their tier is certain).
    None when the item cannot be explained."""
    groups = pool_by_group(kb, base["name"], 100)
    sets, unknown = explain_loose(item, candidates(kb, base, groups), affix_limits(base, item["rarity"]))
    if not sets or unknown:  # an approximate answer is not good enough to name a tier
        return None
    seen: dict[str, set] = {}
    for s in sets:
        by_line: dict[str, list] = {}
        for c, _, lines in s:
            for ln in lines:
                by_line.setdefault(ln, []).append((c.side, c.group) if len(c.keys) == 1 else None)
        for ln, cs in by_line.items():
            seen.setdefault(ln, set()).add(cs[0] if len(cs) == 1 else None)
    return {ln: next(iter(v)) for ln, v in seen.items() if len(v) == 1 and None not in v}
