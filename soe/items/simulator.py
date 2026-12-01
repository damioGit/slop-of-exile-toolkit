"""Interactive crafting simulator: one item, currency applied step by step, history and undo.

It uses the Forge's mod pool (poe2db spawn weights, mod families, essences, desecrated mods) and the same PoE2 rules
(see soe.items.crafter). On top of the dice it answers "what next?": for every currency that can be used on the item
now, a quick Monte Carlo of that one step says how often it adds a wanted mod, how often it takes one away, and what
it costs, so the player sees which click moves the item forward.

Mods have rolled numbers (Divine Orb rolls them again). Quality, catalysts, sockets with augments, the Vaal Orb and
Hinekora's Lock work too. Where the rules come from: the effect texts on poe2db (tracked by soe.kb.craft_rules), the
Vaal Orb's possible outcomes from maxroll.gg's corruption page (May 2026), catalyst tags, augments, corrupted
enchantments and the most sockets a base can have from PoB. What no source states is listed for the player by
`assumptions()` instead of looking like a fact: above all the odds of the Vaal outcomes, so one can be picked by hand.

Not modelled, because their numbers are not published anywhere we can read: Omen of Sanctification, Omen of
Catalysing Exaltation, how much quality one currency adds. Nor: Omen of Homogenising Exaltation (its "same type" is
not defined) and augments that change the item itself (their text is only shown).
"""
from __future__ import annotations

import copy
import random
import re
import statistics
import time
import uuid
from collections import Counter

from soe.i18n import t
from soe.items import crafter as C
from soe.items.craft import affix_limits, family, pool_by_group, special_limits
from soe.kb import poe2db

SIDES = C.SIDES
TRANSMUTE_MIN = {"Orb of Transmutation": 0, "Greater Orb of Transmutation": 44, "Perfect Orb of Transmutation": 70}
AUGMENT_MIN = {"Orb of Augmentation": 0, "Greater Orb of Augmentation": 44, "Perfect Orb of Augmentation": 70}
REGAL_MIN = {"Regal Orb": 0, "Greater Regal Orb": 35, "Perfect Regal Orb": 50}
CHAOS = ("Chaos Orb", "Greater Chaos Orb", "Perfect Chaos Orb")
ERASURE = ["Omen of Sinistral Erasure", "Omen of Dextral Erasure"]
WHITTLING, GREATER_EX = "Omen of Whittling", "Omen of Greater Exaltation"
GREATER_ANNUL, BLESSED, CORRUPTION = "Omen of Greater Annulment", "Omen of the Blessed", "Omen of Corruption"
LOCK = "Hinekora's Lock"
MAX_QUALITY = 20
# catalyst -> the mod tags it enhances (PoB's Item.lua)
CATALYSTS = {
    "Flesh Catalyst": {"life"}, "Neural Catalyst": {"mana"},
    "Carapace Catalyst": {"defences", "armour", "evasion", "energy_shield"}, "Uul-Netol's Catalyst": {"physical"},
    "Xoph's Catalyst": {"fire"}, "Tul's Catalyst": {"cold"}, "Esh's Catalyst": {"lightning"},
    "Chayula's Catalyst": {"chaos"}, "Reaver Catalyst": {"attack"}, "Sibilant Catalyst": {"caster"},
    "Skittering Catalyst": {"speed"}, "Adaptive Catalyst": {"attribute"}, "Necrotic Catalyst": {"minion"},
}
# base types the Vaal Orb can give a socket to ("ignoring limit"); martial weapons too
VAAL_SOCKET = ("Helmet", "Gloves", "Boots", "Body Armour", "Shield", "Focus")
OUTCOMES = {"nothing": ("Nothing", "Nic"), "reroll": ("1-3 mods changed", "Zmiana 1-3 modów"),
            "enchant": ("Corrupted enchantment", "Zaklęcie z korupcji"), "socket": ("Extra socket", "Dodatkowe gniazdo"),
            "quality": ("More quality", "Więcej jakości")}
# everything a step can change; snapshots, undo and replay copy these
STATE = ("rarity", "mods", "implicits", "quality", "quality_type", "sockets", "runes", "corrupted", "enchants",
         "foresee", "spent", "uncounted", "reveal")
_RANGE = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
_SESSIONS: dict[str, "Sim"] = {}
MAX_SESSIONS = 20


def _decimals(*nums: str) -> int:
    return max(len(n.split(".")[1]) if "." in n else 0 for n in nums)


def roll(text: str, rng) -> list[float]:
    """A value for every (low-high) range in the text, evenly between its ends."""
    out = []
    for lo, hi in _RANGE.findall(text):
        step = 10 ** _decimals(lo, hi)
        a, b = sorted((round(float(lo) * step), round(float(hi) * step)))
        out.append(rng.randint(a, b) / step)
    return out


def shown(text: str, vals: list[float] | None, scale: int = 0) -> str:
    """The text with its rolled values, raised by `scale` percent (catalysts) and rounded towards zero."""
    if not vals:
        return text
    it = iter(vals)

    def sub(m):
        v, d = next(it), _decimals(m.group(1), m.group(2))
        # a copied value can have more decimals than the range (7.04% in 7-7.9%)
        d = max(d, _decimals(f"{v:.4f}".rstrip("0").rstrip(".")))
        step = 10 ** d
        whole = round(v * step) * (100 + scale)  # whole numbers: no float errors at the rounding edge
        n = abs(whole) // 100 * (1 if whole >= 0 else -1)
        return f"{n / step:.{d}f}"
    return _RANGE.sub(sub, text)


