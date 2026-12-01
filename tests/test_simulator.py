import random

import pytest

from soe.items import simulator as S


@pytest.fixture()
def sim(kb_path):
    from soe.kb.query import KB

    s = S.new(KB(kb_path), "Sapphire Ring", 82)
    s.rng = random.Random(7)
    return s


def test_steps_follow_the_rules(sim):
    assert {a["id"] for a in sim.actions()} >= {"Orb of Transmutation", "Orb of Alchemy"}
    with pytest.raises(ValueError):
        sim.act("Exalted Orb")  # not on a normal item
    sim.act("Orb of Transmutation")
    assert sim.rarity == "Magic" and len(sim.mods) == 1
    sim.act("Orb of Augmentation")
    assert len(sim.mods) == 2 and "Orb of Augmentation" not in {a["id"] for a in sim.actions()}
    c = sim.counts()
    assert c["Prefix"] <= 1 and c["Suffix"] <= 1  # magic: one of each
    sim.act("Regal Orb")
    assert sim.rarity == "Rare" and len(sim.mods) == 3
    while len(sim.mods) < 6:
        sim.act("Exalted Orb")
    c = sim.counts()
    assert c["Prefix"] == 3 and c["Suffix"] == 3
    assert "Exalted Orb" not in {a["id"] for a in sim.actions()}
    fams = [f for m in sim.mods for f in m["fams"]]
    assert len(fams) == len(set(fams))  # never two mods of one family


def test_side_omen_and_undo(sim):
    sim.act("Orb of Alchemy")
    before = list(sim.mods)
    if sim.counts()["Suffix"] < 3:
        sim.act("Exalted Orb", ["Omen of Dextral Exaltation"])
        new = [m for m in sim.mods if m not in before]
        assert new and new[0]["type"] == "Suffix"
        assert sim.spent["Omen of Dextral Exaltation"] == 1
    sim.undo()
    assert sim.mods == before and "Omen of Dextral Exaltation" not in sim.spent
    with pytest.raises(ValueError):
        sim.act("Exalted Orb", ["Omen of Light"])  # that omen does not go with an exalt


def test_desecration_reveal(sim):
    sim.act("Orb of Alchemy")
    while len(sim.mods) > 5:
        sim.act("Orb of Annulment")
    bone = next(a for a in sim.actions() if a["kind"] == "bone")
    sim.act(bone["id"], ["Omen of Abyssal Echoes"])
    assert sim.reveal and 1 <= len(sim.reveal["options"]) <= 3 and sim.actions() == []
    sim.choose(reroll=True)
    with pytest.raises(ValueError):
        sim.choose(reroll=True)  # one reroll per omen
    sim.choose(0)
    assert sim.reveal is None and sum(1 for m in sim.mods if m.get("des")) == 1
    assert not any(a["kind"] == "bone" for a in sim.actions())  # one desecrated mod per item


def test_advice_ranks_steps(sim):
    pool = {(t, g) for (t, g) in sim.groups}
    want = [w for w in ({"type": "Prefix", "group": "IncreasedLife"}, {"type": "Suffix", "group": "FireResistance"})
            if (w["type"], w["group"]) in pool]
    sim.set_wanted(want)
    sim.act("Orb of Transmutation")
    sim.act("Regal Orb")
    adv = sim.advice(sims=60)
    assert adv and all(0 <= a["gain_pct"] <= 100 and 0 <= a["lose_pct"] <= 100 for a in adv)
    assert all(a["of"] == len(want) for a in adv)
    v = sim.view(advice=False)
    assert v["rarity"] == "Rare" and len(v["history"]) == 2 and v["have"] is not None


def _make(kb_path, base, seed=7):
    from soe.kb.query import KB

    s = S.new(KB(kb_path), base, 82)
    s.rng = random.Random(seed)
    return s


def _ids(sim):
    return {a["id"] for a in sim.actions()}


def _fill(sim, n=6):
    sim.act("Orb of Alchemy")
    while len(sim.mods) < n:
        sim.act("Exalted Orb")


