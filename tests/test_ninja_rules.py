"""poe.ninja's rules for apps: economy endpoints only, the league from /economy/leagues, ETag, back off on refusal."""
import io
import json
import urllib.error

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
