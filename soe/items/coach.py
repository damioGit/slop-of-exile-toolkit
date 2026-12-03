"""Craft coach (the Forge's "Guide me from my item"): from the item the player holds to the item they want.

The player pastes an item (Ctrl+C or Ctrl+Alt+C in game) and picks the goal mods. We find what the item is (base,
item level, rarity, the augment pool it can roll, each mod with its tier and roll) and compare whole strategies from
that exact item, by Monte Carlo over the base's real mod pool (crafter._Pool / _Run):

- as it is (what the item already gives),
- budget: Regal + Exalted Orbs and stop (nothing on the item can be lost),
- until done without a fracture (Exalts steered by omens, junk taken off with Annulments, essences),
- protect and fracture, the way experienced crafters finish a lucky magic base: Perfect Regal, a desecrated mod
  left unrevealed (it holds a slot and cannot be fractured, so the Fracturing Orb picks among fewer mods),
  Fracturing Orb, then reveal and finish around the locked mod; with cheaper and dearer finishing tools,
- the same with Perfect Exalted Orbs for the last mods (top tiers).

Each strategy reports its chance to end with the whole goal, what it costs on average and in a bad case (p90), how
often it stops at fewer mods, and for the fracture the branches ("the orb locked X: then ..."). Divine Orb odds for
better rolls are reported apart: a Divine before the fracture, because the fractured mod is locked afterwards.
"""
from __future__ import annotations

import random
import re
import statistics
from collections import Counter, defaultdict

from soe.i18n import t
from soe.items.craft import _RANGE, affix_limits, identify, pool_by_group
from soe.items import crafter
from soe.items.crafter import (LOOP_CAP, MIN_REGAL, SIDES, _bone_for, _essence_index, _Pool, _price, _Run,
                               _usable_essences, _Want, craft_routes, resolve_wanted)
from soe.kb import poe2db