def test_rolls_and_rounding():
    rng = random.Random(1)
    for _ in range(200):
        a, b, c = S.roll("Adds (3-5) to (7.5-9) Damage, (-6--2)% less", rng)
        assert 3 <= a <= 5 and a == int(a) and 7.5 <= b <= 9 and round(b * 10) == b * 10 and -6 <= c <= -2
    assert {S.roll("(1-3)", rng)[0] for _ in range(100)} == {1, 2, 3}  # both ends can roll
    assert S.shown("+(20-30)% to Cold Resistance", [25]) == "+25% to Cold Resistance"
    assert S.shown("+(20-30)% to Cold Resistance", [25], 20) == "+30% to Cold Resistance"
    assert S.shown("+(1-9) to x", [9], 20) == "+10 to x"       # 10.8, rounded down
    assert S.shown("(1.0-2.5)%", [1.5], 20) == "1.8%"          # exact, no float error
    assert S.shown("(-9--1)", [-9], 20) == "-10"
    assert S.shown("no numbers", []) == "no numbers"


def test_divine_rolls_numbers_only(sim):
    _fill(sim)
    before, imp = list(sim.mods), sim.implicits
    sim.act("Divine Orb", [S.BLESSED])
    assert sim.mods == before and sim.implicits[0]["text"] == imp[0]["text"]
    sim.act("Fracturing Orb")
    frac = next(m for m in sim.mods if m.get("frac"))
    changed = False
    for _ in range(5):
        old = [m["vals"] for m in sim.mods]
        sim.act("Divine Orb")
        assert [m["text"] for m in sim.mods] == [m["text"] for m in before]
        assert next(m for m in sim.mods if m.get("frac"))["vals"] == frac["vals"]
        changed |= old != [m["vals"] for m in sim.mods]
    assert changed
    # rolling one item's mods never changes the shared pool
    assert all("vals" not in e for side in S.SIDES for e in sim.pool.entries[side])


def test_chaos_and_double_omens(sim):
    _fill(sim)
    pre = [m for m in sim.mods if m["type"] == "Prefix"]
    sim.act("Chaos Orb", ["Omen of Sinistral Erasure"])
    gone = [m for m in pre if not any(m is x for x in sim.mods)]
    assert len(gone) == 1 and len(sim.mods) == 6
    low = min(m["level"] for m in sim.mods)
    before = list(sim.mods)
    sim.act("Perfect Chaos Orb", [S.WHITTLING])
    gone = [m for m in before if not any(m is x for x in sim.mods)]
    new = [m for m in sim.mods if not any(m is x for x in before)]
    assert [m["level"] for m in gone] == [low] and all(m["level"] >= 50 for m in new)
    with pytest.raises(ValueError):
        sim.act("Chaos Orb", [S.WHITTLING, "Omen of Dextral Erasure"])  # no source says what the pair does
    sim.act("Orb of Annulment", [S.GREATER_ANNUL, "Omen of Dextral Annulment"])
    assert sim.counts() == {"Prefix": 3, "Suffix": 1}
    sim.act("Exalted Orb", [S.GREATER_EX, "Omen of Dextral Exaltation"])
    assert sim.counts() == {"Prefix": 3, "Suffix": 3}


def test_catalysts(sim):
    assert sim.implicits[0]["text"] == "+(20-30)% to Cold Resistance" and not sim.quality_item
    sim.implicits = [{**sim.implicits[0], "vals": [25.0]}]
    sim.act("Tul's Catalyst")
    v = sim.item_view()
    assert v["quality"] == 20 and v["implicits"][0]["text"] == "+30% to Cold Resistance" and v["implicits"][0]["enhanced"]
    sim.act("Xoph's Catalyst")  # replaces the other type
    v = sim.item_view()
    assert v["quality_type"] == "Xoph's Catalyst" and v["implicits"][0]["text"] == "+25% to Cold Resistance"
    assert "Xoph's Catalyst" not in _ids(sim) and "Tul's Catalyst" in _ids(sim)
    assert not sim.spent and sim.view(False)["uncounted"] == ["Tul's Catalyst", "Xoph's Catalyst"]
    assert any("20%" in x for x in sim.assumptions())
    sim.undo()
    assert sim.quality_type == "Tul's Catalyst"


