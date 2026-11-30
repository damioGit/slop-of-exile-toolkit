"""An item copied in game as the start of a simulation.

soe.items.rolls finds the sets of mods that give the item's lines. Here each set becomes real mods: a tier and a value
for every number. The lines these mods show are then compared with the copied ones, and a set that does not give
exactly the same item is dropped. When more than one is left, the player picks (`options`).

What cannot be read from a copy stays honest:
- two mods added up into one line: any split of the value is possible; a common pair of tiers is taken (`split`)
- a line no known mod gives becomes an unknown mod: it takes a slot, has no tier, and its level is not known
- a crafted mod may take a slot or not: the player picks
- which augments are in the sockets is only certain when one augment, repeated, gives exactly those lines
"""
from __future__ import annotations

import hashlib
import re
from itertools import product

from soe.i18n import t
from soe.items import rolls
from soe.items.craft import affix_limits, pool_by_group
from soe.items.parse import base_type, parse
from soe.items.simulator import CATALYSTS, Sim, _keep, shown

MAX_OPTIONS = 24
MAX_TRIES = 4000     # tier combinations to try for mods that share lines
# the game's name for a kind of jewellery quality ("Quality (Life Modifiers)") -> its catalyst (PoB's Item.lua)
QUALITY = dict(zip(("Life", "Mana", "Defence", "Physical", "Fire", "Cold", "Lightning", "Chaos", "Attack", "Caster",
                    "Speed", "Attribute", "Minion"), CATALYSTS))


def _tokens(line: str) -> list[tuple]:
    """The numbers of a line in order: (low, high, is a range, decimals)."""
    out = []
    for lo, hi, fixed in rolls._TOKEN.findall(line):
        a, b = (fixed, fixed) if fixed else (lo, hi)
        dec = max(len(x.split(".")[1]) if "." in x else 0 for x in (a, b))
        lo_, hi_ = sorted((float(a), float(b)))
        out.append((lo_, hi_, not fixed, dec))
    return out


def _entries(sim: Sim) -> dict[tuple, list[dict]]:
    """Every mod the base can have, as the simulator keeps them, by (side, families, wording of its lines)."""
    from soe.items.crafter import _ess_mod, _essence_index, fkey
    from soe.kb import poe2db

    rows = []
    for (side, grp), tiers in pool_by_group(sim.kb, sim.base["name"], 100).items():
        for i, m in enumerate(tiers, 1):
            fams = frozenset(m["fams"])
            rows.append({"type": side, "grp": grp, "fam": fkey(fams), "fams": fams, "level": m["level"] or 1,
                         "w": m.get("w", 1), "adds_tags": m.get("adds_tags") or [], "text": m["text"],
                         "name": m.get("affix") or "", "tier": i, "tags": m.get("tags") or None})
    for es in _essence_index(sim.kb, sim.base, 100).values():
        for e in es:
            rows.append({**_ess_mod(e), "text": e["mod_text"], "name": e["name"], "tier": None, "w": 0})
    for d in (poe2db.for_base(sim.base) or {}).get("desecrated", []):
        if d["fams"]:
            fams = frozenset(d["fams"])
            rows.append({"type": d["type"], "grp": d["fams"][0], "fam": fkey(fams), "fams": fams, "level": d["level"],
                         "w": 0, "adds_tags": [], "text": d["text"], "name": d.get("name") or "", "tier": 1,
                         "desecrated_only": True})
    out: dict[tuple, list[dict]] = {}
    seen = set()
    for r in rows:
        keys = tuple(sorted(rolls.line_key(p)[0] for p in r["text"].split(" / ")))
        if (r["type"], r["fams"], r["text"]) not in seen:  # an essence often gives a tier of the pool
            seen.add((r["type"], r["fams"], r["text"]))
            out.setdefault((r["type"], r["fams"], keys), []).append(r)
    return out