SEP = "--------"
_ADV_HEAD = re.compile(r'^\{\s*(Prefix|Suffix|Implicit|Unique|Desecrated|Fractured)?[^}]*\}$', re.I)
_TAGGED = re.compile(r"\s*\((fractured|desecrated|crafted|enchant|implicit|rune|augment|augmented)\)\s*$", re.I)
_ROLL = re.compile(r"(-?\d+(?:\.\d+)?)\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
_SKIP = re.compile(r"^(Item Class|Rarity|Item Level|Requires|Requirements|Level|Str|Dex|Int|Quality|Sockets|"
                   r"Evasion Rating|Energy Shield|Armour|Block chance|Spirit|Physical Damage|Elemental Damage|"
                   r"Critical Hit Chance|Attacks per Second|Reload Time|Note|Stack Size|Corrupted|Mirrored|"
                   r"Unidentified|Can roll)\b", re.I)


# ---------------------------------------------------------------- reading the pasted item

def _all_bases(kb) -> list[dict]:
    from soe.items.crafter import CRAFT_TYPES

    return [b for b in kb._rows("SELECT name, type FROM bases WHERE hidden = 0") if b["type"] in CRAFT_TYPES]


def parse_item_text(kb, text: str) -> dict:
    """Base, item level, rarity, augment and the explicit mod lines of an item copied from the game (Ctrl+C or the
    advanced Ctrl+Alt+C) or from PoB."""
    lines = [ln.rstrip() for ln in (text or "").replace("\r", "").split("\n")]
    blocks, cur = [], []
    for ln in lines:
        if ln.strip() == SEP:
            blocks.append(cur)
            cur = []
        elif ln.strip():
            cur.append(ln.strip())
    blocks.append(cur)
    head = blocks[0] if blocks else []
    rarity = next((ln.split(":", 1)[1].strip().lower() for ln in lines if ln.lower().startswith("rarity:")), "rare")
    item_class = next((ln.split(":", 1)[1].strip() for ln in lines if ln.lower().startswith("item class:")), None)
    m = re.search(r"^Item Level:\s*(\d+)", text or "", re.M)
    ilvl = int(m.group(1)) if m else 82
    names = [ln for ln in head if not re.match(r"^(Item Class|Rarity):", ln, re.I)]
    base = None
    bases = _all_bases(kb)
    for ln in names[::-1]:  # rare: the last name line is the base; magic: the base sits inside the name
        hits = [b for b in bases if b["name"].lower() in ln.lower()]
        if item_class:
            hits = [b for b in hits if b["type"].lower().startswith(item_class.lower().rstrip("s"))] or hits
        if hits:
            base = max(hits, key=lambda b: len(b["name"]))
            break
    augment = poe2db.augment_for_text(text or "")
    mods, hint = [], None
    # mods are in the blocks after "Item Level" (skip header, properties, requirements)
    after = False
    for blk in blocks[1:]:
        if any(ln.lower().startswith("item level:") for ln in blk):
            after = True
            continue
        if not after:
            continue
        for ln in blk:
            if _ADV_HEAD.match(ln):  # { Prefix Modifier "Kolr's" (Tier: 1) — Damage }
                low = ln.lower()
                hint = {"side": "Prefix" if "prefix" in low else "Suffix" if "suffix" in low else None,
                        "fractured": "fractured" in low, "desecrated": "desecrated" in low,
                        "implicit": "implicit" in low}
                continue
            if _SKIP.match(ln) or "(enchant)" in ln.lower() or "(rune)" in ln.lower() or "(implicit)" in ln.lower() \
                    or "(augment" in ln.lower() or (hint or {}).get("implicit"):
                hint = None
                continue
            raw = ln
            flags = {"fractured": False, "desecrated": False, "hidden": False}
            for tag in re.findall(r"\{(\w+)\}", ln):  # PoB style {fractured}
                if tag.lower() in flags:
                    flags[tag.lower()] = True
            ln = re.sub(r"\{[^}]*\}", "", ln).strip()
            tm = _TAGGED.search(ln)
            if tm:
                if tm.group(1).lower() in flags:
                    flags[tm.group(1).lower()] = True
                ln = _TAGGED.sub("", ln).strip()
            if hint:
                flags["fractured"] |= hint["fractured"]
                flags["desecrated"] |= hint["desecrated"]
            side = (hint or {}).get("side")
            if re.search(r"unrevealed", ln, re.I):
                flags.update(hidden=True, desecrated=True)
                side = side or ("Prefix" if "prefix" in ln.lower() else "Suffix" if "suffix" in ln.lower() else None)
            roll = None
            rm = _ROLL.search(ln)
            if rm:
                roll = {"value": float(rm.group(1)), "lo": float(rm.group(2)), "hi": float(rm.group(3))}
                ln = _ROLL.sub(lambda x: x.group(1), ln)
            mods.append({"raw": raw, "text": ln, "side_hint": side, "roll": roll, **flags})
            hint = None
    return {"base": base["name"] if base else None, "item_type": base["type"] if base else item_class,
            "item_level": ilvl, "rarity": rarity, "augment": augment, "mods": mods}


def _value(text: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(m.group(0)) if m else None


# ---------------------------------------------------------------- the item as the simulation sees it

def _entry(pool: _Pool, side: str, grp: str, level: int) -> dict | None:
    return next((e for e in pool.entries[side] if e["grp"] == grp and e["level"] == level), None)


def read_item(kb, text: str) -> dict:
    """parse_item_text + every mod matched to the base's pool (group, tier, roll range)."""
    item = parse_item_text(kb, text)
    if not item["base"]:
        raise ValueError(t("Cannot tell the base of this item: paste the whole item text (Ctrl+C in game).",
                           "Nie rozpoznaję bazy tego itemu: wklej cały tekst itemu (Ctrl+C w grze)."))
    groups = pool_by_group(kb, item["base"], item["item_level"], item["augment"])
    for m in item["mods"]:
        if m["hidden"]:
            m.update(type=m["side_hint"] or "Suffix", group=None, tier=None, level=0)
            continue
        ident = identify(m["text"], groups)
        if m["side_hint"]:
            ident = [i for i in ident if i[0] == m["side_hint"]] or ident
        if not ident:
            m.update(type=m["side_hint"], group=None, tier=None, level=None, unknown=True)
            continue
        atype, grp, tier = ident[0]
        tiers = groups[(atype, grp)]
        tm = tiers[max(tier, 1) - 1]
        rng = _RANGE.search(tm["text"])
        if not m["roll"] and rng:
            v = _value(m["text"])
            m["roll"] = {"value": v, "lo": float(rng.group(1)), "hi": float(rng.group(2))} if v is not None else None
        m.update(type=atype, group=grp, tier=tier, tiers=len(tiers), level=tm["level"] or 1,
                 tier_text=tm["text"], augment=tm.get("augment"))
    item["groups"] = groups
    return item


def _start_mods(item: dict, pool: _Pool) -> list:
    out = []
    for m in item["mods"]:
        if m["hidden"]:
            out.append({"type": m["type"], "grp": "(unrevealed)", "fam": "", "fams": frozenset(), "level": 0,
                        "adds_tags": [], "des": True, "hidden": True, "_tmp": True})
            continue
        if not m.get("group"):
            # a line we cannot place (corrupted, unique, a newer mod): it still takes a slot
            out.append({"type": m["type"] or "Suffix", "grp": "(unknown)", "fam": "?" + m["text"],
                        "fams": frozenset(["?" + m["text"]]), "level": 0, "adds_tags": [], "_tmp": True,
                        "des": m["desecrated"], "frac": m["fractured"]})
            continue
        e = _entry(pool, m["type"], m["group"], m["level"]) or {
            "type": m["type"], "grp": m["group"], "fam": m["group"], "fams": frozenset([m["group"]]),
            "level": m["level"], "adds_tags": []}
        out.append({**e, "_tmp": True, **({"frac": True} if m["fractured"] else {}),
                    **({"des": True} if m["desecrated"] else {})})
    return out


# ---------------------------------------------------------------- strategies

def _prep(r: _Run, regal: str):
    """A magic item becomes rare: Augmentation when a side is still empty, then a Regal Orb."""
    if r.rare:
        return
    c = r.counts()
    if len(r.mods) < 2:
        empty = next((s for s in SIDES if c[s] == 0), None)
        r.use("Orb of Augmentation")
        r.pool.add(r.rng, r.mods, empty)
    r.regal(regal)


def _hide_side(r: _Run) -> str | None:
    """Where the unrevealed desecrated mod goes: a side with room, the one that misses fewer wanted mods (the other
    side keeps its room for them); a tie goes to suffixes."""
    c = r.counts()
    miss = Counter(r.want.side[k] for k in r.want.missing(r.mods))
    room = [s for s in SIDES if r.open(s)]
    if not room:
        return None
    return min(room, key=lambda s: (miss[s] - (r.pool.limits[s] - c[s]), s != "Suffix"))


def _strategies(item_rare: bool, has_frac: bool, bone: str | None, perfect: list, n_mods: int) -> list:
    """(key, tier, name, about, fn(run), orbs)."""
    perf_names = [e["name"] for e in perfect]
    base_orbs = ["Orb of Augmentation", "Regal Orb", "Perfect Regal Orb"]
    out = [("as_is", "free", t("Keep it as it is", "Zostaw jak jest"),
            t("No currency: what the item already has.", "Bez walut: to, co item już ma."), lambda r: None, [])]

    def slam(r):
        _prep(r, "Regal Orb")
        while len(r.mods) < r.pool.slots:
            before = len(r.mods)
            r.exalt()
            if len(r.mods) == before:
                break
    out.append(("budget", "budget", t("Budget: Regal + Exalted Orbs, then stop", "Budżet: Regal + Exalted Orby i koniec"),
                t("Regal Orb (if magic), then plain Exalted Orbs into every open slot. Nothing on the item can be lost, "
                  "and nothing steers the new mods: a cheap gamble for the open slots.",
                  "Regal Orb (jeśli magic), potem zwykłe Exalted Orby w każdy wolny slot. Nic z itemu nie wypadnie, ale "
                  "nic też nie steruje nowymi modami: tani strzał w wolne sloty."), slam,
                base_orbs + ["Exalted Orb"]))

    def until(r, fixer="annul_omen", orb="Exalted Orb", regal="Regal Orb"):
        _prep(r, regal)
        r.until_done(fixer, perfect, LOOP_CAP, orb=orb)
    fin_orbs = ["Exalted Orb", "Omen of Sinistral Exaltation", "Omen of Dextral Exaltation", "Orb of Annulment",
                "Omen of Sinistral Annulment", "Omen of Dextral Annulment", "Omen of Light",
                "Omen of Sinistral Crystallisation", "Omen of Dextral Crystallisation"] + perf_names
    for fixer, label in (("annul_omen", t("Annulment + side omen", "Annulment + omen strony")), ("chaos", "Chaos Orb")):
        out.append((f"finish_{fixer}", "mid", t(f"Until done, no fracture, junk off with {label}",
                                                 f"Do skutku, bez Fracture, śmieci zdejmuje {label}"),
                t("Exalted Orbs steered by Sinistral/Dextral Exaltation omens to the side that still needs mods; junk "
                  f"comes off with {label}; a missing mod an essence guarantees comes from it. Risk: removing junk can "
                  "also take a mod you want, nothing is locked.",
                  "Exalted Orby sterowane omenami Sinistral/Dextral Exaltation na stronę, której brakuje modów; śmieci "
                  f"zdejmuje {label}; brakujący mod, który daje esencja, wchodzi z esencji. Ryzyko: zdejmowanie śmieci "
                  "może zabrać też chciany mod, nic nie jest zablokowane."),
                lambda r, fx=fixer: until(r, fx), base_orbs + fin_orbs + ["Chaos Orb"]))
    if has_frac:
        return out
    bone_orbs = [bone, "Omen of Sinistral Necromancy", "Omen of Dextral Necromancy", "Omen of Abyssal Echoes"] if bone else []

    def protect(r, fixer="annul_omen", orb="Exalted Orb"):
        _prep(r, "Perfect Regal Orb")
        if r.bone and len(r.mods) < 4:
            side = _hide_side(r)
            if side:
                r.desecrate_hidden(side)
        while len(r.mods) < 4:  # no bone (or no room): plain Exalts up to the 4 mods a fracture needs
            before = len(r.mods)
            r.exalt()
            if len(r.mods) == before:
                break
        f = r.fracture()
        key = r.want.key_of(f) if f else None
        r.events.append(("fracture", key or ("junk" if f else "none")))
        if not key:
            return  # the lock hit a mod you do not want: the base is bricked for this goal
        if fixer == "slam":  # budget: reveal, fill the open slots with plain Exalts, stop
            r.reveal()
            while len(r.mods) < r.pool.slots:
                before = len(r.mods)
                r.exalt()
                if len(r.mods) == before:
                    break
            return
        r.until_done(fixer, perfect, LOOP_CAP, orb=orb)
    fixers = [("annul_omen", t("Annulment + side omen", "Annulment + omen strony"),
               ["Orb of Annulment", "Omen of Sinistral Annulment", "Omen of Dextral Annulment"]),
              ("chaos", "Chaos Orb", ["Chaos Orb"]),
              ("erasure", t("Chaos + Sinistral/Dextral Erasure", "Chaos + Sinistral/Dextral Erasure"),
               ["Chaos Orb", "Omen of Sinistral Erasure", "Omen of Dextral Erasure"]),
              ("whittle", t("Chaos + Omen of Whittling", "Chaos + Omen of Whittling"), ["Chaos Orb", "Omen of Whittling"])]
    about = t("Perfect Regal Orb (mods of level 50+), then a desecration left UNREVEALED (Necromancy omen picks the "
              "side): it holds a slot and cannot be fractured, so the Fracturing Orb picks among the other mods. If the "
              "lock hits a mod you want, reveal the desecration (a wanted option, Abyssal Echoes for a reroll, a bad one "
              "off with Omen of Light + Annulment) and finish around the locked mod. If it hits junk, the base is "
              "bricked for this goal.",
              "Perfect Regal Orb (mody od poziomu 50), potem desecration BEZ odsłaniania (omen Necromancy wybiera "
              "stronę): zajmuje slot i nie da się go sfrakturować, więc Fracturing Orb losuje z pozostałych modów. "
              "Jeśli zablokuje chciany mod: odsłaniasz desecration (bierzesz chcianą opcję, Abyssal Echoes na "
              "przelosowanie, zły mod zdejmuje Omen of Light + Annulment) i kończysz wokół zablokowanego moda. Jeśli "
              "trafi śmieć, baza jest cegłą dla tego celu.")
    out.append(("fracture_slam", "budget", t("Budget+: protect and fracture, then Exalt the open slots and stop",
                                             "Budżet+: zabezpiecz i sfrakturuj, potem Exalty w wolne sloty i koniec"),
                t("The fracture part of the route below (Perfect Regal, an unrevealed desecration, Fracturing Orb), then "
                  "reveal and plain Exalted Orbs into the open slots. You pay mostly for the Fracturing Orb: one of your "
                  "best mods is locked for good, the rest is a cheap gamble you can improve later.",
                  "Część z Fracture z drogi niżej (Perfect Regal, desecration bez odsłaniania, Fracturing Orb), potem "
                  "odsłonięcie i zwykłe Exalted Orby w wolne sloty. Płacisz głównie za Fracturing Orb: jeden z Twoich "
                  "najlepszych modów jest zablokowany na stałe, reszta to tani strzał, który możesz poprawić później."),
                lambda r: protect(r, "slam"), base_orbs + bone_orbs + ["Fracturing Orb", "Exalted Orb"]))
    for fixer, label, orbs in fixers:
        out.append((f"fracture_{fixer}", "safe", t(f"Protect and fracture, finish with {label}",
                                                   f"Zabezpiecz i sfrakturuj, kończ przez {label}"),
                    about, lambda r, fx=fixer: protect(r, fx),
                    base_orbs + bone_orbs + ["Fracturing Orb"] + fin_orbs + orbs))
    out.append(("fracture_bis", "bis", t("BIS: protect and fracture, Perfect Exalted Orbs for the last mods",
                                         "BIS: zabezpiecz i sfrakturuj, Perfect Exalted na ostatnie mody"),
                t("Like the fracture route, but every added mod comes from a Perfect Exalted Orb (mods of level 50+ "
                  "only), so the new mods land in the top tiers more often. Finishing: Annulment + side omen.",
                  "Jak droga z Fracture, ale każdy dodany mod z Perfect Exalted Orb (tylko mody od poziomu 50), więc nowe "
                  "mody częściej lądują w top tierach. Wykańczanie: Annulment + omen strony."),
                lambda r: protect(r, "annul_omen", "Perfect Exalted Orb"),
                base_orbs + bone_orbs + ["Fracturing Orb", "Perfect Exalted Orb"] + fin_orbs + fixers[0][2]))
    return out


# ---------------------------------------------------------------- Divine Orb odds

def divine_odds(item: dict, want: _Want, pool: _Pool) -> list[dict]:
    """For wanted mods with a roll: chance that one Divine Orb gives the top value (and at least the current one)."""
    price = _price("Divine Orb") or 1
    out = []
    for m in item["mods"]:
        r = m.get("roll")
        if not r or not m.get("group") or m["fractured"]:
            continue
        e = _entry(pool, m["type"], m["group"], m["level"])
        if not e or not want.hit({**e, "_tmp": True}):
            continue
        lo, hi, v = r["lo"], r["hi"], r["value"]
        if hi <= lo:
            continue
        whole = lo == int(lo) and hi == int(hi)
        n = int(hi - lo + 1) if whole else None
        p_top = 1 / n if n else None
        p_keep = (hi - v + 1) / n if n else (hi - v) / (hi - lo)
        out.append({"text": m["text"], "value": v, "range": [lo, hi], "at_top": v >= hi,
                    "top_pct": round(p_top * 100, 1) if p_top else None,
                    "at_least_now_pct": round(p_keep * 100, 1),
                    "expected_divines_to_top": round(1 / p_top, 1) if p_top and v < hi else 0,
                    "expected_divine_cost": round(price / p_top, 1) if p_top and v < hi else 0})
    return out


# ---------------------------------------------------------------- the coach

def coach(kb, item_text: str, wanted: list[dict] | None = None, sims: int = 600, seed: int = 5,
          budget_divine: float | None = None) -> dict:
    """wanted: [{"group", "type", "min_level"}] as in craft_routes; None = keep the item's current mods."""
    item = read_item(kb, item_text)
    groups = item.pop("groups")
    base = kb.base(item["base"])
    ilvl, augment = item["item_level"], item["augment"]
    readout = {k: v for k, v in item.items() if k != "mods"}
    readout["mods"] = [{k: m.get(k) for k in ("text", "type", "group", "tier", "tiers", "level", "roll", "fractured",
                                               "desecrated", "hidden", "unknown", "augment")} for m in item["mods"]]
    if wanted is None:
        wanted = [{"group": m["group"], "type": m["type"], "min_level": m["level"]}
                  for m in item["mods"] if m.get("group")]
    if not wanted:
        return {"item": readout, "possible": False, "problems": [t("Pick the goal mods.", "Wybierz mody celu.")],
                "strategies": []}
    if item["rarity"] == "normal" or not item["mods"]:
        r = craft_routes(kb, item["base"], ilvl, wanted, augment=augment)
        return {"item": readout, "mode": "routes", **r}
    ess_by_fam = _essence_index(kb, base, ilvl)
    problems, resolved = resolve_wanted(groups, ess_by_fam, wanted, ilvl, base)
    if problems:
        return {"item": readout, "possible": False, "problems": problems, "strategies": []}
    data = poe2db.for_base(base)
    pool = _Pool(groups, set(base.get("tags") or []), data, ilvl, affix_limits(base))
    want = _Want(resolved)
    _, perfect = _usable_essences(want, ess_by_fam)
    bone = _bone_for(base, wanted, ilvl) if data else None
    start = _start_mods(item, pool)
    rare = item["rarity"] == "rare"
    for m, src in zip(readout["mods"], start):
        m["wanted"] = bool(want.key_of(src))
    k = len(want.min)
    has_frac = any(m.get("frac") for m in start)
    defs = _strategies(rare, has_frac, bone, perfect, len(start))
    out = []
    for i, (key, tier, name, about, fn, orbs) in enumerate(defs):
        prices = {o: _price(o) for o in dict.fromkeys(orbs)}
        rng = random.Random(seed + i)
        n = 1 if key == "as_is" else sims
        hist, used, spends = Counter(), Counter(), []
        ladder_cost, ladder_hit = Counter(), Counter()
        branch = defaultdict(lambda: {"n": 0, "ok": 0, "spent": 0.0, "hits": 0})
        for _ in range(n):
            r = _Run(pool, want, rng, prices, bone=bone)
            r.mods = [dict(m) for m in start]
            r.rare = rare
            r.events = []
            fn(r)
            r.mark()
            h = want.hits(r.mods)
            hist[h] += 1
            used.update(r.used)
            spends.append(r.spent)
            for j in range(1, k + 1):
                ladder_cost[j] += r.reached.get(j, r.spent)
                ladder_hit[j] += j in r.reached
            for ev, label in r.events:
                b = branch[label]
                b["n"] += 1
                b["ok"] += h == k
                b["hits"] += h
                b["spent"] += r.spent
        p = hist[k] / n
        steps, known = [], True
        for orb in dict.fromkeys(orbs):
            avg = used[orb] / n
            if avg <= 0:
                continue
            if prices[orb] is None:
                known = False
            steps.append({"orb": orb, "avg_count": round(avg, 2), "price_divine": prices[orb]})
        spends.sort()
        avg_spent = statistics.fmean(spends) if spends else 0
        res = {"key": key, "tier": tier, "name": name, "about": about, "steps": steps,
               "chance_pct": round(p * 100, 1), "avg_divine": round(avg_spent, 2),
               "p90_divine": round(spends[int(len(spends) * 0.9) - 1], 2) if len(spends) > 1 else round(avg_spent, 2),
               "divine_per_success": round(avg_spent / p, 2) if p else None, "cost_complete": known,
               "at_least_pct": {j: round(sum(v for hh, v in hist.items() if hh >= j) / n * 100, 1)
                                for j in range(1, k + 1)},
               "ladder": {j: {"pct": round(ladder_hit[j] / n * 100, 1),
                              "avg_divine": round(ladder_cost[j] / ladder_hit[j], 2) if ladder_hit[j] else None}
                          for j in range(1, k + 1)}}
        if branch:
            res["branches"] = [{"when": label, "pct": round(b["n"] / n * 100, 1),
                                "then_chance_pct": round(b["ok"] / b["n"] * 100, 1),
                                "then_avg_hits": round(b["hits"] / b["n"], 1),
                                "then_avg_divine": round(b["spent"] / b["n"], 2)}
                               for label, b in sorted(branch.items(), key=lambda x: -x[1]["n"])]
        out.append(res)
    # fracture routes: keep the finishing tool that is best per success, show the others as alternatives
    for fam in ("finish_", "fracture_"):
        fr = [r for r in out if r["key"].startswith(fam) and r["key"] not in ("fracture_bis", "fracture_slam")]
        if len(fr) < 2:
            continue
        best = min(fr, key=lambda r: (r["divine_per_success"] is None, r["divine_per_success"] or 0))
        best["alternatives"] = [{"name": r["name"], "chance_pct": r["chance_pct"], "avg_divine": r["avg_divine"],
                                 "divine_per_success": r["divine_per_success"]} for r in fr if r is not best]
        out = [r for r in out if r not in fr or r is best]
    order = {"free": 0, "budget": 1, "mid": 2, "safe": 3, "bis": 4}
    out.sort(key=lambda r: (order.get(r["tier"], 9), r["avg_divine"]))
    labels = {w["key"]: _goal_text(groups, w) for w in resolved}
    for r in out:
        for b in r.get("branches", []):
            b["label"] = labels.get(b["when"]) or (t("a mod you do not want: brick for this goal",
                                                     "mod, którego nie chcesz: cegła dla tego celu")
                                                   if b["when"] == "junk" else t("no fracture", "bez fracture"))
    if want.hits(start) < k:  # "keep it as it is" says nothing while the goal is not met yet
        out = [r for r in out if r["key"] != "as_is"]
    rec = _recommend(out, budget_divine)
    if rec:
        rec["recommended"] = True
    have = want.hits(start)
    realistic = []
    for j in range(have + 1, k + 1):  # the cheapest way to j of the k goal mods (per success: bricks included)
        opts = [(r["ladder"][j]["avg_divine"], r["name"]) for r in out
                if r["ladder"][j]["avg_divine"] is not None and r["ladder"][j]["pct"] > 0]
        if opts:
            c, nm = min(opts)
            realistic.append({"hits": j, "of": k, "divine": c, "strategy": nm})
    divs = divine_odds(item, want, pool)
    notes = [t("Odds: a simulation on poe2db spawn weights from your exact item. Costs: poe.ninja prices; 'avg' is the "
               "whole craft, 'per success' = avg / chance (what the goal costs when a brick means buying another such "
               "base).",
               "Szanse: symulacja na wagach spawnu z poe2db od Twojego dokładnego itemu. Koszty: ceny z poe.ninja; "
               "'średnio' to cały craft, 'na sukces' = średnio / szansa (ile kosztuje cel, gdy cegła oznacza zakup "
               "kolejnej takiej bazy).")]
    if augment:
        notes.append(t(f"{augment}: its mods join the pool. ", f"{augment}: jego mody dochodzą do puli. ")
                     + poe2db.augment_weight_note())
    if bone:
        notes.append(t("Desecration: poe2db does not say how often the revealed options are the base's normal mods; a "
                       "desecration-only mod counts like a typical mod of that side.",
                       "Desecration: poe2db nie podaje, jak często odsłonięte opcje to zwykłe mody bazy; mod tylko z "
                       "desecration liczę jak typowy mod tej strony."))
    if divs and any(not d["at_top"] for d in divs) and not has_frac:
        notes.append(t("Divine Orb before the Fracturing Orb: after the fracture the locked mod keeps its roll.",
                       "Divine Orb przed Fracturing Orb: po fracture zablokowany mod zostaje z tym rollem."))
    if augment:
        notes.append(t("Astrid's Creativity (an augment, any equipment) allows 1 more crafted modifier and can be "
                       "replaced later; the simulation does not count crafted modifiers.",
                       "Astrid's Creativity (augment, dowolny ekwipunek) pozwala na 1 dodatkowy crafted mod i da się go "
                       "później podmienić; symulacja nie liczy modów crafted."))
    unknown = [m["text"] for m in item["mods"] if m.get("unknown")]
    if unknown:
        notes.append(t("Lines I could not match to this base's pool (they still take a slot): ",
                       "Linie, których nie dopasowałem do puli tej bazy (i tak zajmują slot): ") + "; ".join(unknown))
    return {"item": readout, "mode": "coach", "possible": True, "goal": [
                {"group": w["group"], "type": w["type"], "min_level": w["min_level"], "text": labels[w["key"]]}
                for w in resolved],
            "have": have, "of": k, "bone": bone, "strategies": out, "divine": divs, "realistic": realistic,
            "budget_divine": budget_divine,
            "price_divine": {o: _price(o) for o in ("Divine Orb", "Fracturing Orb", "Perfect Regal Orb")},
            "prices": crafter.used_prices(out, ["Divine Orb"]),
            "notes": notes}


def _goal_text(groups, w) -> str:
    tiers = groups.get((w["type"], w["group"])) or []
    ok = [x for x in tiers if (x["level"] or 1) >= w["min_level"]]
    return (ok[-1] if ok else tiers[0])["text"] if tiers else w["group"]


def _recommend(out: list, budget: float | None) -> dict | None:
    """Within the budget (average spend), the best chance; without one, the cheapest per success among routes that
    reach the goal at least as often as the cheapest one does."""
    live = [r for r in out if r["key"] != "as_is" and r["chance_pct"] > 0]
    if not live:
        return None
    if budget is not None:
        fit = [r for r in live if r["avg_divine"] <= budget]
        if fit:
            return max(fit, key=lambda r: (r["chance_pct"], -r["avg_divine"]))
        return min(live, key=lambda r: r["avg_divine"])
    priced = [r for r in live if r["divine_per_success"] is not None]
    return min(priced, key=lambda r: r["divine_per_success"]) if priced else None
