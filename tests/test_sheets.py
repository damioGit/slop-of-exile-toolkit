"""Cheat sheets: parsing poe2db's pages (made-up text in their markup), saving, prices and marks."""
import json
import time
import urllib.error

import pytest

from soe.kb import poe2db, sheets as S


def tab(name, body):
    return f'<div id="{name}" class="tab-pane fade">{body}</div>'


def cell(body):
    return f'<div class="col"><div><div class="flex-shrink-0"></div><div class="flex-grow-1 ms-2">{body}</div></div></div>'


TRIAL = (
    tab("Boon", cell('[UNUSED]<div>Minor Boons</div><div class="explicitMod">Old</div>') + cell('Good Thing<div>Minor Boons</div><div class="explicitMod">50% more <span class="K" data-hover="x">Armour</span> &amp; Evasion</div>'))
    + tab("Affliction", cell('Bad Thing<div>Major Afflictions</div><div class="explicitMod">You have no Armour<br>at all</div>'))
    + tab("Pledges", cell('Pledge<div class="text-lightning">Open it</div><div class="item_prophecy">Take {0} Damage</div>') + cell("InternalNameOnly</div>"))
    + tab("Floors", cell("Test One<br/>Contains a boss"))
    + tab("Rooms", "".join(cell(f'Key<br/>Floor: Test {n}<br/><span class="explicitMod">Awards a Key</span>') for n in ("One", "Two", "One")))
    + tab("RelicInventory", "<table><tbody><tr><td>0</td><td>1</td><td>Do it</td></tr></tbody></table>"))
EXPEDITION = tab("RemnantMod", "<thead><tr><th>x</th></tr></thead><tbody>" + "<tr><td>1</td><td>Suffix</td><td><span>20</span>% more<br>packs</td></tr>" * 2 + "</tbody>")
LOGBOOK = (tab("Areas", "<tbody><tr><td>Isle</td><td><a>Den</a><br><a>Cave</a></td><td></td></tr></tbody>")
           + tab("ExpeditionLogbookMod", "<tbody><tr><td>68</td><td>Area has a boss</td><td>w</td></tr></tbody>"))


def recipe(name, level, *runes):
    return cell(f'<div><span><a>{name}</a> </span> <span class="default small">Lv{level}+</span></div><div>5 <a href="Economy_divine"></a></div><div>'
                + "".join(f'<a href="{r}_Rune"><img alt="x"/></a>' for r in runes) + "</div>")


RECIPES = (recipe("Chaos Orb x10", 10, "Fire", "Fire") + recipe("Big Reward", 70, "Blood_Moon", "Fire")) * 2 + cell("Something else")
RUNE = ('<div class="ItemRareSeparator"></div>Plain text</div>'
        '<div class="ItemRareSeparator"></div><<Icon>><rgb(1,2,3)>{Fire Rune}<br /><italic>{<rgb(1,2,3)>{Monsters gain:}}}<br /> <rgb(4,5,6)>{More fire}</div>')


def test_parsing():
    d = S.parse_sekhemas(TRIAL)
    assert d["boons"] == [{"name": "Good Thing", "kind": "Minor Boons", "text": "50% more Armour & Evasion"}]
    assert d["afflictions"][0]["text"] == "You have no Armour\nat all"
    assert d["pledges"] == [{"name": "Pledge", "text": "Open it", "price": "Take ? Damage"}]  # no internal names
    assert d["rooms"] == [{"name": "Key", "text": "Awards a Key", "floors": ["Test One", "Test Two"]}]
    assert d["floors"] == [{"name": "Test One", "text": "Contains a boss"}]
    assert d["relic_slots"] == [{"x": 0, "y": 1, "unlock": "Do it"}]
    d = S.parse_expedition(EXPEDITION, LOGBOOK)
    assert d["remnants"] == [{"level": 1, "kind": "Suffix", "text": "20% more\npacks"}]
    assert d["sites"] == [{"name": "Isle", "areas": ["Den", "Cave"], "text": ""}]
    assert d["logbook"] == [{"text": "Area has a boss", "level": 68}]
    assert S.parse_recipes(RECIPES) == [{"name": "Chaos Orb x10", "level": 10, "runes": ["Fire", "Fire"]},
                                        {"name": "Big Reward", "level": 70, "runes": ["Blood Moon", "Fire"]}]
    assert S.parse_rune(RUNE) == {"who": "Monsters gain", "text": "More fire"} and S.parse_rune("nothing") is None
    assert all(not v for v in S.parse_sekhemas("<html>changed</html>").values())


@pytest.fixture()
def pages(tmp_path, monkeypatch):
    asked = []
    content = {"Trial_of_the_Sekhemas": TRIAL, "Expedition": EXPEDITION, "Expedition_Logbook": LOGBOOK,
               "Runeshape_Combinations": RECIPES, "Fire_Rune": RUNE}

    def page(name):
        asked.append(name)
        if name not in content:
            raise urllib.error.HTTPError("u", 404, "x", {}, None)
        return content[name]

    monkeypatch.setattr(poe2db, "DIR", tmp_path)
    monkeypatch.setattr(S, "_failed", {})
    monkeypatch.setattr(S, "_page", page)
    monkeypatch.setenv("SOE_POE2DB", "")
    return asked, content


def test_saved_for_a_week_and_kept_when_the_site_changes(pages, tmp_path, monkeypatch):
    asked, content = pages
    d = S.load("expedition")
    assert {r["name"]: r["text"] for r in d["runes"]} == {"Blood Moon": "", "Fire": "More fire"}  # a missing page is no error
    n = len(asked)
    assert S.load("expedition") == d and len(asked) == n
    f = tmp_path / "_sheet_sekhemas.json"
    assert S.load("sekhemas")["boons"]
    f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), "fetched": time.time() - 2 * poe2db.TTL}))
    content["Trial_of_the_Sekhemas"] = "<html>a bot check</html>"
    assert S.load("sekhemas")["boons"]  # the old copy, not an empty sheet
    n = len(asked)
    assert S.load("sekhemas")["boons"] and len(asked) == n  # and no new request right away
    monkeypatch.setenv("SOE_POE2DB", "offline")
    f.unlink()
    assert S.load("sekhemas") is None and len(asked) == n
    with pytest.raises(ValueError):
        S.load("../secret")


def test_prices_and_marks(tmp_path, monkeypatch):
    class Prices:
        league, rates = "A", {"exalted": 100.0, "chaos": 20.0}
        price = staticmethod(lambda n: {"divine": 0.05} if n == "Chaos Orb" else None)
        fmt = staticmethod(lambda d: f"{d:.2f} div")

    d = S.priced({"recipes": list(reversed(S.parse_recipes(RECIPES)))}, Prices())
    assert [(r["name"], r["divine"]) for r in d["recipes"]] == [("Chaos Orb x10", 0.5), ("Big Reward", None)]
    monkeypatch.setenv("SOE_MARKS_FILE", str(tmp_path / "m" / "marks.json"))
    assert S.marks() == {} and S.mark("boon:a", "good") == {"boon:a": "good"}
    assert S.mark("boon:a", "bad") == {"boon:a": "bad"} == S.marks() and S.mark("boon:a", None) == {}
    for bad in (("", "good"), ("x", "great"), ("x" * 301, "good")):
        with pytest.raises(ValueError):
            S.mark(*bad)
