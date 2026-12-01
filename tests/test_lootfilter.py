import json

import pytest

from soe.items.parse import parse
from soe.lootfilter import service as S, tiers as T
from soe.lootfilter.filterfile import FilterFile

FILTER = """#######################################################
##### Currency
#######################################################

Show
  Class == "Stackable Currency"
  BaseType == "Divine Orb" "Mirror of Kalandra"
  SetFontSize 45
  SetTextColor 255 0 0 255
  PlayAlertSound 6 300

Show # rings get a border, then keep looking
  Class == "Rings"
  SetBorderColor 0 255 0
  Continue

Hide
  Class == "Rings"
  Rarity <= Magic
  # a comment inside a block
  ItemLevel < 75

Show
  Rarity == Rare
  BaseType "Ring"
  AreaLevel >= 65
  SetFontSize 38
"""


def item(text):
    it = parse(text)
    it["base_type"] = it["base"]
    return it


RING = """Item Class: Rings
Rarity: Magic
Hale Sapphire Ring
--------
Item Level: 50
--------
+20 to maximum Life"""
RARE = """Item Class: Rings
Rarity: Rare
Doom Loop
Sapphire Ring
--------
Item Level: 82
--------
+20 to maximum Life"""
DIVINE = """Item Class: Stackable Currency
Rarity: Currency
Divine Orb
--------
Stack Size: 1/20"""


def test_roundtrip_and_blocks():
    ff = FilterFile(FILTER)
    assert ff.text() == FILTER
    assert [b.kind for b in ff.blocks] == ["Show", "Show", "Hide", "Show"]
    assert ff.blocks[0].section == "Currency" and ff.blocks[1].cont
    assert ("ItemLevel", "<", ["75"]) in ff.blocks[2].conditions


def test_match_with_continue_and_operators():
    ff = FilterFile(FILTER)
    m = ff.match(item(DIVINE))
    assert m["block"] == 0 and m["style"]["SetFontSize"] == ["45"]
    m = ff.match(item(RING))
    assert m["kind"] == "Hide" and m["via"] == [1, 2] and m["style"]["SetBorderColor"] == ["0", "255", "0"]
    m = ff.match(item(RARE), area_level=80)
    assert m["block"] == 3 and m["style"]["SetBorderColor"] and m["style"]["SetFontSize"] == ["38"]
    m = ff.match(item(RARE))  # no area level: that condition is not checked and is listed
    assert m["block"] == 3 and m["unchecked"] == ["AreaLevel"]


def test_edit_block_text():
    ff = FilterFile(FILTER)
    b = ff.blocks[2]
    b.kind = "Show"
    b.set_action("SetFontSize", [40])
    b.dirty = True
    out = ff.text()
    assert "Show\n  Class == Rings\n  Rarity <= Magic\n  ItemLevel < 75\n  SetFontSize 40" in out
    assert FilterFile(out).blocks[2].kind == "Show"


class FakePrices:
    league = "Test League"

    def _load(self, kind, typ):
        if typ == "Currency":
            return {"items": [{"id": "d", "name": "Divine Orb"}, {"id": "c", "name": "Chaos Orb"},
                              {"id": "x", "name": "Scroll of Wisdom"}],
                    "lines": [{"id": "d", "primaryValue": 1.0}, {"id": "c", "primaryValue": 0.06},
                              {"id": "x", "primaryValue": 0.0001}]}
        if typ == "UniqueArmours":
            return {"lines": [{"name": "Temporalis", "baseType": "Silk Robe", "primaryValue": 30, "listingCount": 9},
                              {"name": "Corrupt", "baseType": "Iron Cuirass", "primaryValue": 99, "listingCount": 9,
                               "corrupted": True}]}
        return None


def test_tiers_section_and_copy(tmp_path, monkeypatch):
    (tmp_path / "mine.filter").write_text(FILTER, encoding="utf-8")
    monkeypatch.setattr(S, "SETTINGS", tmp_path / "lf.json")
    (tmp_path / "lf.json").write_text(json.dumps({"folder": str(tmp_path)}), encoding="utf-8")
    a = T.assign(FakePrices())
    assert a["currency"]["S"] == ["Divine Orb"] and a["currency"]["B"] == ["Chaos Orb"]
    assert a["uniques"]["S"] == ["Silk Robe"]  # the corrupted listing does not count
    r = S.make_copy("mine", FakePrices())
    copy = tmp_path / "mine (SoE).filter"
    assert r["file"] == copy.name and (tmp_path / "mine.filter").read_text(encoding="utf-8") == FILTER
    text = copy.read_text(encoding="utf-8")
    assert text.startswith(T.BEGIN) and text.count(T.BEGIN) == 1
    ff = FilterFile(text)
    m = ff.match(item(DIVINE))
    assert "SoE tier S" in ff.blocks[m["block"]].comment
    # an edit to the copy survives a refresh of the tiers
    S.edit("mine (SoE)", len(ff.blocks) - 1, {"kind": "Hide"})
    S.make_copy("mine", FakePrices())
    again = FilterFile(copy.read_text(encoding="utf-8"))
    assert again.blocks[-1].kind == "Hide" and copy.read_text(encoding="utf-8").count(T.BEGIN) == 1
    assert T.strip(copy.read_text(encoding="utf-8")).startswith("####")


