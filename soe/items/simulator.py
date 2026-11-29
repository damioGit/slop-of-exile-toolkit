"""Interactive crafting simulator: one item, currency applied step by step, history and undo.

It uses the Forge's mod pool (poe2db spawn weights, mod families, essences, desecrated mods) and the same PoE2 rules
(see soe.items.crafter). On top of the dice it answers "what next?": for every currency that can be used on the item
now, a quick Monte Carlo of that one step says how often it adds a wanted mod, how often it takes one away, and what
it costs, so the player sees which click moves the item forward.

Not modelled: mod values (rolls inside a tier), Divine Orbs, quality, sockets, Vaal Orbs, catalysts.
"""
from __future__ import annotations

import copy
import random
import uuid
from collections import Counter

from soe.i18n import t
from soe.items import crafter as C
from soe.items.craft import family, pool_by_group
from soe.kb import poe2db

SIDES = C.SIDES
MAX_MAGIC = 1   # per side
MAX_RARE = 3
TRANSMUTE_MIN = {"Orb of Transmutation": 0, "Greater Orb of Transmutation": 44, "Perfect Orb of Transmutation": 70}
AUGMENT_MIN = {"Orb of Augmentation": 0, "Greater Orb of Augmentation": 44, "Perfect Orb of Augmentation": 70}
REGAL_MIN = {"Regal Orb": 0, "Greater Regal Orb": 35, "Perfect Regal Orb": 50}
_SESSIONS: dict[str, "Sim"] = {}
MAX_SESSIONS = 20


class SimPool(C._Pool):
    """The Forge's pool with the text, affix name and tier of every entry (for showing the item)."""

    def __init__(self, groups, base_tags, data, ilvl):
        super().__init__(groups, base_tags, data, ilvl)
        idx = {s: 0 for s in SIDES}
        for (atype, grp), tiers in groups.items():
            for i, m in enumerate(tiers, 1):
                e = self.entries[atype][idx[atype]]
                idx[atype] += 1
                e.update(text=m["text"], name=m.get("affix") or "", tier=i)
        for s in SIDES:
            des = [d for d in (data or {}).get("desecrated", []) if d["type"] == s and d["level"] <= ilvl and d["fams"]]
            for e, d in zip(self.des[s], des):
                e.update(text=d["text"], name=d.get("name") or "", tier=1)


def _view_mod(m: dict, want=None) -> dict:
    return {"type": m["type"], "text": m.get("text") or m["grp"], "name": m.get("name"), "tier": m.get("tier"),
            "level": m["level"], "group": m["grp"], "desecrated": bool(m.get("des")), "fractured": bool(m.get("frac")),
            "unrevealed": bool(m.get("hidden")), "wanted": bool(want and want.hit(m))}


