"""poe.ninja's rules for apps: economy endpoints only, the league from /economy/leagues, ETag, back off on refusal."""
import io
import json
import urllib.error

import pytest

from soe.prices import ninja


def _http(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b""))


def test_league_etag_and_backoff(tmp_path, monkeypatch):
    calls = []

    def fake_get(url, timeout=20, etag=None):
        calls.append((url, etag))
        if url.endswith("/economy/leagues"):
            return [{"id": "runesofaldur", "name": "Runes of Aldur"}, {"id": "standard", "name": "Standard"}], None
        if etag == "abc":
            raise ninja.NotModified()
        return {"core": {"rates": {"exalted": 500}}, "items": [{"id": "div", "name": "Divine Orb"}],
                "lines": [{"id": "div", "primaryValue": 1}]}, "abc"

    monkeypatch.setattr(ninja, "_get", fake_get)
    monkeypatch.delenv("SOE_LEAGUE", raising=False)  # the tests pin a league; here it must be looked up
    p = ninja.Prices(cache_dir=tmp_path, ttl=0)
    assert p.league == "Runes of Aldur" and p.league_id == "runesofaldur"
    assert p._load("exchange", "Currency")["lines"][0]["primaryValue"] == 1
    assert "league=runesofaldur" in calls[-1][0] and calls[-1][1] is None
    assert p._load("exchange", "Currency")["lines"][0]["primaryValue"] == 1  # 304: the saved copy
    assert calls[-1][1] == "abc"
    assert not any("index-state" in u or "/builds/" in u for u, _ in calls)

    def refused(url, timeout=20, etag=None):
        calls.append((url, etag))
        raise _http(403)

    monkeypatch.setattr(ninja, "_get", refused)
    n = len(calls)
    p._load("exchange", "Essences")
    assert p.blocked() and json.loads((tmp_path / "_blocked.json").read_text())["code"] == 403
    p._load("exchange", "Runes")  # while blocked: no request at all
    assert len(calls) == n + 1


def test_player_picks_the_league(tmp_path, monkeypatch):
    import gzip
    import time

    from soe.prices import pricecheck as pc

    monkeypatch.delenv("SOE_LEAGUE", raising=False)
    monkeypatch.setenv("SOE_PRICES_DIR", str(tmp_path))
    monkeypatch.setenv("SOE_PRICES_OFFLINE", "1")
    monkeypatch.setenv("SOE_PRICE_SETTINGS", str(tmp_path / "user" / "prices.json"))
    monkeypatch.setattr(ninja, "_default", None)
    (tmp_path / "cx").mkdir()
    names = ["New"] * 5 + ["Old"] * 2 + ["Standard"] * 9 + ["HC New"] * 8 + ["Friends (PL12)"] * 9
    (tmp_path / "cx" / "3600.json.gz").write_bytes(gzip.compress(json.dumps(
        {"markets": [{"league": n} for n in names]}).encode()))
    state = {"league": "Old", "id": "old", "at": time.time() - 9 * 86400, "ids": {"New": "newid"}}
    (tmp_path / "_league.json").write_text(json.dumps(state))

    old = ninja.default_prices()
    info = old.league_info()
    assert info["league"] == "Old" and not info["chosen"] and info["busier"] == "New"
    with pytest.raises(ValueError):
        ninja.choose_league("No such league")
    info = ninja.choose_league("New")
    p = ninja.default_prices()
    assert p is not old and info["chosen"] and info["busier"] is None and (p.league, p.league_id) == ("New", "newid")
    monkeypatch.setattr(ninja, "_default", None)  # the next start
    assert ninja.default_prices().league == "New"
    assert ninja.choose_league(None)["league"] == "Old"

    (tmp_path / "_league.json").write_text(json.dumps({**state, "at": time.time()}))
    assert ninja.default_prices().league_info()["busier"] is None  # poe.ninja answered recently: trust it

    # a price from one league is never shown in another
    seen = []
    monkeypatch.setattr(pc, "_ninja", lambda item, prices: seen.append(prices.league) or {"text": prices.league, "divine": 1})
    text = "Item Class: Stackable Currency\nRarity: Currency\nLeague Test Orb\n--------\nStack Size: 1/20"
    assert pc.check(text, use_trade=False)["price"]["text"] == "Old"
    ninja.choose_league("New")
    assert pc.check(text, use_trade=False)["price"]["text"] == "New" and seen == ["Old", "New"]
    monkeypatch.setattr(ninja, "_default", None)


def test_price_status_is_not_fooled_by_the_refusal_note(tmp_path, monkeypatch):
    import os
    import time

    from soe.pipeline import autoupdate

    monkeypatch.setenv("SOE_PRICES_DIR", str(tmp_path))
    monkeypatch.setattr(ninja, "_default", None)
    folder = tmp_path / "Test_League"
    folder.mkdir()
    (folder / "exchange-Currency.json").write_text("{}")
    os.utime(folder / "exchange-Currency.json", (time.time() - 3 * 86400,) * 2)
    (tmp_path / "_blocked.json").write_text(json.dumps({"until": time.time() + 3600}))
    r = autoupdate.price_ages()
    assert r["ninja_old"] and r["ninja_blocked"] and r["ggg"] is None and r["old"]
    (tmp_path / "cx").mkdir()
    (tmp_path / "cx" / f"{int(time.time()) // 3600 * 3600 - 3600}.json.gz").write_bytes(b"")
    r = autoupdate.price_ages()  # GGG's prices are fresh; the player can do nothing about the refusal
    assert not r["ggg_old"] and r["ninja_old"] and not r["old"]
    monkeypatch.setattr(ninja, "_default", None)


def test_own_prices_win_in_their_league(tmp_path, monkeypatch):
    monkeypatch.setenv("SOE_PRICE_OVERRIDES", str(tmp_path / "own.json"))
    p = ninja.Prices(league="A", offline=True, cache_dir=tmp_path)
    p._index = {"chaos orb": {"name": "Chaos Orb", "divine": 0.05, "source": "GGG exchange"}}
    p._built_at = 9e12
    p.rates = {"exalted": 400.0, "chaos": 20.0}
    assert p.price("Chaos Orb")["source"] == "GGG exchange"
    r = p.set_override("chaos orb", 0.1)
    assert (r["name"], r["divine"], r["source"], r["market_divine"]) == ("Chaos Orb", 0.1, "player", 0.05)
    assert p.set_override("Made Up Thing", 2)["source"] == "player"  # an item no market lists
    for bad in (-1, float("nan"), 1e9):
        with pytest.raises(ValueError):
            p.set_override("Chaos Orb", bad)
    other = ninja.Prices(league="B", offline=True, cache_dir=tmp_path)
    other._index, other._built_at, other.rates = dict(p._index), 9e12, p.rates
    assert other.price("Chaos Orb")["divine"] == 0.05  # another league keeps the market's price
    assert p.set_override("Chaos Orb", None)["source"] == "GGG exchange" and len(p.overrides()) == 1

