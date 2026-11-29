from tests.test_parse import CURRENCY, RING

from soe.prices import pricecheck as pc


class FakePrices:
    league = "Test League"
    rates = {"exalted": 100.0, "chaos": 20.0}

    def price(self, name):
        table = {"divine orb": 1.0, "exalted orb": 0.01, "chaos orb": 0.05}
        d = table.get(name.lower())
        return {"name": name, "divine": d} if d is not None else None

    def fmt(self, div):
        return f"{div:.1f} div" if div >= 1 else f"{div * 100:.0f} ex"


def test_currency_from_ninja(monkeypatch):
    monkeypatch.setattr(pc.trade, "_req", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no trade call")))
    res = pc.check(CURRENCY, prices=FakePrices())
    p = res["price"]
    assert p["source"] == "poe.ninja" and p["qty"] == 3 and p["divine"] == 3.0
    assert res["build"] is None and pc.HISTORY[0]["name"] == "Divine Orb"


def test_rare_from_trade(monkeypatch):
    pc._CACHE.clear()
    monkeypatch.setattr(pc.trade, "stat_ids", lambda: {
        "# to maximum mana": {"explicit": "explicit.stat_mana"},
        "#% to fire resistance": {"explicit": "explicit.stat_fire"},
        "adds # to # physical damage to attacks": {"desecrated": "desecrated.stat_phys",
                                                    "explicit": "explicit.stat_phys"}})
    calls = []

    def fake(url, body=None, tries=3):
        calls.append((url, body))
        if "/search/" in url:
            return {"id": "Q1", "result": ["a", "b", "c", "d"], "total": 4}
        lst = [("divine", 2), ("exalted", 50), ("chaos", 4), ("exalted", 80)]
        return {"result": [{"listing": {"price": {"currency": c, "amount": a}, "account": {"online": True}},
                            "item": {"ilvl": 80}} for c, a in lst]}

    monkeypatch.setattr(pc.trade, "_req", fake)
    res = pc.check(RING, prices=FakePrices())
    p = res["price"]
    body = calls[0][1]["query"]
    assert body["type"] == "Sapphire Ring" and body["filters"]["misc_filters"]["filters"]["corrupted"]
    group = body["stats"][0]
    assert group["type"] == "count" and group["value"]["min"] == 2 and len(group["filters"]) == 3
    mana = next(f for f in group["filters"] if f["id"] == "explicit.stat_mana")
    assert mana["value"]["min"] == 102  # 85% of 120
    assert any(f["id"] == "desecrated.stat_phys" for f in group["filters"])  # desecrated mod uses its own id
    assert p["source"] == "trade" and p["found"] == 4 and p["min_text"] == "4 chaos"
    assert 0.2 <= p["divine"] <= 0.8 and p["link"].endswith("/Q1")
    # the same item again comes from the cache
    pc.check(RING, prices=FakePrices())
    assert len(calls) == 2 and len([h for h in pc.HISTORY if h["name"] == "Doom Loop"]) == 1


def test_not_an_item():
    import pytest
    with pytest.raises(ValueError):
        pc.check("just some chat text", prices=FakePrices())


SPEAR = """Item Class: Spears
Rarity: Rare
Dread Edge
Guardian Spear
--------
Spear
Quality: +20% (augmented)
Physical Damage: 173-320 (augmented)
Lightning Damage: 6-178 (augmented)
Critical Hit Chance: 5.00%
Attacks per Second: 1.74 (augmented)
--------
Requires: Level 75, 50 Str, 127 Dex
--------
Item Level: 81
--------
18% increased Physical Damage (rune)
--------
Grants Skill: Spear Throw
--------
114% increased Physical Damage
Adds 6 to 178 Lightning Damage
Leeches 7.04% of Physical Damage as Life
12% increased Attack Speed
Companions have 13% increased Attack Speed
Adds 24 to 36 Physical Damage (desecrated)
23% increased Stun Duration
"""


def test_weapon_uses_dps_filters(monkeypatch):
    from soe.items.parse import parse

    it = parse(SPEAR)
    assert it["props"]["type"] == "Spear" and it["props"]["Attacks per Second"] == "1.74"
    assert not any(m["text"] == "Spear" for m in it["mods"])
    pdps, edps = pc.weapon_dps(it)
    assert pdps == round(246.5 * 1.74, 1) and edps == round(92 * 1.74, 1)
    monkeypatch.setattr(pc.trade, "stat_ids", lambda: {
        "leeches #% of physical damage as life": {"explicit": "explicit.leech"},
        "#% increased physical damage": {"explicit": "explicit.phys"},
        "companions have #% increased attack speed": {"explicit": "explicit.comp"},
        "#% increased stun duration": {"explicit": "explicit.stun"}})
    filters, _ = pc.trade_filters(it)
    assert {f["id"] for f in filters} == {"explicit.leech", "explicit.comp", "explicit.stun"}  # damage mods -> DPS
    q = pc._query(it, None, filters)["query"]
    wf = q["filters"]["equipment_filters"]["filters"]
    assert wf["pdps"]["min"] == int(pdps * pc.ROLL) and wf["edps"]["min"] == int(edps * pc.ROLL)
    assert q["stats"][0]["type"] == "count" and q["stats"][0]["value"]["min"] == 2