def _unscale(value: float, lo: float, hi: float, dec: int, scale: int) -> float | None:
    """The roll between lo and hi that shows as `value` with the catalyst's bonus, or None."""
    if not scale:
        return value if lo - 1e-9 <= value <= hi + 1e-9 else None
    step = 10 ** dec
    for n in range(round(lo * step), round(hi * step) + 1):
        whole = n * (100 + scale)
        if abs(abs(whole) // 100 * (1 if whole >= 0 else -1) / step - value) < 1e-9:
            return n / step
    return None


def _split(value: float, parts: list[tuple]) -> list[float] | None:
    """Rolls of several mods that show as `value` together. parts: (low, high, is a range, decimals, scale)."""
    if all(not p[2] for p in parts):
        ok = all(abs(p[0] - value) < 1e-9 for p in parts) or abs(sum(p[0] for p in parts) - value) < 1e-9
        return [p[0] for p in parts] if ok else None
    if len(parts) == 1:
        lo, hi, _, dec, scale = parts[0]
        v = _unscale(value, lo, hi, dec, scale)
        return None if v is None else [v]
    # the first takes its share of the range (then whatever else works), the others what is left
    lo, hi, rng, dec, scale = parts[0]
    step = 10 ** dec
    low, high = sum(p[0] for p in parts), sum(p[1] for p in parts)
    share = min(1.0, max(0.0, (value - low) / (high - low))) if high > low else 0.0
    start = round((lo + (hi - lo) * share) * step)
    options = sorted(range(round(lo * step), round(hi * step) + 1), key=lambda n: abs(n - start)) if rng else [round(lo * step)]
    for n in options:
        whole = n * (100 + (scale if rng else 0))
        seen = abs(whole) // 100 * (1 if whole >= 0 else -1) / step
        rest = _split(round(value - seen, 6), parts[1:])
        if rest is not None:
            return [n / step, *rest]
    return None


def _realise(cands: list[tuple], values: dict[str, list[float]], entries: dict, sim: Sim, ilvl: int) -> list[dict] | None:
    """Tiers and values for mods that share lines. cands: (Cand, fractured, desecrated). The likeliest tiers (spawn
    weights) are taken; a mod that could have another tier gets `tier_unsure`."""
    first: list[dict] | None = None
    pools = [entries.get((c.side, c.fams, c.keys), []) for c, _, _ in cands]
    combos = []
    for n, pick in enumerate(product(*pools)):
        if n >= MAX_TRIES:
            break
        if all(m["level"] <= ilvl for m in pick):  # a mod above the item level cannot be there
            weight = 1.0
            for m, (_, _, des) in zip(pick, cands):
                weight *= max(m["w"], 0.5 if des else 0.01)
            combos.append((-weight, n, pick))
    for _, _, pick in sorted(combos, key=lambda x: x[:2]):
        scales = [sim._scale(m) for m in pick]
        by_line: dict[str, list[tuple]] = {}   # line -> (mod, its part)
        for i, m in enumerate(pick):
            for part in m["text"].split(" / "):
                by_line.setdefault(rolls.line_key(part)[0], []).append((i, part))
        got: dict[tuple, list[float]] = {}
        for key, vals in values.items():
            uses = by_line.get(key) or []
            toks = [_tokens(part) for _, part in uses]
            if not uses or any(len(x) != len(vals) for x in toks):
                break
            for j, v in enumerate(vals):
                res = _split(v, [(*x[j], scales[i] if x[j][2] else 0) for (i, _), x in zip(uses, toks)])
                if res is None:
                    break
                for (i, part), r in zip(uses, res):
                    got.setdefault((i, part), []).append(r)
            else:
                continue
            break
        else:
            out = []
            for i, (m, (_, frac, des)) in enumerate(zip(pick, cands)):
                vals_ = [v for part in m["text"].split(" / ")
                         for v, tok in zip(got[(i, part)], _tokens(part)) if tok[2]]
                out.append({**m, "vals": vals_, **({"frac": True} if frac else {}), **({"des": True} if des else {})})
            if first is None:
                first = out
                continue
            first = [{**m, "tier_unsure": True} if m["text"] != o["text"] else m for m, o in zip(first, out)]
            if all(m.get("tier_unsure") for m in first):
                break
    return first


def _same_lines(mods: list[dict], item: dict, sim: Sim) -> bool:
    """Do these mods show exactly the item's lines (equal stats added up like in the game)?"""
    def collect(lines) -> dict:
        out: dict[tuple, list] = {}
        for group, line in lines:
            key, bounds = rolls.line_key(line)
            old = out.setdefault((group, key), [[] for _ in bounds])
            for nums, (v, _) in zip(old, bounds):
                nums.append(v)
        return out

    want = collect((m["source"] if m["source"] in ("fractured", "desecrated") else "", m["text"])
                   for m in item["mods"] if m["source"] not in rolls.SIDE_SOURCES)
    got = collect(("fractured" if m.get("frac") else "desecrated" if m.get("des") else "", part)
                  for m in mods for part in shown(m["text"], m.get("vals"), sim._scale(m)).split(" / "))
    return set(want) == set(got) and all(
        abs(sum(w) - sum(g)) < 1e-6 or all(abs(x - w[0]) < 1e-9 for x in g)
        for k in want for w, g in zip(want[k], got[k]))


def _unknown(side: str, fams: frozenset, lines: tuple, frac: bool, des: bool) -> dict:
    return {"type": side, "grp": "unknown", "fam": "?" + " / ".join(lines), "fams": fams, "level": 0, "w": 0,
            "adds_tags": [], "text": " / ".join(lines), "name": "", "tier": None, "tags": [], "vals": [],
            "unknown": True, **({"frac": True} if frac else {}), **({"des": True} if des else {})}


def _mods_of(chosen: tuple, item: dict, entries: dict, sim: Sim) -> list[dict] | None:
    """One set of soe.items.rolls as the simulator's mods (None when it cannot give exactly this item)."""
    value = {m["text"]: [b[0] for b in rolls.line_key(m["text"])[1]] for m in item["mods"]}
    source = {m["text"]: m["source"] for m in item["mods"]}
    out, groups = [], []   # groups: mods that share a line
    for c, frac, lines in chosen:
        des = any(source.get(x) == "desecrated" for x in lines)
        if not c.keys:
            mod = _unknown(c.side, c.fams, lines, frac, des)
            out.append({**mod, "crafted": True} if source.get(lines[0]) == "crafted" else mod)
            continue
        hit = [g for g in groups if g["lines"] & set(lines)]
        merged = {"lines": set(lines).union(*(g["lines"] for g in hit)),
                  "cands": [x for g in hit for x in g["cands"]] + [(c, frac, des)]}
        groups = [g for g in groups if g not in hit] + [merged]
    for g in groups:
        got = _realise(g["cands"], {rolls.line_key(x)[0]: value[x] for x in g["lines"]}, entries, sim, item["ilvl"])
        if got is None:
            return None
        if len(got) > 1:
            got = [{**m, "split": True} for m in got]
        out += got
    return out


def _quality(item: dict, sim: Sim) -> None:
    sim.quality = int(item.get("quality") or 0)
    if sim.catalysts and sim.quality:
        for k in item["props"]:
            m = re.match(r"Quality \((\w+) Modifiers?\)", k)
            if m and m.group(1) in QUALITY:
                sim.quality_type = QUALITY[m.group(1)]


def _implicits(item: dict, sim: Sim) -> None:
    """Copied values for the base's implicits; other implicit and enchanted lines are kept as they are."""
    left = {rolls.line_key(m["text"])[0]: m["text"] for m in item["mods"] if m["source"] in ("implicit", "enchant")}
    out = []
    for imp in sim.implicits:
        key = rolls.line_key(imp["text"])[0]
        text = left.get(key)
        if text is None:
            out.append(imp)
            continue
        vals, toks = [b[0] for b in rolls.line_key(text)[1]], _tokens(imp["text"])
        got = [_split(v, [(*tok, sim._scale(imp) if tok[2] else 0)]) for v, tok in zip(vals, toks)]
        del left[key]
        if any(g is None for g in got):  # a value our data does not know: shown as copied
            out.append({"text": text, "vals": [], "tags": imp["tags"]})
        else:
            out.append({**imp, "vals": [g[0] for g, tok in zip(got, toks) if tok[2]]})
    sim.implicits = out
    sim.enchants = [{"text": x, "vals": [], "tags": []} for x in left.values()]


def _sockets(item: dict, sim: Sim) -> None:
    sim.sockets = int(item.get("sockets") or 0)
    sim.runes = [None] * sim.sockets
    lines = {}
    for m in item["mods"]:
        if m["source"] == "rune":
            key, bounds = rolls.line_key(m["text"])
            lines[key] = [b[0] for b in bounds]
    if not lines:
        return
    found = []
    for name, aug in sim.augments.items():
        mine = {}
        for part in aug["text"].split(" / "):
            if not part.startswith("Bonded:"):
                key, bounds = rolls.line_key(part)
                mine[key] = [b[0] for b in bounds]
        plain = {k: v for k, v in lines.items() if not k.startswith("bonded:")}
        if mine and set(mine) == set(plain):
            found += [(name, n) for n in range(1, sim.sockets + 1)
                      if all(abs(a * n - b) < 1e-6 for k in mine for a, b in zip(mine[k], plain[k]))]
    if len(found) == 1:
        name, n = found[0]
        sim.runes = [name] * n + [None] * (sim.sockets - n)
    else:
        sim.runes = ["?"] * sim.sockets
        sim.rune_lines = [m["text"] for m in item["mods"] if m["source"] == "rune"]


def _read(kb, text: str) -> tuple[dict, dict]:
    item = parse(text)
    if item["rarity"] not in ("Normal", "Magic", "Rare"):
        raise ValueError(t("Only normal, magic and rare items can be crafted.",
                           "Craftować można tylko zwykłe, magiczne i rzadkie itemy."))
    base = kb.base(base_type(item, kb) or "")
    if not base:
        raise ValueError(t(f"Unknown base: {item['base']}.", f"Nieznana baza: {item['base']}."))
    if not pool_by_group(kb, base["name"], 100):
        raise ValueError(t("This kind of item is not in the simulator.", "Tego rodzaju itemu nie ma w symulatorze."))
    if item.get("corrupted") or item.get("mirrored") or any(m["text"] == "Sanctified" for m in item["mods"]):
        raise ValueError(t("This item cannot be changed any more.", "Tego itemu nie da się już zmienić."))
    if item.get("unidentified"):
        raise ValueError(t("Identify the item first.", "Najpierw zidentyfikuj item."))
    if not item.get("ilvl"):
        raise ValueError(t("The text has no item level. Copy the item in game (Ctrl+C).",
                           "W tekście nie ma poziomu itemu (Item Level). Skopiuj item w grze (Ctrl+C)."))
    return item, base


def load(kb, text: str, choice: str | None = None) -> tuple[Sim | None, dict]:
    """(simulation, info), or (None, info) when the player has to pick one of info["options"] (its "id" is `choice`)."""
    item, base = _read(kb, text)
    sim = Sim(kb, base["name"], item["ilvl"])
    sim.rarity = item["rarity"]
    _quality(item, sim)
    _implicits(item, sim)
    _sockets(item, sim)
    limits = affix_limits(base, item["rarity"])
    crafted = [m["text"] for m in item["mods"] if m["source"] == "crafted"]
    unknown: list[str] = []
    if any(m["source"] not in rolls.SIDE_SOURCES for m in item["mods"]):
        sets, unknown = rolls.explain_loose(item, rolls.candidates(kb, base, pool_by_group(kb, base["name"], 100)), limits)
    else:
        sets = [()]
    if not sets:
        raise ValueError(t("The item's lines do not say which mods it has.", "Z linii itemu nie wynika, jakie ma mody."))
    entries = _entries(sim)
    found: dict[str, dict] = {}
    for chosen in sets:
        mods = _mods_of(chosen, item, entries, sim)
        if mods is None:
            continue
        in_slot = {ln for c, _, lines in chosen for ln in lines}
        free = [x for x in crafted if x not in in_slot]
        checked = {**item, "mods": [m for m in item["mods"] if m["text"] not in free]}
        if not _same_lines(mods, checked, sim):
            continue
        mods.sort(key=lambda m: (m["type"], m["text"]))
        sig = repr([(m["type"], m["text"], bool(m.get("frac")), bool(m.get("des"))) for m in mods]) + repr(free)
        found.setdefault(hashlib.sha1(sig.encode()).hexdigest()[:12], {"mods": mods, "free": free})
    if not found:
        raise ValueError(t("No set of mods gives exactly this item, so it cannot be loaded.",
                           "Żaden zestaw modów nie daje dokładnie tego itemu, więc nie da się go wczytać."))
    if len(found) > MAX_OPTIONS:
        raise ValueError(t(f"The item's lines fit too many sets of mods ({len(found)}).",
                           f"Linie itemu pasują do zbyt wielu zestawów modów ({len(found)})."))
    info = {"unknown_lines": unknown, "sets": len(found)}
    if choice is not None and choice not in found:
        raise ValueError(t("That choice does not fit this item. Load it again.",
                           "Ten wybór nie pasuje do itemu. Wczytaj go jeszcze raz."))
    if choice is None and len(found) > 1:
        order = sorted(found.items(), key=lambda kv: (sum(bool(m.get("unknown")) for m in kv[1]["mods"]),
                                                      len(kv[1]["mods"]), kv[0]))
        info["options"] = [{"id": k, "free": v["free"], "mods": [
            {"type": m["type"], "text": shown(m["text"], m["vals"], sim._scale(m)), "tier": m.get("tier"),
             "tier_unsure": bool(m.get("tier_unsure")), "unknown": bool(m.get("unknown")) and not m.get("crafted"), "crafted": bool(m.get("crafted")),
             "fractured": bool(m.get("frac")), "desecrated": bool(m.get("des"))}
            for m in v["mods"]]} for k, v in order]
        return None, info
    pick = found[choice or next(iter(found))]
    sim.mods = pick["mods"]
    sim.extra_lines = pick["free"]
    sim.imported = sim._snap()
    sim.import_notes = _notes(sim, unknown)
    return _keep(sim), info


def _notes(sim: Sim, unknown: list[str]) -> list[str]:
    out = []
    if unknown:
        out.append(t(f"Approximate: no known mod gives these lines: {'; '.join(unknown)}. They count as unknown mods, "
                     "and may really be something else.",
                     f"Przybliżone: żaden znany mod nie daje tych linii: {'; '.join(unknown)}. Liczę je jako nieznane "
                     "mody, a w rzeczywistości mogą być czymś innym."))
    if any(m.get("unknown") for m in sim.mods):
        out.append(t("The level of an unknown or crafted mod is not known, so Omen of Whittling is off while the item "
                     "has one.", "Poziom nieznanego moda i moda crafted nie jest znany, więc Omen of Whittling nie "
                     "działa, dopóki item taki ma."))
    if any(m.get("tier_unsure") for m in sim.mods):
        out.append(t("Tiers with a question mark: more than one tier can have this value, and the likelier one is "
                     "taken. Divine Orb and Omen of Whittling depend on it.",
                     "Tiery ze znakiem zapytania: taką wartość może mieć więcej niż jeden tier, więc wybrany jest "
                     "bardziej prawdopodobny. Zależy od tego działanie Divine Orba i Omen of Whittling."))
    if any(m.get("split") for m in sim.mods):
        out.append(t("Some lines are two mods added up. The copy does not say how the value is split, so their tiers "
                     "and values are one of the possibilities.",
                     "Niektóre linie to suma dwóch modów. Kopia nie mówi, jak dzieli się wartość, więc ich tiery i "
                     "wartości to jedna z możliwości."))
    if sim.extra_lines or any(m.get("crafted") for m in sim.mods):
        out.append(t("No source says whether a crafted mod takes a slot or can be removed. One in a slot is treated "
                     "like any other mod, one without a slot always stays.",
                     "Żadne źródło nie mówi, czy mod crafted zajmuje miejsce i czy da się go usunąć. Mod z miejscem "
                     "traktuję jak każdy inny, a mod bez miejsca zawsze zostaje."))
    if "?" in sim.runes:
        out.append(t("The copy does not say for sure which augments are in the sockets. Their lines are shown, but "
                     "they cannot be replaced here.", "Z kopii nie wynika na pewno, co jest w gniazdach. Widać linie "
                     "ulepszeń, ale nie da się ich tu wymienić."))
    return out