def test_quality_sockets_and_augments(kb_path):
    spear = _make(kb_path, "Guardian Spear")
    assert not any("Catalyst" in x for x in _ids(spear))
    spear.act("Blacksmith's Whetstone")
    assert spear.quality == 20 and "Blacksmith's Whetstone" not in _ids(spear)
    assert spear.item_view()["quality_effect"]
    with pytest.raises(ValueError):
        spear.socket(0, "Desert Rune")  # no socket yet
    while "Artificer's Orb" in _ids(spear):
        spear.act("Artificer's Orb")
    assert spear.sockets == spear.max_sockets == 3
    spear.socket(0, "Desert Rune")
    assert "Fire Damage" in spear.item_view()["sockets"][0]["text"]
    spear.socket(0, "Iron Rune")
    assert spear.runes == ["Iron Rune", None, None] and spear.spent["Desert Rune"] == 1
    for i, name in ((True, "Iron Rune"), (3, "Iron Rune"), (-1, "Iron Rune"), (0, "Not A Rune")):
        with pytest.raises(ValueError):
            spear.socket(i, name)
    spear.undo()
    assert spear.runes[0] == "Desert Rune"
    body = _make(kb_path, "Rusted Cuirass")
    assert "Fire Resistance" in body.augments["Desert Rune"]["text"] and "Armourer's Scrap" in _ids(body)
    ring = _make(kb_path, "Sapphire Ring")
    assert not ring.augments and "Artificer's Orb" not in _ids(ring)


def test_vaal_outcomes(kb_path):
    spear = _make(kb_path, "Guardian Spear")
    assert "Vaal Orb" not in _ids(spear)  # what it does to a normal item is not documented
    _fill(spear)
    assert spear._outcomes([]) == ["nothing", "reroll", "enchant", "socket"]
    assert "nothing" not in spear._outcomes([S.CORRUPTION])
    with pytest.raises(ValueError):
        spear.act("Vaal Orb", [S.CORRUPTION], outcome="nothing")
    with pytest.raises(ValueError):
        spear.act("Exalted Orb", outcome="socket")
    while spear.sockets < spear.max_sockets:
        spear.act("Artificer's Orb")
    spear.act("Vaal Orb", outcome="socket")
    assert spear.sockets == spear.max_sockets + 1 and spear.corrupted and spear.actions() == []
    spear.socket(3, "Iron Rune")
    with pytest.raises(ValueError):
        spear.act("Divine Orb")
    spear.undo()
    spear.undo()
    assert not spear.corrupted and spear.sockets == spear.max_sockets
    before = list(spear.mods)
    spear.act("Vaal Orb", outcome="reroll")
    kept = sum(any(m is x for x in before) for m in spear.mods)
    assert 3 <= kept <= 5 and len(spear.mods) <= 6
    spear.undo()
    spear.act("Vaal Orb", outcome="enchant")
    e = spear.item_view()["enchants"]
    assert len(e) == 1 and "(" not in e[0]["text"] and spear.mods == before
    assert _make(kb_path, "Sapphire Ring").vaal_special is None


@pytest.mark.parametrize("seed", range(12))
def test_foresight_comes_true(kb_path, seed):
    sim = _make(kb_path, "Guardian Spear", seed)
    _fill(sim, 5)
    with pytest.raises(ValueError):
        sim.preview("Exalted Orb")  # needs the Lock
    sim.act(S.LOCK)
    assert S.LOCK not in _ids(sim)
    state = sim._snap()
    for action, omens in (("Chaos Orb", []), ("Exalted Orb", ["Omen of Sinistral Exaltation"]), ("Divine Orb", []),
                          ("Orb of Annulment", []), ("Fracturing Orb", []), ("Vaal Orb", []),
                          ("Vaal Orb", [S.CORRUPTION])):
        p = sim.preview(action, omens)
        assert p == sim.preview(action, omens) and sim._snap() == state  # looking changes nothing
        sim.act(action, omens)
        got = sim.item_view()
        assert got == p["item"] and not got["foreseeing"]
        sim.undo()
        assert sim.foresee is not None and sim.preview(action, omens) == p
    with pytest.raises(ValueError):
        sim.act("Vaal Orb", outcome="nothing")  # a foreseen result cannot be picked
    assert sim.advice() == []
    bone = next(a["id"] for a in sim.actions() if a["kind"] == "bone")
    assert sim.preview(bone)["item"] is None  # drawn later, at the Well of Souls


