"""Loading an item copied in game into the craft simulator."""
import random

import pytest

from soe.items import importer as I
from soe.items import rolls as Q
from soe.items import simulator as S


@pytest.fixture(scope="module")
def kb(kb_path):
    from soe.kb.query import KB

    return KB(kb_path)


def _text(base, cls, *mods, rarity="Rare", ilvl=82, props="", implicit="", tail=""):
    out = f"Item Class: {cls}\nRarity: {rarity}\n" + (f"Test Item\n{base}" if rarity == "Rare" else base)
    for block in (props, f"Item Level: {ilvl}" if ilvl else "", implicit, "\n".join(mods), tail):
        if block:
            out += "\n--------\n" + block
    return out + "\n"


REAL_SPEAR = _text(
    "Guardian Spear", "Spears", "114% increased Physical Damage", "Adds 6 to 178 Lightning Damage",
    "Adds 24 to 36 Physical Damage", "Leeches 7.04% of Physical Damage as Life",
    "12% increased Attack Speed (desecrated)", "Companions have 13% increased Attack Speed (desecrated)",
    "23% increased Stun Duration", ilvl=81, implicit="Prevent +4% of Damage from Deflected Hits (implicit)",
    props="Spear\nQuality: +20% (augmented)\nPhysical Damage: 173-320\nAttacks per Second: 1.74")


def test_the_real_spear(kb):
    sim, info = I.load(kb, REAL_SPEAR)
    assert info["sets"] == 1 and not info["unknown_lines"]
    v = sim.view(False)
    assert v["rarity"] == "Rare" and v["ilvl"] == 81 and v["quality"] == 20 and v["imported"]
    assert v["open"] == {"Prefix": 0, "Suffix": 0}
    mods = {m["text"]: m for m in v["mods"]}
    assert mods["114% increased Physical Damage"]["tier"] == 4
    assert "Leeches 7.04% of Physical Damage as Life" in mods  # more decimals than the range has
    des = mods["12% increased Attack Speed / Companions have 13% increased Attack Speed"]
    assert des["desecrated"] and des["type"] == "Suffix"
    assert any("Prevent +4%" in x["text"] for x in v["implicits"])
    # it can be crafted on, replayed, and reset to the loaded item
    start = sim.item_view()
    sim.rng = random.Random(1)
    sim.act("Chaos Orb")
    assert sim.item_view() != start and sim.step_view(0)["item"] == start
    assert not any(a["kind"] == "bone" for a in sim.actions()) or not any(m.get("des") for m in sim.mods)
    sim.reset()
    assert sim.item_view() == start and not sim.history and not sim.spent
    assert S.get(sim.id) is sim


def test_the_player_picks_when_lines_are_unclear(kb):
    text = _text("Sapphire Ring", "Rings", "15% increased Rarity of Items found", "+30% to Fire Resistance")
    sim, info = I.load(kb, text)
    assert sim is None and len(info["options"]) == info["sets"] == 3
    sides = {tuple(m["type"] for m in o["mods"] if "Rarity" in m["text"]) for o in info["options"]}
    assert sides == {("Prefix",), ("Suffix",), ("Prefix", "Suffix")}
    for o in info["options"]:
        sim, _ = I.load(kb, text, o["id"])
        assert sorted(m["type"] for m in sim.mods) == sorted(m["type"] for m in o["mods"])
    with pytest.raises(ValueError):
        I.load(kb, text, "nonsense")
    both = next(o for o in info["options"] if len(o["mods"]) == 3)
    sim, _ = I.load(kb, text, both["id"])
    rarity = [int(S.shown(m["text"], m["vals"]).split("%")[0]) for m in sim.mods if "Rarity" in m["text"]]
    assert len(rarity) == 2 and sum(rarity) == 15 and any("added up" in x for x in sim.assumptions())


def test_catalyst_quality_is_taken_out_of_the_rolls(kb):
    text = _text("Sapphire Ring", "Rings", "+142 to maximum Life", "+30% to Fire Resistance",
                 props="Quality (Life Modifiers): +20% (augmented)", implicit="+25% to Cold Resistance (implicit)")
    sim, info = I.load(kb, text)
    life = next(m for m in sim.mods if "maximum Life" in m["text"])
    assert sim.quality_type == "Flesh Catalyst" and life["vals"] == [119] and life["tier"] == 1
    _, info = I.load(kb, text.replace("+142", "+143"))  # 119 with 20% more is 142: no roll shows as 143
    assert info["unknown_lines"] == ["+143 to maximum Life"]
    v = sim.item_view()
    assert {"+142 to maximum Life", "+30% to Fire Resistance"} == {m["text"] for m in v["mods"]}
    assert v["implicits"][0]["text"] == "+25% to Cold Resistance"
    sim.act("Tul's Catalyst")  # another catalyst takes the bonus away
    assert "+142 to maximum Life" not in {m["text"] for m in sim.item_view()["mods"]}


