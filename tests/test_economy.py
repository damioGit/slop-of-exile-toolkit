from soe.prices import economy as E


class FakePrices:
    league = "Test League"
    rates = {"exalted": 100.0, "chaos": 20.0}

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self._idx = {"divine orb": {"name": "Divine Orb", "divine": 1.0}, "chaos orb": {"name": "Chaos Orb", "divine": 0.05}}

    def _file(self, kind, typ):
        return self.tmp / f"{kind}-{typ}.json"

    def _load(self, kind, typ):
        if kind == "exchange" and typ == "Currency":
            return {"items": [{"id": "divine", "name": "Divine Orb", "image": "/gen/image/x.png"},
                              {"id": "chaos", "name": "Chaos Orb", "image": "/gen/image/c.png"}],
                    "lines": [{"id": "divine", "primaryValue": 1.0, "volumePrimaryValue": 500,
                               "sparkline": {"totalChange": 3.0, "data": [0, 1, 3]}},
                              {"id": "chaos", "primaryValue": 0.05, "volumePrimaryValue": 2,
                               "sparkline": {"totalChange": -40.0, "data": [0, -20, -40]}}]}
        if kind == "stash" and typ == "UniqueArmours":
            return {"lines": [{"name": "Temporalis", "baseType": "Silk Robe", "primaryValue": 30, "listingCount": 40,
                               "sparkLine": {"totalChange": 50.0, "data": [0, 20, 50]}, "icon": "https://x/i.png"},
                              {"name": "Cheap", "baseType": "Robe", "primaryValue": 0.01, "listingCount": 99,
                               "sparkLine": {"totalChange": 500.0, "data": [0, 500]}}]}
        return None

    @property
    def index(self):
        return self._idx

    def price(self, name):
        return self._idx.get(name.lower())

    def fmt(self, div):
        return f"{div:.1f} div" if div >= 1 else f"{div * 100:.0f} ex"


def test_table_and_movers(tmp_path):
    p = FakePrices(tmp_path)
    cur = E.table(p, "Currency")
    assert [r["name"] for r in cur] == ["Divine Orb", "Chaos Orb"]
    assert cur[0]["image"].startswith("https://web.poecdn.com/") and cur[0]["liquid"] and not cur[1]["liquid"]
    m = E.movers(p)
    assert [r["name"] for r in m["rising"]] == ["Temporalis", "Divine Orb"]  # "Cheap" is under the price floor
    assert m["falling"] == []  # Chaos Orb fell but hardly trades


def test_daily_snapshot(tmp_path):
    p = FakePrices(tmp_path)
    assert E.snapshot(p) and not E.snapshot(p)  # once a day
    h = E.history(p, "Divine Orb")
    assert len(h["days"]) == 1 and h["days"][0]["divine"] == 1.0


def test_trend_comes_from_the_source_of_the_price(tmp_path, monkeypatch):
    p = FakePrices(tmp_path)
    p._idx = {"divine orb": {"name": "Divine Orb", "divine": 1.0, "type": "Currency"},
              "chaos orb": {"name": "Chaos Orb", "divine": 0.05, "type": "Currency", "source": "GGG exchange"},
              "temporalis": {"name": "Temporalis", "divine": 30, "type": "UniqueArmours"},
              "odd": {"name": "Odd", "divine": 1, "type": "Exchange", "source": "GGG exchange"}}
    ggg = {"Chaos Orb": {"spark": [1, None, 2], "change": 100.0, "span": 12}}
    monkeypatch.setattr(E, "_ggg_trends", lambda prices: ggg)
    r = E.trend(p, "Chaos Orb")
    assert r["source"] == "GGG exchange" and r["unit"] == "divine" and r["points"] == [1, None, 2] and r["span"] == 12
    r = E.trend(p, "Temporalis")
    assert r["source"] == "poe.ninja" and r["unit"] == "percent" and r["change"] == 50.0
    assert [E.trend(p, n) for n in ("Divine Orb", "Odd", "Not an item")] == [None] * 3
    ggg.clear()  # too few trades on the exchange: poe.ninja's line, and it says so
    assert E.trend(p, "Chaos Orb")["source"] == "poe.ninja"