def test_replay_and_branch(sim):
    sim.act("Orb of Transmutation")
    one = sim.item_view()
    sim.act("Regal Orb")
    sim.act("Exalted Orb")
    end = sim.item_view()
    assert sim.step_view(0)["item"]["rarity"] == "Normal" and sim.step_view(0)["action"] is None
    assert sim.step_view(1)["item"] == one and sim.step_view(1)["action"] == "Orb of Transmutation"
    assert sim.step_view(3)["item"] == end and sim.item_view() == end
    for bad in (-1, 4, True, None, "1"):
        with pytest.raises(ValueError):
            sim.step_view(bad)
    b = sim.branch(1)
    assert b.id != sim.id and S.get(b.id) is b and b.item_view() == one and len(b.history) == 1
    assert dict(b.spent) == {"Orb of Transmutation": 1}
    b.act("Regal Orb")
    b.undo()
    b.undo()
    assert b.rarity == "Normal" and sim.item_view() == end and len(sim.history) == 3  # the first one is untouched
    assert b.spent is not sim.spent


def test_failed_step_changes_nothing(sim):
    sim.act("Orb of Alchemy")
    sim.mods = [{**m, "frac": True} for m in sim.mods]
    before = sim._snap()
    with pytest.raises(ValueError):
        sim.act("Chaos Orb")
    assert sim._snap() == before and len(sim.history) == 1


def test_works_without_rune_data(kb_path, monkeypatch):
    """A knowledge base from before schema 4 has no runes table and no socket limits."""
    import sqlite3

    from soe.kb.query import KB

    kb = KB(kb_path)
    real = kb._rows

    def rows(sql, args=()):
        if "FROM runes" in sql:
            raise sqlite3.OperationalError("no such table: runes")
        return real(sql, args)

    monkeypatch.setattr(kb, "_rows", rows)
    s = S.new(kb, "Guardian Spear", 82)
    assert s.augments == {} and "Orb of Alchemy" in _ids(s)
    assert s.view(False)["augments"] == []


def test_web_endpoints(kb_path, monkeypatch):
    from fastapi.testclient import TestClient

    from soe.web import app as web

    sim = _make(kb_path, "Guardian Spear")
    c = TestClient(web.app)
    url = f"/api/sim/{sim.id}"
    assert c.post(url + "/act", json={"action": "Orb of Alchemy"}).json()["rarity"] == "Rare"
    assert c.post(url + "/preview", json={"action": "Chaos Orb"}).status_code == 400
    c.post(url + "/act", json={"action": S.LOCK})
    p = c.post(url + "/preview", json={"action": "Chaos Orb"}).json()
    v = c.post(url + "/act", json={"action": "Chaos Orb"}).json()
    assert v["mods"] == p["item"]["mods"]
    assert c.get(url + "/step/1").json()["action"] == "Orb of Alchemy"
    assert c.get(url + "/step/99").status_code == 400 and c.get("/api/sim/nope/step/0").status_code == 404
    assert c.post(url + "/branch", json={"step": 1}).json()["id"] != sim.id
    c.post(url + "/act", json={"action": "Artificer's Orb"})
    v = c.post(url + "/socket", json={"index": 0, "name": "Iron Rune"}).json()
    assert v["sockets"][0]["name"] == "Iron Rune" and v["augments"] and v["assumptions"]
    v = c.post(url + "/act", json={"action": "Vaal Orb", "outcome": "enchant"}).json()
    assert v["corrupted"] and len(v["enchants"]) == 1 and v["actions"] == []


def test_family_tags_and_maximum_quality(sim):
    def mod(text, grp, side="Suffix"):
        return sim._rolled({"type": side, "text": text, "grp": grp, "fams": frozenset([grp]), "level": 1})

    attr = mod("+(25-25) to Strength, Dexterity or Intelligence", "Intelligence")
    sim.rarity, sim.mods = "Rare", [attr]
    sim.act("Adaptive Catalyst")  # this wording has no tags of its own: the family's are used
    assert sim.item_view()["mods"][0]["text"] == "+30 to Strength, Dexterity or Intelligence"
    assert "Adaptive Catalyst" not in _ids(sim)
    sim.mods = [attr, mod("+20% to Maximum Quality", "LocalMaximumQuality", "Prefix")]
    assert sim.max_quality() == 40 and "Adaptive Catalyst" in _ids(sim)
    sim.act("Adaptive Catalyst")
    assert sim.quality == 40 and "+35 to Strength" in [m["text"] for m in sim.item_view()["mods"]][1]