def test_rarities(kb):
    sim, _ = I.load(kb, _text("Sapphire Ring", "Rings", rarity="Normal", implicit="+25% to Cold Resistance (implicit)"))
    assert sim.rarity == "Normal" and not sim.mods and "Orb of Alchemy" in {a["id"] for a in sim.actions()}
    sim, _ = I.load(kb, _text("Sapphire Ring", "Rings", "+30% to Fire Resistance", rarity="Magic", ilvl=70))
    assert sim.rarity == "Magic" and sim.ilvl == 70 and "Orb of Augmentation" in {a["id"] for a in sim.actions()}


def test_fractured_mod_stays(kb):
    sim, _ = I.load(kb, _text("Sapphire Ring", "Rings", "+80 to maximum Life (fractured)", "+30% to Fire Resistance",
                              "+30% to Lightning Resistance"))
    sim.rng = random.Random(3)
    for _ in range(15):
        sim.act("Chaos Orb")
    assert "+80 to maximum Life" in [m["text"] for m in sim.item_view()["mods"]]


def test_unknown_and_crafted_mods(kb):
    text = _text("Sapphire Ring", "Rings", "+80 to maximum Life", "Does something odd", "+30% to Fire Resistance")
    sim, info = I.load(kb, text)
    assert sim is None and info["unknown_lines"] == ["Does something odd"] and len(info["options"]) == 2
    sim, _ = I.load(kb, text, info["options"][0]["id"])
    odd = next(m for m in sim.item_view()["mods"] if m["unknown"])
    assert odd["text"] == "Does something odd" and odd["tier"] is None
    chaos = next(a for a in sim.actions() if a["id"] == "Chaos Orb")
    assert S.WHITTLING not in chaos["omens"] and any("Approximate" in x for x in sim.assumptions())

    text = _text("Sapphire Ring", "Rings", "+80 to maximum Life", "18% increased Something (crafted)")
    _, info = I.load(kb, text)
    assert sorted(len(o["mods"]) for o in info["options"]) == [1, 2, 2]
    free = next(o for o in info["options"] if o["free"])
    sim, _ = I.load(kb, text, free["id"])
    assert sim.item_view()["extra_lines"] == ["18% increased Something"] and len(sim.mods) == 1


def test_fracture_marks_one_of_two_unknown_mods(kb):
    sim = S.Sim(kb, "Sapphire Ring", 82)
    sim.rarity = "Rare"
    sim.mods = [I._unknown("Prefix", frozenset(), (x,), False, False) for x in "abc"] + \
        [I._unknown("Suffix", frozenset(), ("d",), False, False)]
    sim.act("Fracturing Orb")
    assert sum(bool(m.get("frac")) for m in sim.mods) == 1


def test_sockets(kb):
    iron = "16% increased Physical Damage (rune)"
    sim, _ = I.load(kb, _text("Guardian Spear", "Spears", "23% increased Stun Duration", props="Sockets: S S",
                              implicit=iron))
    assert sim.sockets == 2
    if sim.runes[0] == "?":  # several augments give the same line: it is not guessed
        assert sim.rune_lines == ["16% increased Physical Damage"]
        with pytest.raises(ValueError):
            sim.socket(0, "Iron Rune")
    else:
        assert sim.runes == ["Iron Rune", None] and not sim.rune_lines
    sim, _ = I.load(kb, _text("Guardian Spear", "Spears", "23% increased Stun Duration", props="Sockets: S S"))
    assert sim.runes == [None, None]
    sim.socket(1, "Iron Rune")
    sim, _ = I.load(kb, _text("Guardian Spear", "Spears", "23% increased Stun Duration", props="Sockets: S",
                              implicit="77% increased Something (rune)"))
    assert sim.runes == ["?"] and sim.item_view()["extra_lines"] == ["77% increased Something"]


@pytest.mark.parametrize("text", [
    "hello", _text("Sapphire Ring", "Rings", "+80 to maximum Life", tail="Corrupted"),
    _text("Sapphire Ring", "Rings", "+80 to maximum Life", tail="Mirrored"),
    _text("Not A Base", "Rings", "+80 to maximum Life"), _text("Sapphire Ring", "Rings", "+80 to maximum Life", ilvl=0),
    _text("Sapphire Ring", "Rings", "aaa", "bbb", "ccc"),
    "Item Class: Stackable Currency\nRarity: Currency\nDivine Orb\n--------\nStack Size: 1/10\n",
])
def test_refused(kb, text):
    with pytest.raises(ValueError):
        I.load(kb, text)


