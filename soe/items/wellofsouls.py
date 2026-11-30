"""Well of Souls helper: what a bone can reveal on this item, how often, and what each option is worth to the build.

Desecration (soe.items.crafter docstring has the rules): a bone adds an unrevealed mod to a rare with room; at the
Well of Souls you see three options and keep one. Options come from the base's mods and its desecrated-only mods
(Ancient bones: mods of level 40+), never a family the item already has. Necromancy omens pick the side, Abyssal
Echoes rerolls the three options once.

For each mod group that can show up: the chance it is among the three options (Monte Carlo over the poe2db
weights), and the gain in PoB when the item gets it (middle of its best reachable tier) in its slot. On top: the
chance that at least one of the options is worth having, with and without Abyssal Echoes.
"""
from __future__ import annotations

import random
import re
from collections import Counter

from soe.i18n import t
from soe.items import crafter as C
from soe.items.parse import base_type, parse, pob_text, slots_for
from soe.items.simulator import SimPool
from soe.items.craft import pool_by_group
from soe.kb import poe2db

SIMS = 3000
_NUMS = re.compile(r"\((-?\d+(?:\.\d+)?)[-–](-?\d+(?:\.\d+)?)\)")


def _mid(text: str) -> str:
    """'+(10-15) to X' -> '+12 to X' (PoB reads a fixed roll)."""
    def f(m):
        a, b = float(m.group(1)), float(m.group(2))
        v = (a + b) / 2
        return str(int(round(v))) if a.is_integer() and b.is_integer() else f"{v:.2f}"
    return _NUMS.sub(f, text)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[+-]?\(?-?\d+(?:\.\d+)?(?:[-–]-?\d+(?:\.\d+)?)?\)?", "#", text)).strip().lower()


def analyse(kb, item_text: str, bone: str, side: str | None = None, session=None) -> dict:
    item = parse(item_text)
    if item["rarity"] != "Rare":
        raise ValueError(t("Bones work on rare items.", "Kości działają na rzadkich itemach."))
    bname = base_type(item, kb)
    base = kb.base(bname or "")
    if not base:
        raise ValueError(t(f"Unknown base {bname}.", f"Nieznana baza {bname}."))
    ilvl = int(item.get("ilvl") or 82)
    groups = pool_by_group(kb, base["name"], ilvl)
    data = poe2db.for_base(base)
    pool = SimPool(groups, set(base.get("tags") or []), data, ilvl)
    # the item's mods as pool entries (by text), so their families are excluded like in game
    explicit = [m for m in item["mods"] if m["source"] in ("explicit", "fractured", "desecrated", "crafted")]
    by_text = {}
    for s_ in C.SIDES:
        for e in pool.entries[s_] + pool.des[s_]:
            by_text.setdefault(_norm(e.get("text") or ""), e)
    have = [by_text[_norm(m["text"])] for m in explicit if _norm(m["text"]) in by_text]
    counts = Counter(e["type"] for e in have)
    if len(explicit) >= 6:
        raise ValueError(t("The item has no room for another mod.", "Item nie ma miejsca na kolejny mod."))
    if any(m["source"] == "desecrated" for m in explicit):
        raise ValueError(t("The item already has a desecrated mod (one per item).",
                           "Item ma już mod desecrated (jeden na item)."))
    sides = [s_ for s_ in C.SIDES if counts[s_] < 3 and (side is None or s_ == side)]
    if not sides:
        raise ValueError(t("No room on that side.", "Brak miejsca po tej stronie."))
    min_lvl = C.BONE_MIN.get(bone, 0)
    rng = random.Random(5)
    seen = Counter()      # group -> times among the 3 options
    rolls = []            # the 3 options of each try (groups)
    for _ in range(SIMS):
        s_ = rng.choice(sides)  # without a Necromancy omen the side is random among the open ones
        opts = []
        for _ in range(C.REVEAL_OPTIONS):
            o = pool.pick(rng, have, [s_], min_lvl, reveal=True, avoid=opts)
            if o:
                opts.append(o)
        keys = {(o["type"], o["grp"]) for o in opts}
        rolls.append(keys)
        for k in keys:
            seen[k] += 1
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
    rows = []
    for k, n in seen.most_common():
        e = best.get(k)
        rows.append({"type": k[0], "group": k[1], "text": (e or {}).get("text") or k[1],
                     "desecrated_only": bool(e and e.get("desecrated_only")), "chance_pct": round(n / SIMS * 100, 1),
                     **({"score": impact[k]["score"], "dps_pct": impact[k]["dps_pct"], "ehp_pct": impact[k]["ehp_pct"]}
                        if k in impact else {})})
    good = {(r["type"], r["group"]) for r in rows if r.get("score", 0) > 1}
    p1 = sum(1 for keys in rolls if keys & good) / SIMS if good else 0.0
    return {"base": base["name"], "ilvl": ilvl, "bone": bone, "sides": sides, "slot": slot, "options": rows,
            "good_count": len(good), "chance_good_pct": round(p1 * 100, 1),
            "chance_good_with_echoes_pct": round((1 - (1 - p1) ** 2) * 100, 1),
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
