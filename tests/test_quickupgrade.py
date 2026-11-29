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