class Sim:
    def __init__(self, kb, base_name: str, ilvl: int):
        base = kb.base(base_name)
        if not base:
            raise ValueError(f"unknown base {base_name!r}")
        self.kb, self.base, self.ilvl = kb, base, int(ilvl)
        self.id = uuid.uuid4().hex[:10]
        groups = pool_by_group(kb, base["name"], self.ilvl)
        data = poe2db.for_base(base)
        self.pool = SimPool(groups, set(base.get("tags") or []), data, self.ilvl)
        self.groups = groups
        self.ess = C._essence_index(kb, base, self.ilvl)
        kind = poe2db.bone_kind(base)
        self.bones = [f"{q} {poe2db.BONE[kind]}" for q in ("Preserved", "Ancient")] if kind else []
        self.mins = {**TRANSMUTE_MIN, **AUGMENT_MIN, **REGAL_MIN, **C.MIN_LEVEL, **C.BONE_MIN}
        try:
            from soe.kb.craft_rules import min_levels
            self.mins.update(min_levels())
        except Exception:
            pass
        self.rng = random.Random()
        self.rarity = "Normal"
        self.mods: list[dict] = []
        self.history: list[dict] = []
        self.spent: Counter = Counter()
        self.reveal: dict | None = None   # pending desecration choice: {"options": [...], "echoes": bool}
        self.want = None
        self.wanted: list[dict] = []

    # ---- state -------------------------------------------------------------------------------------------
    def _snap(self) -> dict:
        return {"rarity": self.rarity, "mods": copy.copy(self.mods), "spent": Counter(self.spent),
                "reveal": copy.deepcopy(self.reveal)}

    def _restore(self, s: dict) -> None:
        self.rarity, self.mods, self.spent, self.reveal = s["rarity"], s["mods"], s["spent"], s["reveal"]

    def counts(self) -> Counter:
        return Counter(m["type"] for m in self.mods)

    def cap(self) -> int:
        return MAX_MAGIC if self.rarity == "Magic" else MAX_RARE

    def open_sides(self) -> list[str]:
        c = self.counts()
        return [s for s in SIDES if c[s] < self.cap()]

    def _add(self, min_level: int = 0, side: str | None = None) -> dict | None:
        sides = [s for s in self.open_sides() if side is None or s == side]
        if not sides:
            return None
        e = self.pool.pick(self.rng, self.mods, sides, min_level)
        if e:
            self.mods.append(e)
        return e

    def _remove(self, cands: list[dict]) -> dict | None:
        cands = [m for m in cands if not m.get("frac")]
        if not cands:
            return None
        m = self.rng.choice(cands)
        self.mods.remove(m)
        return m

    # ---- actions -----------------------------------------------------------------------------------------
    def actions(self) -> list[dict]:
        """What can be used on the item now (name, kind, omens that apply)."""
        r, c, n = self.rarity, self.counts(), len(self.mods)
        out = []
        if self.reveal:
            return out
        if r == "Normal":
            out += [{"id": k, "kind": "transmute"} for k in TRANSMUTE_MIN]
            out.append({"id": "Orb of Alchemy", "kind": "alchemy"})
        elif r == "Magic":
            if n < 2:
                out += [{"id": k, "kind": "augment"} for k in AUGMENT_MIN]
            out += [{"id": k, "kind": "regal"} for k in REGAL_MIN]
            out += [{"id": e, "kind": "essence", "mod": t_} for e, t_ in self._essences(perfect=False)]
            out.append({"id": "Orb of Annulment", "kind": "annul"})
        elif r == "Rare":
            if n < 6:
                out += [{"id": k, "kind": "exalt", "omens": ["Omen of Sinistral Exaltation", "Omen of Dextral Exaltation"]}
                        for k in ("Exalted Orb", "Greater Exalted Orb", "Perfect Exalted Orb")]
            if n:
                out.append({"id": "Chaos Orb", "kind": "chaos"})
                out.append({"id": "Orb of Annulment", "kind": "annul",
                            "omens": ["Omen of Sinistral Annulment", "Omen of Dextral Annulment"] +
                                     (["Omen of Light"] if any(m.get("des") for m in self.mods) else [])})
            if n >= 4 and not any(m.get("frac") for m in self.mods):
                out.append({"id": "Fracturing Orb", "kind": "fracture"})
            out += [{"id": e, "kind": "perfect_essence", "mod": t_,
                     "omens": ["Omen of Sinistral Crystallisation", "Omen of Dextral Crystallisation"]}
                    for e, t_ in self._essences(perfect=True)]
            if n < 6 and not any(m.get("des") for m in self.mods):
                out += [{"id": b, "kind": "bone", "omens": ["Omen of Sinistral Necromancy", "Omen of Dextral Necromancy",
                                                            C.ECHOES]} for b in self.bones]
        return out

    def _essences(self, perfect: bool) -> list[tuple[str, str]]:
        seen = {}
        for rows in self.ess.values():
            for e in rows:
                if e["perfect"] == perfect:
                    seen.setdefault(e["name"], e["mod_text"])
        return sorted(seen.items())

    def _ess(self, name: str) -> dict:
        for rows in self.ess.values():
            for e in rows:
                if e["name"] == name:
                    return e
        raise ValueError(f"{name} does not apply to this base")

    def act(self, action: str, omens: list[str] | None = None, record: bool = True) -> dict:
        """Use one currency. Returns {"ok", "note"}; on success the step goes into the history."""
        omens = list(omens or [])
        allowed = {a["id"]: a for a in self.actions()}
        if action not in allowed:
            raise ValueError(t(f"{action} cannot be used on this item now.", f"{action} nie da się teraz użyć na tym itemie."))
        a = allowed[action]
        bad = [o for o in omens if o not in a.get("omens", [])]
        if bad:
            raise ValueError(t(f"{', '.join(bad)} does not work with {action}.", f"{', '.join(bad)} nie działa z {action}."))
        before = self._snap()
        note = self._apply(a, omens)
        self.spent[action] += 1
        for o in omens:
            self.spent[o] += 1
        if record:
            self.history.append({"action": action, "omens": omens, "note": note, "before": before})
        return {"ok": True, "note": note}

    def _side_of(self, omens: list[str]) -> str | None:
        for o in omens:
            if "Sinistral" in o:
                return "Prefix"
            if "Dextral" in o:
                return "Suffix"
        return None

    def _apply(self, a: dict, omens: list[str]) -> str:
        k, name, side = a["kind"], a["id"], self._side_of(omens)
        mn = self.mins.get(name, 0)
        if k == "transmute":
            self.rarity = "Magic"
            m = self._add(mn)
            return t(f"Magic with {m['text']}" if m else "Magic", f"Magiczny z {m['text']}" if m else "Magiczny")
        if k == "augment":
            m = self._add(mn)
            return t(f"Added {m['text']}", f"Dodano {m['text']}") if m else t("Nothing could be added", "Nic nie dało się dodać")
        if k == "regal":
            self.rarity = "Rare"
            m = self._add(mn)
            return t(f"Rare, added {m['text']}", f"Rzadki, dodano {m['text']}") if m else t("Rare", "Rzadki")
        if k == "alchemy":
            self.rarity = "Rare"
            for _ in range(4):
                self._add()
            return t("Rare with 4 mods", "Rzadki z 4 modami")
        if k == "essence":
            # Lesser / normal / Greater Essence: a magic item becomes rare, keeps its mods and gets the essence's mod
            e = self._ess(name)
            em = self._ess_mod(e)
            if any(em["fams"] & m["fams"] for m in self.mods):
                raise ValueError(t("The item already has a mod of that family.", "Item ma już mod z tej rodziny."))
            self.rarity = "Rare"
            self.mods.append(em)
            return t(f"Rare with {e['mod_text']}", f"Rzadki z {e['mod_text']}")
        if k == "exalt":
            m = self._add(mn, side)
            return t(f"Added {m['text']}", f"Dodano {m['text']}") if m else t("Nothing could be added", "Nic nie dało się dodać")
        if k == "chaos":
            gone = self._remove(self.mods)
            m = self._add()
            return t(f"Removed {gone['text'] if gone else '-'}, added {m['text'] if m else '-'}",
                     f"Usunięto {gone['text'] if gone else '-'}, dodano {m['text'] if m else '-'}")
        if k == "annul":
            if "Omen of Light" in omens:
                cands = [m for m in self.mods if m.get("des")]
            else:
                cands = [m for m in self.mods if side is None or m["type"] == side]
            gone = self._remove(cands)
            return t(f"Removed {gone['text']}", f"Usunięto {gone['text']}") if gone else t("Nothing to remove", "Nie ma czego usunąć")
        if k == "fracture":
            m = self.rng.choice(self.mods)
            m = {**m, "frac": True}
            self.mods = [m if x["grp"] == m["grp"] and x["type"] == m["type"] else x for x in self.mods]
            return t(f"Fractured {m['text']}", f"Utrwalono {m['text']}")
        if k == "perfect_essence":
            e = self._ess(name)
            em = self._ess_mod(e)
            if any(em["fams"] & m["fams"] for m in self.mods):
                raise ValueError(t("The item already has a mod of that family.", "Item ma już mod z tej rodziny."))
            cands = [m for m in self.mods if side is None or m["type"] == side]
            if self.counts()[em["type"]] >= 3:
                cands = [m for m in cands if m["type"] == em["type"]]
            gone = self._remove(cands)
            if self.counts()[em["type"]] >= 3:
                if gone:
                    self.mods.append(gone)
                raise ValueError(t("Its side is full and nothing there can go.", "Jego strona jest pełna i nic stamtąd nie może zejść."))
            self.mods.append(em)
            return t(f"Removed {gone['text'] if gone else '-'}, added {e['mod_text']}",
                     f"Usunięto {gone['text'] if gone else '-'}, dodano {e['mod_text']}")
        if k == "bone":
            sides = [s for s in self.open_sides() if side is None or s == side]
            if not sides:
                raise ValueError(t("No room on that side.", "Brak miejsca po tej stronie."))
            s = self.rng.choice(sides) if side is None else side
            self.reveal = {"side": s, "min": mn, "echoes": C.ECHOES in omens, "options": self._options(s, mn)}
            return t("Desecrated: pick one of the revealed mods", "Zbezczeszczono: wybierz jeden z odkrytych modów")
        raise ValueError(f"unknown action {name}")

    def _ess_mod(self, e: dict) -> dict:
        m = C._ess_mod(e)
        m.update(text=e["mod_text"], name=e["name"], tier=None)
        return m

    def _options(self, side: str, mn: int) -> list[dict]:
        opts = []
        for _ in range(C.REVEAL_OPTIONS):
            o = self.pool.pick(self.rng, self.mods, [side], mn, reveal=True, avoid=opts)
            if o:
                opts.append(o)
        return opts

    def choose(self, index: int | None = None, reroll: bool = False) -> dict:
        """The Well of Souls: take option `index`, or reroll once (Omen of Abyssal Echoes)."""
        if not self.reveal:
            raise ValueError(t("Nothing to reveal.", "Nie ma nic do odkrycia."))
        before = self._snap()
        if reroll:
            if not self.reveal["echoes"]:
                raise ValueError(t("Rerolling needs an Omen of Abyssal Echoes.", "Ponowne losowanie wymaga Omen of Abyssal Echoes."))
            self.reveal["echoes"] = False
            self.reveal["options"] = self._options(self.reveal["side"], self.reveal["min"])
            self.history.append({"action": t("Reroll the options", "Losuj opcje ponownie"), "omens": [], "note": "",
                                 "before": before})
            return {"ok": True}
        opts = self.reveal["options"]
        if index is None or not 0 <= index < len(opts):
            raise ValueError("pick an option")
        chosen = {**opts[index], "des": True}
        self.mods.append(chosen)
        self.reveal = None
        self.history.append({"action": t("Reveal", "Odkryj"), "omens": [], "before": before,
                             "note": t(f"Took {chosen['text']}", f"Wybrano {chosen['text']}")})
        return {"ok": True}

    def undo(self) -> None:
        if self.history:
            self._restore(self.history.pop()["before"])

    def reset(self) -> None:
        self.rarity, self.mods, self.history, self.spent, self.reveal = "Normal", [], [], Counter(), None

    # ---- what next -----------------------------------------------------------------------------------------
    def set_wanted(self, wanted: list[dict]) -> None:
        """wanted: [{"group", "type", "min_level"}] as in the Forge."""
        rows = []
        for w in wanted:
            tiers = self.groups.get((w["type"], w["group"])) or []
            if tiers:
                fams = frozenset(tiers[0]["fams"])
            else:
                hit = [e for r in self.ess.values() for e in r if e["grp"] == w["group"] and e["affix"] == w["type"]]
                fams = frozenset(hit[0]["fams"]) if hit else frozenset([family(w["group"])])
            rows.append({"key": C.fkey(fams), "fams": fams, "type": w["type"], "min_level": int(w.get("min_level") or 0),
                         "group": w["group"]})
        self.wanted = wanted
        self.want = C._Want(rows) if rows else None

    def advice(self, sims: int = 300) -> list[dict]:
        """For each usable currency (with the side omen when it helps): chance to add a wanted mod, chance to
        lose one, expected wanted mods after the step, and its price."""
        if not self.want or self.reveal:
            return []
        have = self.want.hits(self.mods)
        out = []
        trials = []
        for a in self.actions():
            trials.append((a, []))
            for o in a.get("omens", []):
                if o in (C.ECHOES, "Omen of Light"):
                    continue
                trials.append((a, [o]))
        seed = self.rng.random()
        for a, omens in trials:
            gain = lose = 0
            total = 0.0
            ok = 0
            for i in range(sims):
                sim = self._clone(seed + i)
                try:
                    sim._apply(a, omens)
                except ValueError:
                    break
                if sim.reveal:  # desecration: the best of the revealed options
                    opts = sim.reveal["options"]
                    pick = next((o for o in opts if self.want.hit(o)), opts[0] if opts else None)
                    if pick:
                        sim.mods.append({**pick, "des": True})
                    sim.reveal = None
                h = self.want.hits(sim.mods)
                gain += h > have
                lose += h < have
                total += h
                ok += 1
            if not ok:
                continue
            price = sum(p for p in (C._price(x) for x in [a["id"], *omens]) if p) or None
            out.append({"action": a["id"], "omens": omens, "gain_pct": round(gain / ok * 100, 1),
                        "lose_pct": round(lose / ok * 100, 1), "expected": round(total / ok, 2), "have": have,
                        "of": len(self.want.min), "price_divine": round(price, 4) if price else None})
        # best first: chance to move forward minus the risk, per divine when priced
        out.sort(key=lambda r: (r["gain_pct"] - r["lose_pct"] * 1.5, -(r["price_divine"] or 0)), reverse=True)
        return out[:12]

    def _clone(self, seed: float) -> "Sim":
        c = copy.copy(self)
        c.rng = random.Random(seed)
        c.mods = list(self.mods)
        c.reveal = None
        c.history = []
        c.spent = Counter()
        return c

    # ---- view --------------------------------------------------------------------------------------------
    def view(self, advice: bool = True) -> dict:
        cost = 0.0
        unknown = []
        for name, n in self.spent.items():
            p = C._price(name)
            if p is None:
                unknown.append(name)
            else:
                cost += p * n
        order = {"Prefix": 0, "Suffix": 1}
        mods = sorted(self.mods, key=lambda m: (order[m["type"]], -(m["level"] or 0)))
        return {"id": self.id, "base": self.base["name"], "type": self.base["type"], "ilvl": self.ilvl,
                "rarity": self.rarity, "mods": [_view_mod(m, self.want) for m in mods],
                "open": {s: self.cap() - self.counts()[s] for s in SIDES},
                "actions": self.actions(),
                "reveal": {"side": self.reveal["side"], "can_reroll": self.reveal["echoes"],
                           "options": [_view_mod(o, self.want) for o in self.reveal["options"]]} if self.reveal else None,
                "history": [{"action": h["action"], "omens": h["omens"], "note": h["note"]} for h in self.history],
                "spent": dict(self.spent), "cost_divine": round(cost, 3), "unpriced": unknown,
                "wanted": self.wanted, "have": self.want.hits(self.mods) if self.want else None,
                "advice": self.advice() if advice else []}


# ---- sessions ----------------------------------------------------------------------------------------------
def new(kb, base: str, ilvl: int) -> Sim:
    s = Sim(kb, base, ilvl)
    _SESSIONS[s.id] = s
    while len(_SESSIONS) > MAX_SESSIONS:
        _SESSIONS.pop(next(iter(_SESSIONS)))
    return s


def get(sid: str) -> Sim:
    s = _SESSIONS.get(sid)
    if not s:
        raise KeyError(sid)
    return s
