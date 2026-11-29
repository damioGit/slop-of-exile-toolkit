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