def test_changes_by_hand_are_steps(sim):
    e = sim.pool.entries["Prefix"][0]
    others = [x for x in sim.pool.entries["Prefix"] if not x["fams"] & e["fams"]]
    sim.add_mod("Prefix", e["grp"], e["tier"])
    assert sim.rarity == "Magic" and [m["grp"] for m in sim.mods] == [e["grp"]]
    with pytest.raises(ValueError):
        sim.add_mod("Prefix", e["grp"], e["tier"])  # one mod of a family
    second = others[0]
    sim.add_mod("Prefix", second["grp"], second["tier"])
    assert sim.rarity == "Rare" and len(sim.mods) == 2  # no room on a magic item
    used = e["fams"] | second["fams"]
    third = next(x for x in others if not x["fams"] & used)
    sim.add_mod("Prefix", third["grp"], third["tier"])
    used |= third["fams"]
    fourth = next(x for x in others if not x["fams"] & used)
    n = len(sim.history)
    for bad in (lambda: sim.add_mod("Prefix", fourth["grp"], fourth["tier"]), lambda: sim.add_mod("Middle", "x", 1),
                lambda: sim.add_mod("Prefix", "nothing", 1), lambda: sim.remove_mod(9), lambda: sim.remove_mod(True)):
        with pytest.raises(ValueError):
            bad()
    assert len(sim.history) == n and len(sim.mods) == 3 and not sim.spent  # free, and a refusal changes nothing
    shown = {m["i"]: m["group"] for m in sim.item_view()["mods"]}
    assert shown == {i: m["grp"] for i, m in enumerate(sim.mods)}  # the page removes by this number
    sim.remove_mod(1)
    assert [m["grp"] for m in sim.mods] == [e["grp"], third["grp"]]
    sim.undo()
    assert len(sim.mods) == 3 and sim.step_view(1)["item"]["rarity"] == "Magic"


def test_cost_from_here_and_picked_fracture(sim):
    sim.act("Orb of Alchemy")
    sim.clear_cost()
    assert not sim.spent
    sim.undo()
    assert sim.spent == {"Orb of Alchemy": 1}
    a = next(x for x in sim.actions() if x["kind"] == "fracture")
    assert [o["id"] for o in a["outcomes"]] == ["0", "1", "2", "3"]
    with pytest.raises(ValueError):
        sim.act("Fracturing Orb", outcome="4")
    with pytest.raises(ValueError):
        sim.act("Chaos Orb", outcome="0")
    grp = sim.mods[2]["grp"]
    sim.act("Fracturing Orb", outcome="2")
    assert [m["grp"] for m in sim.mods if m.get("frac")] == [grp]


def test_series_of_chaos_orbs(sim):
    sim.act("Orb of Alchemy")
    with pytest.raises(ValueError):
        sim.series("Chaos Orb")  # nothing wanted
    have = {m["grp"] for m in sim.mods}
    e = next(x for x in sim.pool.entries["Suffix"] if x["grp"] not in have)
    sim.set_wanted([{"group": e["grp"], "type": "Suffix", "min_level": 0}])
    before = (list(sim.mods), dict(sim.spent), len(sim.history))
    r = sim.series("Chaos Orb", trials=40)
    assert r["trials"] == 40 and 1 <= r["best"] <= r["median"] <= r["worst"] <= r["cap"]
    assert (list(sim.mods), dict(sim.spent), len(sim.history)) == before
    r = sim.series("Chaos Orb", trials=20, cap=1)  # nearly always not enough: no made-up number
    assert r["gave_up"] >= 11 and r["median"] is None and r["cost_divine"] is None
    for bad in ("Exalted Orb", "Orb of Transmutation"):
        with pytest.raises(ValueError):
            sim.series(bad)
