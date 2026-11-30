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
    assert all(0 < o["chance"][0] == o["chance"][1] <= 100 for o in r["options"])  # one explanation: no ranges
    assert r["cases"] == 1 and not r["may_be_full"] and not r["unknown_lines"]
    only_suffix = W.analyse(kb, RING, "Preserved Collarbone", side="Suffix")
    assert {o["type"] for o in only_suffix["options"]} == {"Suffix"}


def test_rules(kb):
    with pytest.raises(ValueError):
        W.analyse(kb, RING.replace("Rarity: Rare", "Rarity: Magic"), "Preserved Collarbone")
    with pytest.raises(ValueError):
        W.analyse(kb, RING + "\nAdds 3 to 7 Physical Damage to Attacks (desecrated)", "Preserved Collarbone")


def _rare(base, cls, *mods, tail=""):
    return (f"Item Class: {cls}\nRarity: Rare\nTest Item\n{base}\n--------\nItem Level: 82\n--------\n"
            + "\n".join(mods) + (f"\n--------\n{tail}" if tail else ""))


SPEAR_SIX_LINES = ("60% increased Physical Damage", "+140 to Accuracy Rating", "Adds 6 to 178 Lightning Damage",
                   "Leeches 7.04% of Physical Damage as Life", "23% increased Stun Duration", "+30 to Dexterity")


def test_counts_mods_not_lines(kb):
    """Six lines with a hybrid are five mods: counting lines refused such an item."""
    r = W.analyse(kb, _rare("Guardian Spear", "Spears", *SPEAR_SIX_LINES), "Preserved Jawbone")
    assert r["sides"] == ["Prefix"] and {o["type"] for o in r["options"]} == {"Prefix"}
    with pytest.raises(ValueError):
        W.analyse(kb, _rare("Guardian Spear", "Spears", *SPEAR_SIX_LINES), "Preserved Jawbone", side="Suffix")


def test_ranges_and_maybe_full(kb):
    # rarity can be a prefix, a suffix, or both
    text = _rare("Sapphire Ring", "Rings", "15% increased Rarity of Items found", "+30% to Fire Resistance")
    r = W.analyse(kb, text, "Preserved Collarbone")
    assert r["cases"] > 1 and any(o["chance"][0] < o["chance"][1] for o in r["options"])
    full = _rare("Sapphire Ring", "Rings", "15% increased Rarity of Items found", "+30% to Fire Resistance",
                 "+30% to Cold Resistance", "+30% to Lightning Resistance", "+80 to maximum Life")
    r = W.analyse(kb, full, "Preserved Collarbone")
    assert r["sides"] == ["Prefix"]  # three resistances fill the suffixes, so rarity is the second prefix


def test_special_bases_and_unknown_mods(kb):
    life = ("+80 to maximum Life", "+100 to maximum Mana", "40% increased Evasion Rating")
    r = W.analyse(kb, _rare("Dusk Amulet", "Amulets", *life), "Preserved Collarbone", side="Prefix")
    assert r["limits"] == {"Prefix": 4, "Suffix": 2} and r["sides"] == ["Prefix"]  # a fourth prefix fits
    with pytest.raises(ValueError):
        W.analyse(kb, _rare("Gold Amulet", "Amulets", *life), "Preserved Collarbone", side="Prefix")
    r = W.analyse(kb, _rare("Sapphire Ring", "Rings", "+80 to maximum Life", "Does something nobody knows"),
                  "Preserved Collarbone")
    assert r["unknown_lines"] == ["Does something nobody knows"]
    with pytest.raises(ValueError):
        W.analyse(kb, _rare("Sapphire Ring", "Rings", "+80 to maximum Life", tail="Corrupted"), "Preserved Collarbone")
    with pytest.raises(ValueError):
        W.analyse(kb, _rare("Sapphire Ring", "Rings", "aaa", "bbb", "ccc"), "Preserved Collarbone")
