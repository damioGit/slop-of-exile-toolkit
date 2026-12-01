"""The stash list: what the player copies, at today's prices."""
import pytest

from soe import stash


class Prices:
    rates = {"exalted": 100.0, "chaos": 20.0}
    p = {"chaos orb": 0.05, "exalted orb": 0.01, "headhunter": 40.0}

    def __init__(self, league="A"):
        self.league = league

    def price(self, name):
        v = self.p.get((name or "").lower())
        return {"name": name, "divine": v} if v is not None else None

    def fmt(self, div):
        return f"{div:.2f} div"


def cur(name, n):
    return f"Item Class: Stackable Currency\nRarity: Currency\n{name}\n--------\nStack Size: {n}/20"


UNIQUE = "Item Class: Belts\nRarity: Unique\nHeadhunter\nHeavy Belt\n--------\nItem Level: 80"
RARE = "Item Class: Rings\nRarity: Rare\nDoom Loop\nSapphire Ring\n--------\nItem Level: 80\n--------\n+20 to maximum Life"


@pytest.fixture()
def prices(tmp_path, monkeypatch):
    monkeypatch.setenv("SOE_STASH_FILE", str(tmp_path / "stash.json"))
    monkeypatch.setattr(stash, "_undo", [])
    return Prices()


def test_counting(prices):
    v = stash.add(cur("Chaos Orb", 10), prices)
    assert v["total"] == 0.5 and v["items"][0]["last"]
    assert stash.add(cur("Chaos Orb", 15), prices)["total"] == 0.75   # the same stack, now bigger
    assert stash.add(cur("Chaos Orb", 5), prices, add_up=True)["total"] == 1.0  # another stack
    v = stash.add(UNIQUE, prices)
    assert v["total"] == 41.0 and [r["name"] for r in v["items"]] == ["Headhunter", "Chaos Orb"]
    for bad in (RARE, cur("Unknown Orb", 3), UNIQUE + "\n--------\nUnidentified", "not an item"):
        with pytest.raises(ValueError):
            stash.add(bad, prices)
    assert stash.view(prices)["total"] == 41.0


def test_undo_quantities_and_leagues(prices):
    assert not stash.view(prices)["undo"]
    stash.add(cur("Chaos Orb", 10), prices)
    stash.set_qty("Chaos Orb", 4, prices)
    assert stash.set_qty("Chaos Orb", 0, prices)["items"] == []
    assert stash.undo(prices)["items"][0]["qty"] == 4
    other = Prices("B")  # every league has its own list and its own undo
    assert stash.view(other)["items"] == [] and not stash.view(other)["undo"]
    stash.add(cur("Exalted Orb", 10), other)
    stash.undo(prices)
    assert stash.view(prices)["items"][0]["qty"] == 10 and len(stash.view(other)["items"]) == 1
    stash.clear(prices)
    assert stash.undo(prices)["total"] == 0.5


def test_remembered_total_and_lost_price(prices, monkeypatch):
    stash.add(cur("Chaos Orb", 20), prices)
    assert stash.save_total(prices)["saved"]["divine"] == 1.0
    monkeypatch.setattr(Prices, "p", {"exalted orb": 0.01})
    v = stash.view(prices)  # still on the list, but with no price instead of a wrong one
    assert v["unpriced"] == 1 and v["total"] == 0 and v["items"][0]["text"] is None and v["saved"]["divine"] == 1.0


def test_only_the_players_own_copy_counts(monkeypatch):
    import sys
    import time
    import types

    from soe.desktop import app

    monkeypatch.setitem(sys.modules, "pyperclip", types.SimpleNamespace(paste=lambda: cur("Chaos Orb", 3)))
    monkeypatch.setattr(app, "game_in_front", lambda: True)
    sent = []
    d = app.Desktop()
    d.windows["stash"] = types.SimpleNamespace(evaluate_js=sent.append)

    def copied():
        sent.clear()
        d.player_copied()
        time.sleep(0.4)
        return len(sent)

    assert copied() == 0  # closed: the clipboard is not read
    d.panels_shown.add("stash")
    assert copied() == 1 and "Chaos Orb" in sent[0]
    with d._busy:  # the price check is copying
        assert copied() == 0
    d._own_copy = time.time()
    assert copied() == 0
    d._own_copy = 0
    monkeypatch.setattr(app, "game_in_front", lambda: False)
    assert copied() == 0
