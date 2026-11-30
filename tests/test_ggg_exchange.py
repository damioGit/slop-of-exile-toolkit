import json
import time

from soe.prices import ggg_exchange as G


def test_prices_from_hourly_digests(tmp_path):
    ex = G.Exchange(tmp_path, offline=True)
    (tmp_path / "cx").mkdir()
    (tmp_path / "cx" / "_names.json").write_text(json.dumps({
        G.DIVINE: "Divine Orb", G.EXALTED: "Exalted Orb", "Metadata/Items/Currency/CurrencyCorrupt": "Vaal Orb",
        "Metadata/Items/Omen/Light": "Omen of Light"}), encoding="utf-8")
    hour = int(time.time()) // 3600 * 3600 - 3600
    markets = [
        # 500 exalted for 1 divine
        {"league": "L", "market_pair": [G.EXALTED, G.DIVINE], "volume_traded": {G.EXALTED: 5000, G.DIVINE: 10},
         "lowest_ratio": {G.EXALTED: 500, G.DIVINE: 1}, "highest_ratio": {G.EXALTED: 500, G.DIVINE: 1}},
        # an omen for 7 divine
        {"league": "L", "market_pair": ["Metadata/Items/Omen/Light", G.DIVINE],
         "volume_traded": {"Metadata/Items/Omen/Light": 4, G.DIVINE: 28},
         "lowest_ratio": {"Metadata/Items/Omen/Light": 1, G.DIVINE: 6}, "highest_ratio": {"Metadata/Items/Omen/Light": 1, G.DIVINE: 8}},
        # a Vaal Orb only traded against exalted: 100 exalted each -> 0.2 divine
        {"league": "L", "market_pair": ["Metadata/Items/Currency/CurrencyCorrupt", G.EXALTED],
         "volume_traded": {"Metadata/Items/Currency/CurrencyCorrupt": 3, G.EXALTED: 300},
         "lowest_ratio": {"Metadata/Items/Currency/CurrencyCorrupt": 1, G.EXALTED: 100},
         "highest_ratio": {"Metadata/Items/Currency/CurrencyCorrupt": 1, G.EXALTED: 100}},
        {"league": "Other", "market_pair": [G.EXALTED, G.DIVINE], "volume_traded": {G.EXALTED: 1, G.DIVINE: 1},
         "lowest_ratio": {G.EXALTED: 1, G.DIVINE: 1}, "highest_ratio": {G.EXALTED: 1, G.DIVINE: 1}},
    ]
    (tmp_path / "cx" / f"{hour}.json").write_text(json.dumps({"ts": hour, "markets": markets}), encoding="utf-8")
    p = ex.prices("L")
    assert abs(p["Exalted Orb"]["divine"] - 0.002) < 1e-9 and p["Exalted Orb"]["volume"] == 5000
    assert p["Omen of Light"]["divine"] == 7 and p["Omen of Light"]["volume"] == 4
    assert abs(p["Vaal Orb"]["divine"] - 0.2) < 1e-9
    assert p["Divine Orb"]["divine"] == 1.0
    assert ex.refresh() == 0  # offline: no requests


A, B = "Metadata/Items/A", "Metadata/Items/B"


def _market(item, quote, n, paid, league="L"):
    r = {item: n, quote: paid}
    return {"league": league, "market_pair": [item, quote], "volume_traded": r, "lowest_ratio": r, "highest_ratio": r}


def _exchange(tmp_path, hours: dict, offline=True):
    """hours: hours ago -> markets"""
    d = tmp_path / "cx"
    d.mkdir(exist_ok=True)
    (d / "_names.json").write_text(json.dumps({G.DIVINE: "Divine Orb", G.EXALTED: "Exalted Orb",
                                               G.CHAOS: "Chaos Orb", A: "Item A", B: "Item B"}), encoding="utf-8")
    ex = G.Exchange(tmp_path, offline=offline)
    now = int(time.time()) // 3600 * 3600
    for ago, markets in hours.items():
        ex._save(now - ago * 3600, {"ts": now - ago * 3600, "next": now - ago * 3600 + 3600, "markets": markets})
    return ex, now