class SimPool(C._Pool):
    """The Forge's pool with the text, affix name and tier of every entry (for showing the item)."""

    def __init__(self, groups, base_tags, data, ilvl):
        super().__init__(groups, base_tags, data, ilvl)
        idx = {s: 0 for s in SIDES}
        for (atype, grp), tiers in groups.items():
            for i, m in enumerate(tiers, 1):
                e = self.entries[atype][idx[atype]]
                idx[atype] += 1
                e.update(text=m["text"], name=m.get("affix") or "", tier=i, tags=m.get("tags") or None)
        for s in SIDES:
            des = [d for d in (data or {}).get("desecrated", []) if d["type"] == s and d["level"] <= ilvl and d["fams"]]
            for e, d in zip(self.des[s], des):
                e.update(text=d["text"], name=d.get("name") or "", tier=1)


def _view_mod(m: dict, want=None, scale: int = 0) -> dict:
    text = m.get("text") or m["grp"]
    return {"type": m["type"], "text": shown(text, m.get("vals"), scale),
            "range": text if m.get("vals") else None, "enhanced": bool(scale and m.get("vals")), "name": m.get("name"), "tier": m.get("tier"),
            "level": m["level"], "group": m["grp"], "desecrated": bool(m.get("des")), "fractured": bool(m.get("frac")),
            "tier_unsure": bool(m.get("tier_unsure")), "unknown": bool(m.get("unknown")) and not m.get("crafted"), "crafted": bool(m.get("crafted")),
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
        self.mins = {**TRANSMUTE_MIN, **AUGMENT_MIN, **REGAL_MIN, **C.MIN_LEVEL, **C.BONE_MIN,
                     "Greater Chaos Orb": 35, "Perfect Chaos Orb": 50}
        try:
            from soe.kb.craft_rules import min_levels
            self.mins.update(min_levels())
        except Exception:
            pass
        props = base.get("props") if isinstance(base.get("props"), dict) else {}
        tags = set(base.get("tags") or [])
        martial = bool(props.get("weapon"))
        self.quality_item = ("Blacksmith's Whetstone" if martial else "Armourer's Scrap" if props.get("armour") else
                             "Arcanist's Etcher" if tags & {"wand", "staff", "sceptre"} else None)
        self.catalysts = base["type"] in ("Ring", "Amulet")
        # the most sockets PoB knows for the base; a sceptre has some, but the Artificer's Orb does not name it
        self.max_sockets = int(props.get("socket_limit") or 0)
        self.artificer = bool(self.max_sockets and (martial or props.get("armour") or tags & {"wand", "staff"}))
        self.augments = {r["name"]: r for r in kb.runes_for(base)}
        self.corruptions = kb.corruption_mods(base)
        self.vaal_special = ("socket" if martial or base["type"] in VAAL_SOCKET else
                             "quality" if tags & {"wand", "staff"} else None)
        self.implicit_tags = props.get("implicit_tags") or []
        self._tags: dict[str, list] | None = None
        # an imported item (soe.items.importer): its starting state, and what the copy does not say
        self.imported: dict | None = None
        self.import_notes: list[str] = []
        self.extra_lines: list[str] = []  # crafted lines without a slot: always there
        self.rune_lines: list[str] = []   # what augments we could not name give
        self.rng = random.Random()
        self.want = None
        self.wanted: list[dict] = []
        self._start()

    def _start(self) -> None:
        """A fresh normal base."""
        self.rarity = "Normal"
        self.mods: list[dict] = []
        lines = [x for x in (self.base.get("implicit") or "").split("\n") if x]
        self.implicits = [{"text": x, "vals": roll(x, self.rng),
                           "tags": self.implicit_tags[i] if i < len(self.implicit_tags) else []}
                          for i, x in enumerate(lines)]
        self.quality, self.quality_type = 0, None
        self.sockets = 0
        self.runes: list[str | None] = []
        self.corrupted = False
        self.enchants: list[dict] = []
        self.foresee: int | None = None   # Hinekora's Lock: the seed of the next currency's dice
        self.history: list[dict] = []
        self.spent: Counter = Counter()
        self.uncounted: set[str] = set()  # used, but nobody publishes how many it takes
        self.reveal: dict | None = None   # pending desecration choice: {"options": [...], "echoes": bool}

    # ---- state -------------------------------------------------------------------------------------------
    def _snap(self) -> dict:
        # mods are never changed in place, so copying the containers is enough
        return {k: copy.deepcopy(getattr(self, k)) if k == "reveal" else copy.copy(getattr(self, k)) for k in STATE}

    def _restore(self, s: dict) -> None:
        for k in STATE:
            setattr(self, k, copy.deepcopy(s[k]) if k == "reveal" else copy.copy(s[k]))

    def _rolled(self, m: dict) -> dict:
        """One item's copy of a pool mod, with its numbers rolled."""
        return {**m, "vals": roll(m.get("text") or "", self.rng)}

    def _tags_of(self, m: dict) -> list:
        """A mod's tags. Essence and desecrated mods come from poe2db without tags: found by their text, else by
        their family (an Essence of the Infinite says "Strength, Dexterity or Intelligence")."""
        if m.get("tags") is not None:
            return m["tags"]
        if self._tags is None:
            self._tags = {}
            for r in self.kb._rows("SELECT text, grp, tags FROM mods WHERE domain IN ('Item', 'Desecrated') "
                                   "AND tags != '[]'"):
                self._tags.setdefault(re.sub(r"\s+", " ", r["text"]).lower(), r["tags"])
                self._tags.setdefault(f"grp:{r['grp']}", r["tags"])
        text = re.sub(r"\s+", " ", m.get("text") or "").lower()
        return self._tags.get(text) or self._tags.get(f"grp:{m.get('grp')}") or []

    def max_quality(self) -> int:
        """20%, more with a mod like "+20% to Maximum Quality" (Essence of the Breach)."""
        return MAX_QUALITY + sum(int(x) for m in [*self.implicits, *self.mods]
                                 for x in re.findall(r"^\+(\d+)% to Maximum Quality$", m.get("text") or ""))

    def _scale(self, m: dict) -> int:
        """How many percent the item's catalyst quality adds to this mod."""
        tags = CATALYSTS.get(self.quality_type or "")
        return self.quality if tags and tags & set(self._tags_of(m)) else 0

    def _txt(self, m: dict | None) -> str:
        return shown(m.get("text") or m["grp"], m.get("vals"), self._scale(m)) if m else "-"

    def counts(self) -> Counter:
        return Counter(m["type"] for m in self.mods)

    def cap(self, side: str, rare: bool = False) -> int:
        """How many mods fit on a side now (rare: once the item is rare). Some bases change it: a Dusk Amulet has
        4 prefixes and 2 suffixes."""
        return affix_limits(self.base, "Rare" if rare or self.rarity != "Magic" else "Magic")[side]

    def slots(self) -> int:
        return sum(self.cap(s) for s in SIDES)

    def open_sides(self) -> list[str]:
        c = self.counts()
        return [s for s in SIDES if c[s] < self.cap(s)]

    def _add(self, min_level: int = 0, side: str | None = None) -> dict | None:
        sides = [s for s in self.open_sides() if side is None or s == side]
        if not sides:
            return None
        e = self.pool.pick(self.rng, self.mods, sides, min_level)
        if e:
            e = self._rolled(e)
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
        if self.reveal or self.corrupted:
            return out
        if r == "Normal":
            out += [{"id": k, "kind": "transmute"} for k in TRANSMUTE_MIN]
            out.append({"id": "Orb of Alchemy", "kind": "alchemy"})
        elif r == "Magic":
            if n < self.slots():
                out += [{"id": k, "kind": "augment"} for k in AUGMENT_MIN]
            out += [{"id": k, "kind": "regal"} for k in REGAL_MIN]
            out += [{"id": e, "kind": "essence", "mod": t_} for e, t_ in self._essences(perfect=False)]
            out.append({"id": "Orb of Annulment", "kind": "annul"})
        elif r == "Rare":
            if n < self.slots():
                out += [{"id": k, "kind": "exalt", "omens": ["Omen of Sinistral Exaltation", "Omen of Dextral Exaltation",
                                                             GREATER_EX]}
                        for k in ("Exalted Orb", "Greater Exalted Orb", "Perfect Exalted Orb")]
            if n:
                # Whittling takes the lowest level, which an unknown mod does not tell
                whittling = [] if any(m.get("unknown") for m in self.mods) else [WHITTLING]
                out += [{"id": k, "kind": "chaos", "omens": [*ERASURE, *whittling]} for k in CHAOS]
                out.append({"id": "Orb of Annulment", "kind": "annul",
                            "omens": ["Omen of Sinistral Annulment", "Omen of Dextral Annulment", GREATER_ANNUL] +
                                     (["Omen of Light"] if any(m.get("des") for m in self.mods) else [])})
            if n >= 4 and not any(m.get("frac") for m in self.mods):
                out.append({"id": "Fracturing Orb", "kind": "fracture",
                            "outcomes": [{"id": str(i), "label": self._txt(m)} for i, m in enumerate(self.mods)]})
            out += [{"id": e, "kind": "perfect_essence", "mod": t_,
                     "omens": ["Omen of Sinistral Crystallisation", "Omen of Dextral Crystallisation"]}
                    for e, t_ in self._essences(perfect=True)]
            if n < self.slots() and not any(m.get("des") for m in self.mods):
                out += [{"id": b, "kind": "bone", "omens": ["Omen of Sinistral Necromancy", "Omen of Dextral Necromancy",
                                                            C.ECHOES]} for b in self.bones]
        if any(m.get("vals") and not m.get("frac") for m in self.mods) or any(i["vals"] for i in self.implicits):
            out.append({"id": "Divine Orb", "kind": "divine",
                        "omens": [BLESSED] if any(i["vals"] for i in self.implicits) else []})
        if self.quality_item and self.quality < self.max_quality():
            out.append({"id": self.quality_item, "kind": "quality"})
        if self.catalysts:
            out += [{"id": k, "kind": "catalyst", "mod": ", ".join(sorted(v)).replace("_", " ")}
                    for k, v in CATALYSTS.items() if self.quality_type != k or self.quality < self.max_quality()]
        if self.artificer and self.sockets < self.max_sockets:
            out.append({"id": "Artificer's Orb", "kind": "socket"})
        if r in ("Magic", "Rare"):  # the source does not say what happens to a normal item
            out.append({"id": "Vaal Orb", "kind": "vaal", "omens": [CORRUPTION],
                        "outcomes": [{"id": o, "label": t(*OUTCOMES[o])} for o in self._outcomes([])]})
        if self.foresee is None:
            out.append({"id": LOCK, "kind": "lock"})
        return out

    def _outcomes(self, omens: list[str]) -> list[str]:
        out = [] if CORRUPTION in omens else ["nothing"]
        if any(not m.get("frac") for m in self.mods):
            out.append("reroll")
        if self.corruptions:
            out.append("enchant")
        return out + ([self.vaal_special] if self.vaal_special else [])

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

    def _check(self, action: str, omens: list[str], outcome: str | None) -> dict:
        """The action, or ValueError with the reason why it cannot be used like this."""
        allowed = {a["id"]: a for a in self.actions()}
        if action not in allowed:
            raise ValueError(t(f"{action} cannot be used on this item now.", f"{action} nie da się teraz użyć na tym itemie."))
        a = allowed[action]
        bad = [o for o in omens if o not in a.get("omens", [])]
        if bad:
            raise ValueError(t(f"{', '.join(bad)} does not work with {action}.", f"{', '.join(bad)} nie działa z {action}."))
        sided = [o for o in omens if "Sinistral" in o or "Dextral" in o]
        if len(set(omens)) != len(omens) or len(sided) > 1 or (WHITTLING in omens and sided) or \
                ("Omen of Light" in omens and len(omens) > 1):
            raise ValueError(t("These omens are not used together here: no source says what they do as a pair.",
                               "Tych omenów nie da się tu połączyć: żadne źródło nie mówi, co robią razem."))
        if outcome is not None:
            possible = self._outcomes(omens) if a["kind"] == "vaal" else [o["id"] for o in a.get("outcomes", [])]
            if outcome not in possible:
                raise ValueError(t("That outcome is not possible.", "Ten wynik nie jest możliwy."))
            if self.foresee is not None:
                raise ValueError(t("The result is already foreseen: it cannot be picked.",
                                   "Wynik jest już przewidziany: nie można go wybrać."))
        return a

    def _dice(self, action: str, omens: list[str]) -> random.Random:
        """After Hinekora's Lock the same currency always gives the same result, so a preview comes true."""
        return random.Random(f"{self.foresee}|{action}|{'|'.join(sorted(omens))}")

    def preview(self, action: str, omens: list[str] | None = None) -> dict:
        """What Hinekora's Lock foresees for this currency. Nothing changes."""
        omens = list(omens or [])
        if self.foresee is None:
            raise ValueError(t(f"Use {LOCK} first.", f"Najpierw użyj {LOCK}."))
        a = self._check(action, omens, None)
        if a["kind"] == "bone":
            # the mods are only drawn at the Well of Souls
            return {"action": action, "note": t("Adds an unrevealed mod: the Well of Souls draws the options later.",
                                                "Doda nieodkryty mod: opcje losuje dopiero Studnia Dusz."), "item": None}
        c = self._clone(0)
        c.rng = self._dice(action, omens)
        note = c._apply(a, omens)
        c.foresee = None
        return {"action": action, "note": note, "item": c.item_view()}

    def act(self, action: str, omens: list[str] | None = None, record: bool = True, outcome: str | None = None) -> dict:
        """Use one currency. Returns {"ok", "note"}; on success the step goes into the history.
        outcome: the Vaal Orb result or the mod to fracture, instead of a random one."""
        omens = list(omens or [])
        a = self._check(action, omens, outcome)
        before = self._snap()
        rng = self.rng
        if self.foresee is not None and a["kind"] != "bone":
            self.rng = self._dice(action, omens)
        try:
            note = self._apply(a, omens, outcome)
        except ValueError:
            self._restore(before)  # a step that cannot finish changes nothing
            raise
        finally:
            self.rng = rng
        if a["kind"] != "lock":
            self.foresee = None
        if a["kind"] in ("quality", "catalyst"):
            self.uncounted.add(action)
        else:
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

    def _apply(self, a: dict, omens: list[str], outcome: str | None = None) -> str:
        k, name, side = a["kind"], a["id"], self._side_of(omens)
        mn = self.mins.get(name, 0)
        if k == "transmute":
            self.rarity = "Magic"
            m = self._add(mn)
            return t(f"Magic with {self._txt(m)}" if m else "Magic", f"Magiczny z {self._txt(m)}" if m else "Magiczny")
        if k == "augment":
            return self._added([self._add(mn)])
        if k == "regal":
            self.rarity = "Rare"
            m = self._add(mn)
            return t(f"Rare, added {self._txt(m)}", f"Rzadki, dodano {self._txt(m)}") if m else t("Rare", "Rzadki")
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
            if self.counts()[em["type"]] >= self.cap(em["type"], rare=True):
                raise ValueError(t("No room on that side.", "Brak miejsca po tej stronie."))
            self.rarity = "Rare"
            self.mods.append(em)
            return t(f"Rare with {self._txt(em)}", f"Rzadki z {self._txt(em)}")
        if k == "exalt":
            return self._added([self._add(mn, side) for _ in range(2 if GREATER_EX in omens else 1)])
        if k == "chaos":
            cands = [m for m in self.mods if not m.get("frac") and (side is None or m["type"] == side)]
            if not cands:
                raise ValueError(t("There is no mod it could remove.", "Nie ma moda, który mógłby usunąć."))
            if WHITTLING in omens:
                low = min(m["level"] or 0 for m in cands)
                cands = [m for m in cands if (m["level"] or 0) == low]
            gone = self._remove(cands)
            m = self._add(mn)
            return t(f"Removed {self._txt(gone)}, added {self._txt(m)}", f"Usunięto {self._txt(gone)}, dodano {self._txt(m)}")
        if k == "annul":
            if "Omen of Light" in omens:
                cands = [m for m in self.mods if m.get("des")]
            else:
                cands = [m for m in self.mods if side is None or m["type"] == side]
            gone = []
            for _ in range(2 if GREATER_ANNUL in omens else 1):
                m = self._remove([x for x in cands if not any(x is g for g in gone)])
                if m:
                    gone.append(m)
            names = ", ".join(self._txt(m) for m in gone)
            return t(f"Removed {names}", f"Usunięto {names}") if gone else t("Nothing to remove", "Nie ma czego usunąć")
        if k == "fracture":
            m = self.mods[int(outcome)] if outcome is not None else self.rng.choice(self.mods)
            picked, m = m, {**m, "frac": True}
            self.mods = [m if x is picked else x for x in self.mods]
            if outcome is not None:
                return t(f"Fractured {self._txt(m)} (picked by you, in game it is random)",
                         f"Utrwalono {self._txt(m)} (wybrany przez Ciebie, w grze to losowe)")
            return t(f"Fractured {self._txt(m)}", f"Utrwalono {self._txt(m)}")
        if k == "divine":
            self.implicits = [{**i, "vals": roll(i["text"], self.rng)} for i in self.implicits]
            if BLESSED in omens:
                return t("Implicits rolled again", "Implicity wylosowane od nowa")
            self.mods = [m if m.get("frac") else self._rolled(m) for m in self.mods]
            return t("All numbers rolled again", "Wszystkie liczby wylosowane od nowa")
        if k == "quality":
            self.quality = self.max_quality()
            return t(f"Quality {self.quality}%", f"Jakość {self.quality}%")
        if k == "catalyst":
            self.quality, self.quality_type = self.max_quality(), name
            hit = [self._txt(m) for m in [*self.implicits, *self.mods] if m.get("vals") and self._scale(m)]
            return t(f"Quality {self.quality}%. Enhanced: {', '.join(hit) or 'nothing'}",
                     f"Jakość {self.quality}%. Wzmocnione: {', '.join(hit) or 'nic'}")
        if k == "socket":
            self.sockets += 1
            self.runes = [*self.runes, None]
            return t(f"Sockets: {self.sockets}", f"Gniazda: {self.sockets}")
        if k == "lock":
            self.foresee = self.rng.getrandbits(64)
            return t("Point at a currency to see its result", "Najedź na walutę, żeby zobaczyć jej wynik")
        if k == "vaal":
            return self._vaal(outcome or self.rng.choice(self._outcomes(omens)))
        if k == "perfect_essence":
            e = self._ess(name)
            em = self._ess_mod(e)
            if any(em["fams"] & m["fams"] for m in self.mods):
                raise ValueError(t("The item already has a mod of that family.", "Item ma już mod z tej rodziny."))
            cands = [m for m in self.mods if side is None or m["type"] == side]
            if self.counts()[em["type"]] >= self.cap(em["type"]):
                cands = [m for m in cands if m["type"] == em["type"]]
            gone = self._remove(cands)
            if self.counts()[em["type"]] >= self.cap(em["type"]):
                if gone:
                    self.mods.append(gone)
                raise ValueError(t("Its side is full and nothing there can go.", "Jego strona jest pełna i nic stamtąd nie może zejść."))
            self.mods.append(em)
            return t(f"Removed {self._txt(gone)}, added {self._txt(em)}",
                     f"Usunięto {self._txt(gone)}, dodano {self._txt(em)}")
        if k == "bone":
            sides = [s for s in self.open_sides() if side is None or s == side]
            if not sides:
                raise ValueError(t("No room on that side.", "Brak miejsca po tej stronie."))
            s = self.rng.choice(sides) if side is None else side
            self.reveal = {"side": s, "min": mn, "echoes": C.ECHOES in omens, "options": self._options(s, mn)}
            return t("Desecrated: pick one of the revealed mods", "Zbezczeszczono: wybierz jeden z odkrytych modów")
        raise ValueError(f"unknown action {name}")

    def _added(self, mods: list[dict | None]) -> str:
        names = ", ".join(self._txt(m) for m in mods if m)
        return t(f"Added {names}", f"Dodano {names}") if names else t("Nothing could be added", "Nic nie dało się dodać")

    def _vaal(self, outcome: str) -> str:
        self.corrupted = True
        head = t("Corrupted: ", "Skorumpowany: ")
        if outcome == "reroll":
            free = [m for m in self.mods if not m.get("frac")]
            gone = self.rng.sample(free, min(len(free), self.rng.randint(1, 3)))
            self.mods = [m for m in self.mods if not any(m is g for g in gone)]
            new = [m for m in (self._add() for _ in gone) if m]
            a, b = (", ".join(self._txt(m) for m in x) or "-" for x in (gone, new))
            return head + t(f"removed {a}; added {b}", f"usunięto {a}; dodano {b}")
        if outcome == "enchant":
            m = self.rng.choice(self.corruptions)
            m = {"text": m["text"], "vals": roll(m["text"], self.rng), "tags": []}
            self.enchants = [*self.enchants, m]
            return head + self._txt(m)
        if outcome == "socket":  # ignores the normal limit
            self.sockets += 1
            self.runes = [*self.runes, None]
            return head + t("an extra socket", "dodatkowe gniazdo")
        if outcome == "quality":
            top = self.max_quality()
            self.quality = max(self.quality, self.rng.randint(top + 1, top + 3))
            return head + t(f"quality {self.quality}%", f"jakość {self.quality}%")
        return head + t("nothing changed", "nic się nie zmieniło")

    def socket(self, index: int, name: str) -> dict:
        """Put an augment into a socket; the one already there is lost. Works on a corrupted item too."""
        if self.reveal:
            raise ValueError(t("Pick a revealed mod first.", "Najpierw wybierz odkryty mod."))
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < self.sockets:
            raise ValueError(t("There is no such socket.", "Nie ma takiego gniazda."))
        if name not in self.augments:
            raise ValueError(t("That does nothing in this item.", "To nic nie robi w tym itemie."))
        if self.runes[index] == "?":
            raise ValueError(t("We do not know what is in this socket, so we cannot tell what replacing it changes.",
                               "Nie wiadomo, co jest w tym gnieździe, więc nie wiadomo też, co zmieni wymiana."))
        before, old = self._snap(), self.runes[index]
        self.runes = [name if i == index else r for i, r in enumerate(self.runes)]
        self.foresee = None
        self.spent[name] += 1
        self.history.append({"action": name, "omens": [], "before": before,
                             "note": t(f"Replaced {old}", f"Zastąpiono {old}") if old else
                             t("Put into a socket", "Włożono do gniazda")})
        return {"ok": True}

    def assumptions(self) -> list[str]:
        """What this item's simulation relies on although no source states it."""
        out = list(self.import_notes)
        if special_limits(self.base):
            out.append(t("This base changes how many mods fit on a rare. While the item is magic, a side has one mod "
                         "at most, or none if the base takes all of that side away.",
                         "Ta baza zmienia limit modów na rzadkim itemie. Gdy item jest magiczny, strona ma najwyżej "
                         "jeden mod albo żadnego, jeśli baza odbiera całą tę stronę."))
        if self.quality_item or self.catalysts:
            out.append(t("Quality goes straight to its maximum (20%, more with a maximum quality mod): how much one "
                         "currency adds is not published, so it is not in the cost. Losing that mod leaves the "
                         "quality as it is.",
                         "Jakość od razu skacze do maksimum (20%, więcej z modem na maksymalną jakość): nigdzie nie "
                         "podano, ile daje jedna sztuka waluty, więc nie ma jej w koszcie. Utrata tego moda nie "
                         "zmienia jakości."))
        if self.catalysts:
            out.append(t("Catalysts raise the rolled numbers of matching mods, rounded down; fixed numbers stay.",
                         "Katalizatory zwiększają wylosowane liczby pasujących modów (w dół do pełnej wartości); "
                         "stałe liczby się nie zmieniają."))
        if self.artificer:
            out.append(t(f"The socket limit ({self.max_sockets}) is the most this base can have in PoB, with sockets "
                         "from corruption and exceptional bases. In game the Artificer's Orb may stop earlier.",
                         f"Limit gniazd ({self.max_sockets}) to najwięcej, ile ta baza może mieć w PoB, razem z "
                         "gniazdami z korupcji i z wyjątkowych baz. W grze Artificer's Orb może przestać działać "
                         "wcześniej."))
        if self.augments:
            out.append(t("Augments can go into a corrupted item. Their text is shown, but special effects, conditions "
                         "and limits per character are not simulated.",
                         "Ulepszenia można włożyć do skorumpowanego itemu. Widać ich opis, ale specjalne efekty, "
                         "warunki i limity na postać nie są symulowane."))
        out.append(t("Vaal Orb: the possible results are known, their odds are not. A random one treats them as equal, "
                     "so do not plan costs on it. Each changed mod is swapped like with a Chaos Orb, on any free side; "
                     "every enchantment is equally likely.",
                     "Vaal Orb: możliwe wyniki są znane, ale ich szanse nie. Losowanie traktuje je jako równe, więc "
                     "nie planuj na nim kosztów. Każdy zmieniany mod jest podmieniany jak przez Chaos Orb, po "
                     "dowolnej wolnej stronie, a każde zaklęcie jest tak samo prawdopodobne."))
        if self.vaal_special == "quality":
            out.append(t("The Vaal Orb's quality result gives 21-23% (the source only says: up to 23%).",
                         "Wynik Vaal Orba z jakością daje 21-23% (źródło mówi tylko: do 23%)."))
        out.append(t("Mods that change other mods (like increased modifier magnitudes) only show their text.",
                     "Mody, które zmieniają inne mody (np. zwiększają ich wartości), pokazują tylko swój tekst."))
        out.append(t("The Divine Orb leaves fractured mods alone and rolls every number evenly within its tier.",
                     "Divine Orb nie rusza utrwalonych modów, a każdą liczbę losuje równo w zakresie jej tieru."))
        return out

    def _ess_mod(self, e: dict) -> dict:
        m = C._ess_mod(e)
        m.update(text=e["mod_text"], name=e["name"], tier=None)
        return self._rolled(m)

    def _options(self, side: str, mn: int) -> list[dict]:
        opts = []
        for _ in range(C.REVEAL_OPTIONS):
            o = self.pool.pick(self.rng, self.mods, [side], mn, reveal=True, avoid=opts)
            if o:
                opts.append(self._rolled(o))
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
                             "note": t(f"Took {self._txt(chosen)}", f"Wybrano {self._txt(chosen)}")})
        return {"ok": True}

    # ---- changes by hand (no currency, no cost; a step like any other, so undo and replay know them) ----------
    def _by_hand(self, fn) -> dict:
        if self.reveal:
            raise ValueError(t("Pick a revealed mod first.", "Najpierw wybierz odkryty mod."))
        if self.corrupted:
            raise ValueError(t("A corrupted item cannot be changed.", "Skorumpowanego itemu nie da się zmienić."))
        before = self._snap()
        try:
            note = fn()
        except ValueError:
            self._restore(before)
            raise
        self.foresee = None
        self.history.append({"action": t("Changed by hand", "Zmiana ręczna"), "omens": [], "note": note, "before": before})
        return {"ok": True}

    def add_mod(self, side: str, group: str, tier: int) -> dict:
        """Put a chosen mod of the base on the item, inside the item's limits; a normal item becomes magic, and a
        magic one without room becomes rare."""
        e = next((x for x in self.pool.entries.get(side, []) if x["grp"] == group and x.get("tier") == tier), None) \
            if side in SIDES else None
        if not e:
            raise ValueError(t("This base cannot have that mod at this item level.",
                               "Ta baza nie może mieć tego moda przy tym poziomie itemu."))

        def put():
            if any(e["fams"] & m["fams"] for m in self.mods):
                raise ValueError(t("The item already has a mod of that family.", "Item ma już mod z tej rodziny."))
            if self.rarity == "Normal":
                self.rarity = "Magic"
            if self.counts()[side] >= self.cap(side):
                if self.rarity != "Magic" or self.counts()[side] >= self.cap(side, rare=True):
                    raise ValueError(t("No room on that side.", "Brak miejsca po tej stronie."))
                self.rarity = "Rare"
            m = self._rolled(e)
            self.mods = [*self.mods, m]
            return t(f"Added {self._txt(m)}", f"Dodano {self._txt(m)}")
        return self._by_hand(put)

    def remove_mod(self, index: int) -> dict:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(self.mods):
            raise ValueError(t("There is no such mod.", "Nie ma takiego moda."))

        def take():
            m = self.mods[index]
            self.mods = [x for i, x in enumerate(self.mods) if i != index]
            return t(f"Removed {self._txt(m)}", f"Usunięto {self._txt(m)}")
        return self._by_hand(take)

    def clear_cost(self) -> dict:
        """Count the currency from here on."""
        def clear():
            self.spent, self.uncounted = Counter(), set()
            return t("The cost is counted from here", "Koszt liczony od tego miejsca")
        return self._by_hand(clear)

    def series(self, action: str, omens: list[str] | None = None, trials: int = 200, cap: int = 1000,
               seconds: float = 6.0) -> dict:
        """The same currency again and again until every wanted mod is there: how many it usually takes. A try
        gives up after `cap`. Nothing changes in this simulation."""
        omens = list(omens or [])
        a = self._check(action, omens, None)
        if not self.want or a["kind"] != "chaos":
            raise ValueError(t("Pick the mods you want, and a Chaos Orb.", "Wybierz mody, które chcesz, i Chaos Orba."))
        if self.foresee is not None:
            raise ValueError(t("Hinekora's Lock already knows the next result.", "Hinekora's Lock zna już następny wynik."))
        goal, used, gave_up, end = len(self.want.min), [], 0, time.monotonic() + seconds
        if self.want.hits(self.mods) >= goal:
            raise ValueError(t("The item already has every wanted mod.", "Item ma już wszystkie wybrane mody."))
        for i in range(trials):
            c = self._clone(random.random())
            for n in range(1, cap + 1):
                try:
                    c._apply(a, omens)
                except ValueError:
                    n = cap + 1
                    break
                if c.want.hits(c.mods) >= goal:
                    break
                if n % 50 == 0 and time.monotonic() > end:
                    n = 0
                    break
            else:
                n = cap + 1
            if n == 0:  # out of time: an unfinished try says nothing
                break
            if n > cap:
                gave_up += 1
            used.append(n)
            if time.monotonic() > end:
                break
        if not used:
            raise ValueError(t("This takes too long to work out: the goal is very rare this way.",
                               "Liczenie trwa za długo: w ten sposób taki wynik jest bardzo rzadki."))
        used.sort()
        mid = statistics.median(used)  # half of the tries need at most this many
        price = sum(p for p in (C._price(x) for x in [action, *omens]) if p)
        known = all(C._price(x) for x in [action, *omens])
        done = [n for n in used if n <= cap]
        return {"action": action, "omens": omens, "trials": len(used), "cap": cap, "gave_up": gave_up,
                "median": int(mid) if mid <= cap else None, "best": done[0] if done else None,
                "worst": done[-1] if done else None, "price_divine": round(price, 5) if known else None,
                "cost_divine": round(price * mid, 3) if known and mid <= cap else None}

    # ---- replay --------------------------------------------------------------------------------------------
    def _at(self, step: int) -> dict:
        if isinstance(step, bool) or not isinstance(step, int) or not 0 <= step <= len(self.history):
            raise ValueError(t("There is no such step.", "Nie ma takiego kroku."))
        return self.history[step]["before"] if step < len(self.history) else self._snap()

    def step_view(self, step: int) -> dict:
        """The item after `step` steps (0 = the fresh base)."""
        c = self._clone(0)
        c._restore(self._at(step))
        h = self.history[step - 1] if step else None
        return {"step": step, "of": len(self.history), "action": h["action"] if h else None,
                "omens": h["omens"] if h else [], "note": h["note"] if h else "", "item": c.item_view(),
                "cost_divine": c.cost()[0]}

    def branch(self, step: int) -> "Sim":
        """A new simulation that goes on from that step; this one stays as it is."""
        state = self._at(step)
        s = copy.copy(self)
        s.id = uuid.uuid4().hex[:10]
        s.rng = random.Random()
        s.history = list(self.history[:step])
        s._restore(state)
        return _keep(s)

    def undo(self) -> None:
        if self.history:
            self._restore(self.history.pop()["before"])

    def reset(self) -> None:
        self._start()
        if self.imported:
            self._restore(self.imported)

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
        if not self.want or self.reveal or self.foresee is not None:  # foreseen: the preview is the answer
            return []
        have = self.want.hits(self.mods)
        out = []
        trials = []
        for a in self.actions():
            if a["kind"] in ("divine", "quality", "catalyst", "socket", "vaal", "lock"):
                continue  # they do not add mods, or (Vaal) their odds are unknown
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
        c.mods = list(self.mods)  # the other containers are replaced, never changed in place
        c.reveal = None
        c.history = []
        c.spent = Counter()
        c.uncounted = set()
        return c

    # ---- view --------------------------------------------------------------------------------------------
    def cost(self) -> tuple[float, list[str]]:
        """(cost in divine, the used currency without a price)"""
        cost = 0.0
        unknown = []
        for name, n in self.spent.items():
            p = C._price(name)
            if p is None:
                unknown.append(name)
            else:
                cost += p * n
        return round(cost, 3), unknown

    def item_view(self) -> dict:
        order = {"Prefix": 0, "Suffix": 1}
        mods = sorted(self.mods, key=lambda m: (order[m["type"]], -(m["level"] or 0)))
        effect = None
        if self.quality and not self.quality_type:
            effect = {"Blacksmith's Whetstone": t(f"{self.quality}% more Physical Damage",
                                                  f"{self.quality}% więcej (more) obrażeń fizycznych"),
                      "Armourer's Scrap": t(f"{self.quality}% more Armour, Evasion, Energy Shield and Runic Ward",
                                            f"{self.quality}% więcej (more) pancerza, uniku, Energy Shield i Runic Ward")
                      }.get(self.quality_item)
        return {"base": self.base["name"], "type": self.base["type"], "ilvl": self.ilvl, "rarity": self.rarity,
                "mods": [{**_view_mod(m, self.want, self._scale(m)), "i": next(i for i, x in enumerate(self.mods) if x is m)}
                         for m in mods],
                "open": {s: self.cap(s) - self.counts()[s] for s in SIDES},
                "implicits": [{"text": self._txt(i), "range": i["text"] if i["vals"] else None,
                               "enhanced": bool(i["vals"] and self._scale(i))} for i in self.implicits],
                "enchants": [{"text": self._txt(e), "range": e["text"] if e["vals"] else None} for e in self.enchants],
                "quality": self.quality, "quality_type": self.quality_type, "quality_effect": effect,
                "sockets": [{"name": t("unknown", "nieznane"), "text": "", "unknown": True} if r == "?" else
                            {"name": r, "text": self.augments[r]["text"]} if r else None for r in self.runes],
                "extra_lines": [*self.rune_lines, *self.extra_lines], "imported": bool(self.imported),
                "corrupted": self.corrupted, "foreseeing": self.foresee is not None}

    def view(self, advice: bool = True) -> dict:
        cost, unknown = self.cost()
        return {"id": self.id, **self.item_view(),
                "augments": list(self.augments.values()) if self.sockets else [],
                "assumptions": self.assumptions(), "uncounted": sorted(self.uncounted),
                "actions": self.actions(),
                "reveal": {"side": self.reveal["side"], "can_reroll": self.reveal["echoes"],
                           "options": [_view_mod(o, self.want, self._scale(o)) for o in self.reveal["options"]]} if self.reveal else None,
                "history": [{"action": h["action"], "omens": h["omens"], "note": h["note"]} for h in self.history],
                "spent": dict(self.spent), "cost_divine": cost, "unpriced": unknown,
                "wanted": self.wanted, "have": self.want.hits(self.mods) if self.want else None,
                "advice": self.advice() if advice else []}


# ---- sessions ----------------------------------------------------------------------------------------------
def new(kb, base: str, ilvl: int) -> Sim:
    return _keep(Sim(kb, base, ilvl))


def _keep(s: Sim) -> Sim:
    _SESSIONS[s.id] = s
    while len(_SESSIONS) > MAX_SESSIONS:
        _SESSIONS.pop(next(iter(_SESSIONS)))
    return s


def get(sid: str) -> Sim:
    s = _SESSIONS.get(sid)
    if not s:
        raise KeyError(sid)
    return s
