"""Well of Souls helper: what a bone can reveal on this item, how often, and what each option is worth to the build.

Desecration (soe.items.crafter docstring has the rules): a bone adds an unrevealed mod to a rare with room; at the
Well of Souls you see three options and keep one. Options come from the base's mods and its desecrated-only mods
(Ancient bones: mods of level 40+), never a family the item already has. Necromancy omens pick the side, Abyssal
Echoes rerolls the three options once.

For each mod group that can show up: the chance it is among the three options (Monte Carlo over the poe2db
weights), and the gain in PoB when the item gets it (middle of its best reachable tier) in its slot. On top: the
chance that at least one of the options is worth having, with and without Abyssal Echoes.

Which mods the item has comes from soe.items.rolls (a line is not a mod). When its lines fit several sets of mods, the
options are drawn for every different case and the chances are ranges; cases without room for a bone are left out and
the result says that the item may be full.
"""
from __future__ import annotations

import random
import re
from collections import Counter

from soe.i18n import t
from soe.items import crafter as C, rolls
from soe.items.parse import base_type, parse, pob_text, slots_for
from soe.items.simulator import SimPool
from soe.items.craft import affix_limits, pool_by_group
from soe.kb import poe2db

SIMS = 3000
MAX_STATES = 12  # different cases to draw for; more say nothing useful
_NUMS = re.compile(r"\((-?\d+(?:\.\d+)?)[-–](-?\d+(?:\.\d+)?)\)")


def _mid(text: str) -> str:
    """'+(10-15) to X' -> '+12 to X' (PoB reads a fixed roll)."""
    def f(m):
        a, b = float(m.group(1)), float(m.group(2))
        v = (a + b) / 2
        return str(int(round(v))) if a.is_integer() and b.is_integer() else f"{v:.2f}"
    return _NUMS.sub(f, text)


