import pytest

from soe.items.parse import parse, pob_text, slots_for

RING = """Item Class: Rings
Rarity: Rare
Doom Loop
Sapphire Ring
--------
Requirements:
Level: 45
--------
Item Level: 79
--------
+20% to Cold Resistance (implicit)
--------
+120 to maximum Mana
+35% to Fire Resistance
Adds 3 to 7 Physical Damage to Attacks (desecrated)
--------
Corrupted
"""

ADVANCED = """Item Class: Body Armours
Rarity: Rare
Doom Shell
Expert Hexer's Robe
--------
Quality: +20% (augmented)
Energy Shield: 412 (augmented)
--------
Requirements:
Level: 65
Int: 121 (unmet)
--------
Sockets: S S
--------
Item Level: 81
--------
+15% to maximum Energy Shield (rune)
--------
{ Prefix Modifier "Seraphim's" (Tier: 1) — Defences, Energy Shield }
+98(91-110) to maximum Energy Shield
{ Suffix Modifier "of the Kaleidoscope" (Tier: 2) — Elemental, Resistance }
+12(11-13)% to all Elemental Resistances
"""

MAGIC = """Item Class: Rings
Rarity: Magic
Hale Sapphire Ring of the Whelpling
--------
Item Level: 30
--------
+20% to Cold Resistance (implicit)
--------
+25 to maximum Life
+8% to Lightning Resistance
"""

CURRENCY = """Item Class: Stackable Currency
Rarity: Currency
Divine Orb
--------
Stack Size: 3/20
--------
Randomises the numeric values of the random modifiers on an item
--------
Right click this item then left click a magic, rare or unique item to apply it.
"""

GEM = """Item Class: Skill Gems
Rarity: Gem
Spark
--------
Lightning, Spell, Projectile
Level: 18
Quality: +10%
--------
Requirements:
Level: 70
"""


def test_rare_ring():
    it = parse(RING)
    assert (it["class"], it["rarity"], it["name"], it["base"], it["ilvl"]) == ("Rings", "Rare", "Doom Loop",
                                                                                "Sapphire Ring", 79)
    assert it["corrupted"] and it["req"]["level"] == 45
    src = {m["text"]: m["source"] for m in it["mods"]}
    assert src == {"+20% to Cold Resistance": "implicit", "+120 to maximum Mana": "explicit",
                   "+35% to Fire Resistance": "explicit", "Adds 3 to 7 Physical Damage to Attacks": "desecrated"}
    assert slots_for(it) == ["Ring 1", "Ring 2"]
    txt = pob_text(it)
    assert "Implicits: 1\n+20% to Cold Resistance\n+120 to maximum Mana" in txt and txt.endswith("Corrupted")


def test_advanced_copy():
    it = parse(ADVANCED)
    assert it["quality"] == 20 and it["sockets"] == 2 and it["req"]["int"] == 121
    es = next(m for m in it["mods"] if "maximum Energy Shield" in m["text"] and m["source"] == "explicit")
    assert es["text"] == "+98 to maximum Energy Shield" and es["kind"] == "prefix" and es["tier"] == 1
    assert es["ranges"] == [[98, 91, 110]] and es["name"] == "Seraphim's"
    assert any(m["source"] == "rune" for m in it["mods"])
    assert slots_for(it) == ["Body Armour"]


def test_magic_currency_gem():
    it = parse(MAGIC)
    assert it["name"] == it["base"] == "Hale Sapphire Ring of the Whelpling" and len(it["mods"]) == 3
    cur = parse(CURRENCY)
    assert cur["rarity"] == "Currency" and cur["stack"] == 3 and cur["mods"] == []
    gem = parse(GEM)
    assert gem["rarity"] == "Gem" and gem["level"] == 18 and gem["quality"] == 10


def test_not_an_item():
    with pytest.raises(ValueError):
        parse("hello")