def test_odd_trades_do_not_set_the_price(tmp_path):
    base = [_market(G.EXALTED, G.DIVINE, 5000, 10), _market(A, G.EXALTED, 100, 500)]  # A sells for 5 exalted
    hours = {h: base for h in range(1, 7)}
    hours[3] = base + [_market(A, G.DIVINE, 1, 1)]        # one for a whole divine, by mistake
    hours[4] = [base[0], _market(A, G.EXALTED, 2, 4000)]  # two for 2000 exalted each
    hours[5] = hours[6] = [base[0], _market(A, G.EXALTED, 900, 1)]  # stacks dumped for nothing
    ex, _ = _exchange(tmp_path, hours)
    p = ex.prices("L")["Item A"]
    assert abs(p["divine"] - 0.01) < 1e-9 and p["volume"] == 2102


def test_gaps_between_currencies(tmp_path):
    hour = [_market(G.EXALTED, G.DIVINE, 5000, 10), _market(G.CHAOS, G.DIVINE, 80, 10),
            _market(A, G.CHAOS, 20, 40), _market(A, G.DIVINE, 10, 5),  # 2 chaos (0.25 div) or 0.5 div
            _market(B, G.CHAOS, 1, 1), _market(B, G.DIVINE, 1, 1)]     # too few of them
    ex, _ = _exchange(tmp_path, {h: hour for h in range(1, 7)})
    g = ex.gaps("L")
    assert [x["name"] for x in g] == ["Item A"]
    g = g[0]
    assert (g["buy"], g["sell"], round(g["gap"])) == ("Chaos Orb", "Divine Orb", 100)
    assert g["buy_items"] == 120 and abs(g["turnover"] - 30) < 1e-9


def test_trend_needs_real_trades(tmp_path):
    hours = {}
    for h in range(1, 37):
        price = 1 if h > 18 else 2  # doubled in the last 18 hours
        hours[h] = [_market(G.EXALTED, G.DIVINE, 5000, 10), _market(A, G.DIVINE, 10, 10 * price)] + ([_market(B, G.DIVINE, 1, 1)] if h % 6 == 1 else [])
    for h in (1, 2, 3):  # another market of A, dearer and busier for a moment, is not mixed in
        hours[h].append(_market(A, G.EXALTED, 1000, 5_000_000))
    ex, _ = _exchange(tmp_path, hours)
    tr = ex.trends("L")
    assert "Item B" not in tr and round(tr["Item A"]["change"]) == 100 and tr["Item A"]["span"] == 18
    assert tr["Item A"]["spark"] == [1, 1, 1, 2, 2, 2]
    assert round(tr["Exalted Orb"]["change"]) == 0


def test_refresh_skips_the_unfinished_hour_and_packs_old_files(tmp_path, monkeypatch):
    ex, now = _exchange(tmp_path, {}, offline=False)
    d = tmp_path / "cx"
    old, empty = now - 5 * 3600, now - 4 * 3600
    (d / f"{old}.json").write_text(json.dumps({"ts": old, "next": old + 3600, "markets": [1]}))
    (d / f"{empty}.json").write_text(json.dumps({"ts": empty, "next": empty, "markets": []}))  # saved too early
    (d / f"{now - 200 * 3600}.json").write_text("{}")
    asked = []

    def fake(url, timeout=30):
        ts = int(url.rsplit("/", 1)[1])
        asked.append(ts)
        return {"next_change_id": ts if ts == now - 3600 else ts + 3600, "markets": []}

    monkeypatch.setattr(G, "_get", fake)
    ex.refresh()
    have = ex._files()
    assert all(p.suffix == ".gz" for p in have.values()) and G._read(have[old])["markets"] == [1]
    assert empty in asked and empty in have and old not in asked
    assert now - 3600 in asked and now - 3600 not in have  # not finished: asked for again next time
    assert now - 200 * 3600 not in have
    asked.clear()
    ex.refresh()
    assert asked == [now - 3600]  # every finished hour is asked for once
    monkeypatch.setattr(G, "_get", lambda url, timeout=30: {"next_change_id": int(url.rsplit("/", 1)[1]) + 3600,
                                                            "markets": []})
    assert ex.refresh() == 1 + G.BACKFILL  # the last hour, then some older ones