def analyse(kb, item_text: str, bone: str, side: str | None = None, session=None) -> dict:
    item = parse(item_text)
    if item["rarity"] != "Rare":
        raise ValueError(t("Bones work on rare items.", "Kości działają na rzadkich itemach."))
    bname = base_type(item, kb)
    base = kb.base(bname or "")
    if not base:
        raise ValueError(t(f"Unknown base {bname}.", f"Nieznana baza {bname}."))
    if item.get("corrupted") or item.get("mirrored"):
        raise ValueError(t("This item cannot be changed any more.", "Tego itemu nie da się już zmienić."))
    if any(m["source"] == "desecrated" for m in item["mods"]):
        raise ValueError(t("The item already has a desecrated mod (one per item).",
                           "Item ma już mod desecrated (jeden na item)."))
    ilvl = int(item.get("ilvl") or 82)
    groups = pool_by_group(kb, base["name"], ilvl)
    data = poe2db.for_base(base)
    limits = affix_limits(base)
    pool = SimPool(groups, set(base.get("tags") or []), data, ilvl)
    sets, unknown = rolls.explain_loose(item, rolls.candidates(kb, base, pool_by_group(kb, base["name"], 100)), limits) \
        if any(m["source"] not in rolls.SIDE_SOURCES for m in item["mods"]) else ([()], [])
    if not sets:
        raise ValueError(t("The item's lines do not say which mods it has, so its free slots are not known.",
                           "Z linii itemu nie wynika, jakie ma mody, więc nie wiadomo, ile ma wolnych miejsc."))
    # what matters for the draw, once per different case: the open sides, the families and the tags on the item
    states = {}
    for mods in sets:
        count = Counter(c.side for c, _, _ in mods)
        open_ = tuple(x for x in C.SIDES if count[x] < limits[x] and (side is None or x == side))
        fams = frozenset(f for c, _, _ in mods for f in c.fams)
        tags = frozenset(x for c, _, _ in mods for x in c.adds_tags)
        states[(open_, fams, tags)] = None
    usable = sorted((st for st in states if st[0]), key=lambda st: (st[0], sorted(st[1]), sorted(st[2])))
    if not usable:
        raise ValueError(t("No room on that side.", "Brak miejsca po tej stronie.") if side else
                         t("The item has no room for another mod.", "Item nie ma miejsca na kolejny mod."))
    if len(usable) > MAX_STATES:
        raise ValueError(t("The item's lines fit too many different sets of mods.",
                           "Linie itemu pasują do zbyt wielu różnych zestawów modów."))
    min_lvl = C.BONE_MIN.get(bone, 0)
    draws = []   # per case: the 3 options (groups) of each try
    for open_, fams, tags in usable:
        rng = random.Random(5)
        have = [{"fams": fams, "adds_tags": list(tags)}]
        tries = []
        for _ in range(SIMS):
            s_ = rng.choice(open_)  # without a Necromancy omen the side is random among the open ones
            opts = []
            for _ in range(C.REVEAL_OPTIONS):
                o = pool.pick(rng, have, [s_], min_lvl, reveal=True, avoid=opts)
                if o:
                    opts.append(o)
            tries.append({(o["type"], o["grp"]) for o in opts})
        draws.append(tries)
    counts = [Counter(k for keys in tries for k in keys) for tries in draws]
    seen = Counter()
    for c in counts:
        for k, n in c.items():
            seen[k] = max(seen[k], n)
    # the best reachable tier of each group (its text), for the build measurement
    best: dict = {}
    for s_ in C.SIDES:
        for e in pool.entries[s_] + pool.des[s_]:
            if e["level"] < min_lvl:
                continue
            k = (e["type"], e["grp"])
            if k not in best or e["level"] > best[k]["level"]:
                best[k] = e
    slot, impact = None, {}
    if session is not None and getattr(session, "base", None):
        slots = slots_for(item, kb)
        if slots:
            from soe.optimize.objective import Objective

            obj = Objective()
            slot = slots[0]
            raw = pob_text(item, kb)
            with session.lock:
                # the gain of each option is against this same item without it, not against your current item
                ref = session.pob.whatif(slot=slot, item_raw=raw)
                ref.pop("points", None)
                for k in seen:
                    e = best.get(k)
                    if not e:
                        continue
                    try:
                        w = session.pob.whatif(slot=slot, item_raw=raw + "\n" + _mid(e["text"]).replace(" / ", "\n"))
                    except Exception:
                        continue
                    w.pop("points", None)
                    impact[k] = obj.explain(w, ref)
    def span(values) -> list[float]:
        return [round(min(values) * 100, 1), round(max(values) * 100, 1)]

    rows = []
    for k, _ in seen.most_common():
        e = best.get(k)
        rows.append({"type": k[0], "group": k[1], "text": (e or {}).get("text") or k[1],
                     "desecrated_only": bool(e and e.get("desecrated_only")),
                     "chance": span([c[k] / SIMS for c in counts]),  # the same numbers twice = one answer
                     **({"score": impact[k]["score"], "dps_pct": impact[k]["dps_pct"], "ehp_pct": impact[k]["ehp_pct"]}
                        if k in impact else {})})
    good = {(r["type"], r["group"]) for r in rows if r.get("score", 0) > 1}
    p1 = [sum(1 for keys in tries if keys & good) / SIMS for tries in draws]
    return {"base": base["name"], "ilvl": ilvl, "bone": bone, "slot": slot, "options": rows, "limits": limits,
            "sides": [x for x in C.SIDES if any(x in st[0] for st in usable)],
            "cases": len(usable), "may_be_full": len(usable) < len(states), "unknown_lines": unknown,
            "good_count": len(good), "chance_good": span(p1),
            "chance_good_with_echoes": span([1 - (1 - x) ** 2 for x in p1]),
            "measured": bool(impact),
            "note": t("Options are drawn from the base's mods and its desecrated mods by poe2db weights; how often the "
                      "game offers desecrated-only mods is not published, they count like a typical mod.",
                      "Opcje losowane z modów bazy i jej modów desecrated według wag poe2db; jak często gra daje mody "
                      "tylko-desecrated, nie jest opublikowane, liczą się jak typowy mod.")}


def bones_for(kb, item_text: str) -> list[str]:
    item = parse(item_text)
    base = kb.base(base_type(item, kb) or "")
    kind = poe2db.bone_kind(base) if base else None
    return [f"{q} {poe2db.BONE[kind]}" for q in ("Preserved", "Ancient")] if kind else []