def test_split_values():
    assert I._split(15, [(5, 8, True, 0, 0), (9, 12, True, 0, 0)]) is not None
    assert sum(I._split(20, [(5, 8, True, 0, 0), (9, 12, True, 0, 0)])) == 20
    assert I._split(21, [(5, 8, True, 0, 0), (9, 12, True, 0, 0)]) is None
    assert I._split(7.04, [(7, 7.9, True, 1, 0)]) == [7.04]
    assert I._split(30, [(20, 30, True, 0, 20)]) == [25]     # 25 with 20% more
    assert I._split(10, [(10, 10, False, 0, 0)] * 2) == [10, 10] == I._split(20, [(10, 10, False, 0, 0)] * 2)


@pytest.mark.parametrize("base,cls", [("Sapphire Ring", "Rings"), ("Guardian Spear", "Spears"),
                                      ("Rusted Cuirass", "Body Armours"), ("Dusk Amulet", "Amulets")])
def test_round_trip(kb, base, cls):
    """Craft random items, copy them like the game does, and load them: one of the choices is always the real item."""
    for seed in range(12):
        s = S.Sim(kb, base, 82)
        s.rng = random.Random(seed)
        s.act("Orb of Alchemy")
        if seed % 2 and "Exalted Orb" in {a["id"] for a in s.actions()}:
            s.act("Exalted Orb")
        if seed % 3 == 0 and s.catalysts:
            s.act("Flesh Catalyst")
        lines: dict[str, list[float]] = {}
        for m in s.mods:
            for part in S.shown(m["text"], m["vals"], s._scale(m)).split(" / "):
                key, bounds = Q.line_key(part)
                old = lines.get(key)
                lines[key] = [x + y[0] for x, y in zip(old, bounds)] if old else [y[0] for y in bounds]
        mods = []
        for key, vals in lines.items():
            it = iter(vals)
            mods.append("".join(f"{round(next(it), 2):g}" if c == "#" else c for c in key))
        text = _text(base, cls, *mods, props="Quality (Life Modifiers): +20%" if s.quality else "")
        sim, info = I.load(kb, text)
        assert not info["unknown_lines"], (seed, mods)
        sims = [sim] if sim else [I.load(kb, text, o["id"])[0] for o in info["options"]]
        real = sorted((m["type"], tuple(sorted(m["fams"]))) for m in s.mods)
        assert real in [sorted((m["type"], tuple(sorted(m["fams"]))) for m in x.mods) for x in sims], (seed, mods)


def test_web(kb_path, monkeypatch):
    from fastapi.testclient import TestClient

    from soe.prices import pricecheck as pc
    from soe.web import app as web

    c = TestClient(web.app)
    monkeypatch.setattr(pc, "HISTORY", [])
    assert c.post("/api/sim/import", json={"last": True}).status_code == 400
    pc.HISTORY.append({"raw": REAL_SPEAR})
    r = c.post("/api/sim/import", json={"last": True}).json()
    assert r["text"] == REAL_SPEAR and r["sim"]["base"] == "Guardian Spear" and r["sim"]["assumptions"]
    text = _text("Sapphire Ring", "Rings", "15% increased Rarity of Items found")
    r = c.post("/api/sim/import", json={"text": text}).json()
    assert "sim" not in r
    r = c.post("/api/sim/import", json={"text": text, "choice": r["options"][0]["id"]}).json()
    sid = r["sim"]["id"]
    assert c.post(f"/api/sim/{sid}/act", json={"action": "Exalted Orb"}).json()["history"]
    assert c.get(f"/api/sim/{sid}/step/0").json()["item"]["imported"]


def test_overlapping_tiers_are_not_stated_as_certain(kb):
    from soe.items.parse import parse
    from soe.prices import pricecheck as pc

    sim, _ = I.load(kb, REAL_SPEAR)
    mods = {m["text"]: m for m in sim.item_view()["mods"]}
    assert mods["Adds 24 to 36 Physical Damage"]["tier_unsure"]       # fits two tiers
    assert not mods["114% increased Physical Damage"]["tier_unsure"]  # fits one
    assert any("question mark" in x for x in sim.assumptions())
    it = parse(REAL_SPEAR)
    pc.annotate_tiers(it, kb)
    got = {m["text"]: (m["tier"], m.get("tier_to")) for m in it["mods"]}
    lo, hi = got["Adds 24 to 36 Physical Damage"]
    assert lo < hi and lo <= mods["Adds 24 to 36 Physical Damage"]["tier"] <= hi
    assert got["114% increased Physical Damage"] == (4, 4)