def _folder(tmp_path, monkeypatch, **cfg):
    monkeypatch.setattr(S, "SETTINGS", tmp_path / "lf.json")
    monkeypatch.setattr(S, "_undo", {})
    (tmp_path / "lf.json").write_text(json.dumps({"folder": str(tmp_path), **cfg}), encoding="utf-8")


def test_undo_keeps_new_prices_and_outside_changes(tmp_path, monkeypatch):
    _folder(tmp_path, monkeypatch)
    (tmp_path / "mine.filter").write_text(FILTER, encoding="utf-8")
    S.make_copy("mine", FakePrices())
    name, copy = "mine (SoE)", tmp_path / "mine (SoE).filter"
    last = len(S.summary(name)["blocks"]) - 1
    r = S.edit(name, last, {"kind": "Hide"})
    assert (r["undo"], r["redo"]) == (1, 0)
    assert S.edit(name, last, {})["undo"] == 1  # nothing changed, nothing to undo

    class Later(FakePrices):
        league = "Later League"
    S.make_copy("mine", Later())  # the hourly refresh between the edit and the undo
    r = S.go_back(name)
    text = copy.read_text(encoding="utf-8")
    assert r["blocks"][-1]["kind"] == "Show" and (r["undo"], r["redo"]) == (0, 1)
    assert "Later League" in text and "Test League" not in text
    r = S.go_back(name, redo=True)
    assert r["blocks"][-1]["kind"] == "Hide" and (r["undo"], r["redo"]) == (1, 0)

    copy.write_text(copy.read_text(encoding="utf-8") + "\n# by hand", encoding="utf-8")
    assert S.summary(name)["undo"] == 0
    with pytest.raises(ValueError):
        S.go_back(name)
    assert copy.read_text(encoding="utf-8").endswith("# by hand")
    with pytest.raises(ValueError):
        S.go_back("mine")  # never the player's own filter


def test_edit_whole_section_leaves_price_tiers(tmp_path, monkeypatch):
    _folder(tmp_path, monkeypatch)
    (tmp_path / "mine.filter").write_text(FILTER, encoding="utf-8")
    S.make_copy("mine", FakePrices())
    before = S.summary("mine (SoE)")["blocks"]
    own = [b for b in before if not b["soe"]]
    r = S.edit("mine (SoE)", own[0]["i"], {"SetFontSize": [44]}, whole_section=True)
    assert all(b["style"]["font"] == 44 for b in r["blocks"] if b["section"] == "Currency" and not b["soe"])
    assert [b["style"] for b in r["blocks"] if b["soe"]] == [b["style"] for b in before if b["soe"]]
    assert r["undo"] == 1


def test_exceptional_sockets():
    sec, _ = T.section(FakePrices(), exceptional=True)
    ff = FilterFile(sec)
    armour = {"class": "Body Armours", "rarity": "Normal", "sockets": 3, "base": "X"}
    assert "exceptional" in ff.blocks[ff.match(armour)["block"]].comment
    for change in ({"sockets": 2}, {"corrupted": True}, {"rarity": "Unique"}):
        assert ff.match({**armour, **change})["block"] is None
    assert ff.match({**armour, "class": "Gloves", "sockets": 2})["block"] is not None
    assert "exceptional" not in T.section(FakePrices())[0]


def test_followed_filter_becomes_a_local_copy(tmp_path, monkeypatch):
    _folder(tmp_path, monkeypatch)
    d = tmp_path / "OnlineFilters"
    d.mkdir()
    (d / "abc123").write_text("#Online Item Filter\n#name:My/../Filter\n#hash:00\n" + FILTER, encoding="utf-8")
    (d / "plain.filter").write_text(FILTER, encoding="utf-8")  # a local file someone put there
    f = [x for x in S.files() if x.get("online")]
    assert [x["name"] for x in f] == ["My..Filter (online)"]
    r = S.make_copy(f[0]["name"], FakePrices())
    text = (tmp_path / r["file"]).read_text(encoding="utf-8")
    assert "#Online Item Filter" not in text and "#hash:" not in text and T.strip(text) == FILTER
    assert (d / "abc123").read_text(encoding="utf-8").startswith("#Online Item Filter")
    with pytest.raises(ValueError):
        S.load("../secret")
