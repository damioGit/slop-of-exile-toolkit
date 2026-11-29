import pytest

from soe.items import wellofsouls as W

RING = """Item Class: Rings
Rarity: Rare
Test Loop
Sapphire Ring
--------
Item Level: 82
--------
+20% to Cold Resistance (implicit)
--------
+(100-119) to maximum Life
+35% to Fire Resistance
+30% to Lightning Resistance"""


@pytest.fixture()
def kb(kb_path):
    from soe.kb.query import KB
    return KB(kb_path)


def test_mid_roll():
    assert W._mid("+(10-15) to maximum Life") == "+12 to maximum Life"
    assert W._mid("Adds (1-4) to (60-71) Lightning damage") == "Adds 2 to 66 Lightning damage"


def test_options_without_build(kb):
    assert W.bones_for(kb, RING) == ["Preserved Collarbone", "Ancient Collarbone"]
    r = W.analyse(kb, RING, "Preserved Collarbone")
    assert r["sides"] == ["Prefix", "Suffix"] and not r["measured"] and r["options"]
    groups = {o["group"] for o in r["options"]}
    assert "FireResistance" not in groups and "LightningResistance" not in groups  # families already on the item
    assert all(0 < o["chance_pct"] <= 100 for o in r["options"])
    only_suffix = W.analyse(kb, RING, "Preserved Collarbone", side="Suffix")
    assert {o["type"] for o in only_suffix["options"]} == {"Suffix"}


def test_rules(kb):
    with pytest.raises(ValueError):
        W.analyse(kb, RING.replace("Rarity: Rare", "Rarity: Magic"), "Preserved Collarbone")
    with pytest.raises(ValueError):
        W.analyse(kb, RING + "\nAdds 3 to 7 Physical Damage to Attacks (desecrated)", "Preserved Collarbone")
