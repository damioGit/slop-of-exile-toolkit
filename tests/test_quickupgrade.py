from soe.prices import quickupgrade as Q


def test_amount():
    assert Q._amount("+10 to maximum Life") == 10
    assert Q._amount("Adds 10 to 20 Fire damage to Attacks") == 15
    assert Q._amount("Damage Penetrates 10% Elemental Resistances") == 10


def test_trade_weights(monkeypatch):
    monkeypatch.setattr(Q.trade, "stat_ids", lambda: {
        "# to maximum life": {"explicit": "explicit.life"},
        "#% to fire resistance": {"explicit": "explicit.fire"},
        "#% increased movement speed": {"explicit": "explicit.ms"},
    })
    rows = [
        {"stat": "+10 maximum Life", "line": "+10 to maximum Life", "score": 2.0},
        {"stat": "+10% Fire Resistance", "line": "+10% to Fire Resistance", "score": 1.0},
        {"stat": "10% increased Movement Speed", "line": "10% increased Movement Speed", "score": 4.0},
        {"stat": "Useless", "line": "+10 to maximum Mana", "score": 0.0},
    ]
    tw = Q.trade_weights(rows)
    assert [w["id"] for w in tw] == ["explicit.ms", "explicit.life", "explicit.fire"] and tw[0]["weight"] == 100
    # only stats that can roll on the slot (rings get no movement speed)
    tw = Q.trade_weights(rows, possible={"# to maximum life", "#% to fire resistance"})
    assert [w["id"] for w in tw] == ["explicit.life", "explicit.fire"]


def test_same_unique_and_rarity_searches(monkeypatch):
    import types

    import pytest

    import soe.optimize.stat_weights as SW
    import soe.prices as P

    item = {"raw": "Rarity: UNIQUE\nHeadhunter\nHeavy Belt\nCharm Slots: 2", "rarity": "UNIQUE",
            "name": "Headhunter, Heavy Belt", "base": "Heavy Belt"}
    session = types.SimpleNamespace(
        _need_build=lambda: None, item=lambda slot: item, base={},
        pob=types.SimpleNamespace(resolve_slot=lambda slot: slot),
        kb=types.SimpleNamespace(base=lambda name: {"name": name, "type": "Belt"}, mod_pool=lambda name: []))
    sent = []
    monkeypatch.setattr(P, "default_prices", lambda: types.SimpleNamespace(league="Test League"))
    monkeypatch.setattr(Q.trade, "_req", lambda url, body=None: sent.append(body) or {"result": [], "id": "x"})
    monkeypatch.setattr(Q.trade, "stat_ids", lambda: {"#% increased rarity of items found": {"explicit": "explicit.rar"}})

    Q.search(session, "Belt", budget_divine=5, same_unique=True, min_rarity=12)
    q = sent[0]["query"]
    assert (q["name"], q["type"]) == ("Headhunter", "Heavy Belt") and "type_filters" not in q["filters"]
    assert q["stats"] == [{"type": "and", "filters": [{"id": "explicit.rar", "value": {"min": 12.0}}]}]
    assert q["filters"]["trade_filters"]["filters"]["price"]["max"] == 5 and len(sent) == 1

    item["rarity"] = "RARE"
    with pytest.raises(Q.trade.TradeError):
        Q.search(session, "Belt", same_unique=True)
    sent.clear()
    monkeypatch.setattr(SW, "stat_weights", lambda *a, **k: {"weights": [{}]})
    monkeypatch.setattr(Q, "trade_weights", lambda *a, **k: [{"id": f"w{i}"} for i in range(6)])
    monkeypatch.setattr(Q.trade, "key_mods", lambda *a, **k: [])
    Q.search(session, "Belt", min_rarity=20)
    for body in sent:  # also when the search gets looser
        assert {"id": "explicit.rar", "value": {"min": 20.0}} in body["query"]["stats"][0]["filters"]
        assert body["query"]["filters"]["type_filters"]["filters"]["rarity"]["option"] == "nonunique"
