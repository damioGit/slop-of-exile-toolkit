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
