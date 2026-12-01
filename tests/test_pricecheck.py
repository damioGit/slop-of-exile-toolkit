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


def _spear_ids():
    return {"leeches #% of physical damage as life": {"explicit": "explicit.leech"},
            "#% increased physical damage": {"explicit": "explicit.phys", "augment": "rune.phys"},
            "companions have #% increased attack speed": {"explicit": "explicit.comp"},
            "#% increased stun duration": {"explicit": "explicit.stun"}}


def test_own_filters(monkeypatch):
    import pytest
    from soe.items.parse import parse

    pc._CACHE.clear()
    monkeypatch.setattr(pc.trade, "stat_ids", _spear_ids)
    it = parse(SPEAR)
    rows = pc.options(it)["rows"]
    by_text = {r["text"]: i for i, r in enumerate(rows)}
    assert [r["id"] for r in rows[:2]] == ["pdps", "edps"] and rows[0]["on"]
    rune = rows[by_text["18% increased Physical Damage"]]
    assert rune["id"] == "rune.phys" and not rune["on"]               # runes can be searched, but start off
    assert not rows[by_text["114% increased Physical Damage"]]["on"]  # already inside the DPS

    calls = []

    def fake(url, body=None, tries=3):
        calls.append(body)
        return {"id": "Q", "result": [], "total": 0}

    monkeypatch.setattr(pc.trade, "_req", fake)
    search = {"use_base": False, "need": 1, "rows": [
        {"i": 0, "min": 300}, {"i": by_text["Leeches 7.04% of Physical Damage as Life"], "min": 6.5},
        {"i": by_text["23% increased Stun Duration"], "min": None}]}
    p = pc.check(SPEAR, prices=FakePrices(), search=search)["price"]
    assert len(calls) == 1 and p["custom"] and not p["loosened"]  # the player's filters are never loosened
    q = calls[0]["query"]
    assert q["filters"]["type_filters"]["filters"]["category"] == {"option": "weapon.spear"}
    assert "type" not in q and q["filters"]["equipment_filters"]["filters"] == {"pdps": {"min": 300}}
    assert q["stats"] == [{"type": "count", "value": {"min": 1},
                           "filters": [{"id": "explicit.leech", "value": {"min": 6.5}}, {"id": "explicit.stun"}]}]
    for bad in ([{"i": 99}], [{"i": -1}], [{"i": "0"}], [{"i": True}], [{"i": 0, "min": "300"}]):
        with pytest.raises(ValueError):
            pc.apply_search(it, {"rows": bad})
    with pytest.raises(ValueError):
        pc.check(CURRENCY, prices=FakePrices(), search=search)


def test_categories_and_bases(monkeypatch):
    from soe.items.parse import parse

    for cls, cat in {"Spears": "weapon.spear", "Quarterstaves": "weapon.warstaff", "Staves": "weapon.staff",
                     "Foci": "armour.focus", "Jewels": "jewel", "Body Armours": "armour.chest",
                     "Crossbows": "weapon.crossbow", "Bows": "weapon.bow"}.items():
        assert pc._category(cls) == cat
    assert pc._category(None) is None and pc._category("Something New") is None
    spear, ring = parse(SPEAR), parse(RING)
    assert "type" not in pc._query(spear, None, [])["query"]  # a rare weapon: every base of its class
    assert pc._query(ring, None, [])["query"]["type"] == "Sapphire Ring"
    spear["class"] = "Something New"  # unknown class: never search every item in the game
    q = pc._query(spear, None, [], choice={"use_base": False, "need": 1, "dps": {}})["query"]
    assert q["type"] == "Guardian Spear"


def test_tiers_from_the_pool(kb_path):
    from soe.items.parse import parse
    from soe.kb.query import KB

    it = parse(SPEAR)
    pc.annotate_tiers(it, KB(kb_path))
    m = {x["text"]: x for x in it["mods"]}
    leech = m["Leeches 7.04% of Physical Damage as Life"]
    assert 1 < leech["tier"] <= leech["tiers"] and leech["kind"] == "suffix" and "(7-7.9)" in leech["tier_text"]
    assert m["18% increased Physical Damage"]["tier"] is None  # a rune has no tier


def test_valuable_rules(tmp_path, monkeypatch):
    from soe.prices import rules

    monkeypatch.setenv("SOE_PRICE_RULES", str(tmp_path / "r.json"))
    rules.toggle("30% increased Movement Speed")
    assert rules.matches("35% increased Movement Speed") and not rules.matches("25% increased Movement Speed")
    assert not rules.matches("35% increased Attack Speed")
    rules.toggle("25% increased Movement Speed")  # a lower roll moves the limit down
    assert rules.matches("25% increased Movement Speed")
    rules.toggle("35% increased Movement Speed")  # a roll that already counts removes the rule
    assert rules.load() == {}


def test_at_max_quality():
    weapon = {"quality": 0, "props": {"Physical Damage": "100-200", "Attacks per Second": "2.00", "Fire Damage": "50-50"}}
    r = {x["now"]: x["then"] for x in pc.at_max_quality(weapon)}
    assert r == {300: 360, 400: 460}  # elemental damage does not grow
    assert pc.at_max_quality({**weapon, "quality": 10})[0]["then"] == round(300 * 120 / 110)
    for change in ({"corrupted": True}, {"quality": 20}, {"unidentified": True}, {"props": {}}):
        assert pc.at_max_quality({**weapon, **change}) == []
    armour = {"quality": None, "props": {"Armour": "500 (augmented)", "Energy Shield": "100"}}
    assert [x["then"] for x in pc.at_max_quality(armour)] == [600, 120]


def test_history_keeps_filters_and_quick_looks_stay_out(monkeypatch):
    pc.HISTORY.clear()
    r = pc.check(CURRENCY, prices=FakePrices(), keep=False, use_trade=False)
    assert r["price"] and pc.HISTORY == [] and set(r["rates"]) == {"exalted", "chaos"}
    pc.check(CURRENCY, prices=FakePrices())
    assert pc.HISTORY[0]["search"] is None
    # a quick look at gear finds nothing, and the full check after it still searches on trade
    ring = RING.replace("Doom Loop", "Quick Look")
    calls = []
    monkeypatch.setattr(pc, "_trade", lambda *a, **k: calls.append(1) or {"source": "trade", "divine": 1, "text": "1 div"})
    assert "trade" in pc.check(ring, prices=FakePrices(), keep=False, use_trade=False)["price"]["note"] and not calls
    assert pc.check(ring, prices=FakePrices())["price"]["source"] == "trade" and calls
