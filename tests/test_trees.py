"""Tree data, atlas plans and .build files. The trees here are made up: the real data is never part of the repo."""
import json
import os
import time

import pytest

from soe import atlasplan as A
from soe import buildfile as B
from soe.kb import gametrees as G


def node(h, gid, **kw):
    return {"hash": h, "id": gid, "name": gid, "is_keystone": False, "is_notable": False, "stat_text": [], "stats": {}, **kw}


ATLAS = {
    "orbit_radii": [0, 100], "skills_per_orbit": [1, 4], "roots": [1, 5],
    "passives": {"1": node(1, "AtlasGenericStart", name=""),
                 "2": node(2, "a", stat_text=["10% more [Key|Maps]\nand [Bosses]"]),
                 "3": node(3, "b", is_notable=True, stats={"known_%": 250, "odd": 1, "not_translated": 1}),
                 "4": node(4, "c", is_keystone=True), "5": node(5, "AtlasBreachStart_"), "6": node(6, "d"),
                 "7": node(7, "icon only")},
    "groups": [{"x": 0, "y": 0, "passives": [
        {"hash": 1, "radius": 0, "position_clockwise": 0, "connections": [2]},
        {"hash": 2, "radius": 1, "position_clockwise": 0, "connections": [3, 1]},
        {"hash": 3, "radius": 1, "position_clockwise": 1, "connections": [4]},
        {"hash": 4, "radius": 1, "position_clockwise": 2, "connections": [1]},
        {"hash": 7, "radius": 0, "position_clockwise": 0, "connections": []}]},
        {"x": 900, "y": 0, "passives": [
            {"hash": 5, "radius": 0, "position_clockwise": 0, "connections": [6]},
            {"hash": 6, "radius": 1, "position_clockwise": 3, "connections": []}]}]}
TEXTS = [
    {"ids": ["known_%"], "English": [
        {"condition": [{"min": 1}], "format": ["+#"], "index_handlers": [["divide_by_one_hundred"]], "string": "{0}% to [X|Good]"},
        {"condition": [{"max": -1}], "format": ["#"], "index_handlers": [["negate"]], "string": "{0}% less"}]},
    {"ids": ["odd"], "English": [{"condition": [{}], "format": ["#"], "index_handlers": [["who_knows"]], "string": "{0}"}]}]


@pytest.fixture()
def trees(tmp_path, monkeypatch):
    monkeypatch.setenv("SOE_TREES_DIR", str(tmp_path))
    monkeypatch.setenv("SOE_ATLAS_FILE", str(tmp_path / "user" / "atlas.json"))
    monkeypatch.setattr(G, "_mem", {})
    monkeypatch.setattr(G, "_failed", {})
    (tmp_path / "atlas.json").write_text(json.dumps(ATLAS))
    (tmp_path / "texts.json").write_text(json.dumps(TEXTS))
    return G.atlas_trees()


def test_trees_texts_and_positions(trees):
    assert [(x["id"], len(x["nodes"])) for x in trees] == [("atlas", 4), ("breach", 2)]  # no icon-only nodes
    by = {n["h"]: n for n in trees[0]["nodes"]}
    assert by[2]["stats"] == ["10% more Maps", "and Bosses"] and (by[2]["x"], by[2]["y"]) == (0, -100)
    assert (by[3]["x"], by[3]["y"]) == (100, 0) and by[4]["kind"] == "keystone"
    # one stat translated, one that needs an unknown step and one with no translation: never shown half right
    assert by[3]["stats"] == ["+2.5% to Good"] and by[3]["unknown"] == 2
    assert len(trees[0]["edges"]) == 4  # a connection named from both sides is one line
    edge = {frozenset(e[:2]): e for e in trees[0]["edges"]}
    assert edge[frozenset((2, 3))][2:] == [0, 0] and len(edge[frozenset((1, 2))]) == 2  # along the circle, straight
    assert G._line(TEXTS[0], {"known_%": -5}) == "5% less" and G._line(TEXTS[0], {"known_%": 0}) is None


def test_fetching(tmp_path, monkeypatch):
    monkeypatch.setenv("SOE_TREES_DIR", str(tmp_path))
    monkeypatch.setattr(G, "_failed", {})
    with pytest.raises(G.NoData):
        G.raw("atlas")  # offline in tests
    calls = []

    def get(url):
        calls.append(url)
        return json.dumps(ATLAS).encode()

    monkeypatch.setenv("SOE_TREES", "")
    monkeypatch.setattr(G, "_get", get)
    assert G.raw("atlas")["roots"] == [1, 5] and G.raw("atlas") and len(calls) == 1
    os.utime(tmp_path / "atlas.json", (time.time() - 2 * G.TTL,) * 2)
    monkeypatch.setattr(G, "_get", lambda url: calls.append(url) or b"<html>")
    assert G.raw("atlas")["roots"] == [1, 5]  # a broken answer never replaces the saved copy
    assert G.raw("atlas") and len(calls) == 2  # and the site is left alone for a while


def test_plans_and_codes(trees):
    picks, dropped = A.clean({"atlas": [3, 2, 99], "breach": [6], "gone": [1]}, trees)
    assert picks == {"atlas": [2, 3], "breach": [6]} and dropped == 2
    assert A.clean({"atlas": [3]}, trees) == ({}, 1)  # not connected to the start
    assert A.decode(A.encode(picks), trees) == {"picks": picks, "dropped": 0}
    import base64
    import zlib

    bomb = A.PREFIX + base64.urlsafe_b64encode(zlib.compress(b" " * 5_000_000)).decode()
    for bad in ("", "hello", A.PREFIX, A.PREFIX + "!!!", A.PREFIX + "AAAA", bomb):
        with pytest.raises(ValueError):
            A.decode(bad, trees)
    for bad in (None, [], {"atlas": "x"}, {"atlas": [True]}, {"atlas": ["1"]}):
        with pytest.raises(ValueError):
            A.clean(bad, trees)

    first = A.save({"name": "  My   plan ", "picks": picks}, trees)
    assert [(p["name"], p["picks"]) for p in first] == [("My plan", picks)]
    second = A.save({"id": first[0]["id"], "name": "Changed", "picks": {}}, trees)
    assert [(p["id"], p["name"], p["picks"]) for p in second] == [(first[0]["id"], "Changed", {})]
    assert A.delete(first[0]["id"], trees) == []


# ---- .build files, with the real engine
@pytest.fixture()
def session(kb_path, tmp_path, monkeypatch):
    from soe.advisor.session import Session
    from tests.conftest import BUILDS

    s = Session(kb_path)
    s.load((BUILDS / "spirit_walker.txt").read_text(encoding="utf-8").strip())
    monkeypatch.setenv("SOE_TREES_DIR", str(tmp_path))
    monkeypatch.setenv("SOE_BUILDPLANNER_DIR", str(tmp_path / "game" / "BuildPlanner"))
    monkeypatch.setattr(G, "_mem", {})
    # every passive gets a made-up text id, except one
    rows = s.kb._rows("SELECT id FROM nodes")
    lost = min(int(n["id"]) for n in s.pob.allocated_nodes())
    (tmp_path / "passives.json").write_text(json.dumps({
        "nodes": {str(r["id"]): {"id": None if int(r["id"]) == lost else f"node{r['id']}"} for r in rows},
        "classes": [{"name": "Huntress", "ascendancies": [{"id": "Huntress2", "name": "Spirit Walker"}, {"id": "Huntress9", "name": None}]},
                    {"name": "Witch", "ascendancies": [{"id": "Witch1", "name": "Infernalist"}]}]}))
    return s


def test_build_file_round_trip(session, tmp_path):
    before = {int(n["id"]): n.get("weapon_set") or 0 for n in session.pob.allocated_nodes()}
    code = session.export_code()
    r = B.export(session)
    b = r["build"]
    assert b["ascendancy"] == "Huntress2" and len(b["passives"]) == len(before) - 1
    assert any(x.startswith("passive ") for x in r["left_out"])
    assert {p["weapon_set"] for p in b["passives"] if isinstance(p, dict)} == {1, 2}
    ids = [s["id"] for s in b["skills"]]
    assert len(ids) > 5 and len(set(ids)) == len(ids) and all(i.startswith("Metadata/Items/Gem") for i in ids)
    assert all(session.pob.gem_by_game_id(i)["support"] for s in b["skills"] for i in s.get("support_skills", []))
    slots = {s["inventory_id"]: s for s in b["inventory_slots"]}
    assert set(slots) <= set(B.SLOTS.values()) and slots["Belt1"]["unique_name"] == "Headhunter"
    assert "The Ordained" in slots["Weapon1"]["additional_text"]  # the second weapon set is in the weapon's note
    assert "Flask 1" in b["description"]
    assert session.export_code() == code  # exporting changes nothing

    with pytest.raises(ValueError):
        B.save(session)  # no game folder: nothing is made up
    (tmp_path / "game").mkdir()
    one, two = B.save(session, "My: build/1")["file"], B.save(session, "My: build/1")["file"]
    assert one != two and one.endswith("My build1.build") and json.loads(open(one, encoding="utf-8").read())["name"] == "My: build/1"

    got = B.load(session, "﻿" + json.dumps(b))
    after = {int(n["id"]): n.get("weapon_set") or 0 for n in session.pob.allocated_nodes()}
    assert after.items() <= before.items() and len(after) >= len(before) * 0.9 and got["passives"] == len(after)
    names = [g["name"] for grp in session.pob.groups() for g in grp["gems"]]
    assert got["skills"] == len(ids) and {session.pob.gem_by_game_id(i)["name"] for i in ids} <= set(names)
    assert session.base["level"] == 100 and any(n["slot"] == "Belt1" and "Headhunter" in n["text"] for n in got["notes"])


def test_bad_files_and_new_builds_keep_the_players_build(session):
    code, build_id = session.export_code(), session.build_id
    for bad in ("", "[]", "{}", '{"name": "x"}', '{"name": "x", "ascendancy": "Huntress9"}',
                '{"name": "x", "ascendancy": "Witch1", "passives": "all"}', "x" * (B.MAX_FILE + 1)):
        with pytest.raises(ValueError):
            B.load(session, bad)
    for cls, asc in (("Pirate", None), ("Witch", "Spirit Walker")):
        with pytest.raises(ValueError):
            B.new(session, cls, asc)
    assert session.build_id == build_id and session.export_code() == code
    assert B.new(session, "Witch", "Infernalist", 12)["level"] == 12
    assert session.pob.points()["used"] == 0 and session.build_id != build_id
    r = B.load(session, json.dumps({"name": "x", "ascendancy": "Witch1", "passives": ["nothing"], "skills": [
        {"id": "Metadata/Items/Gem/NoSuchGem"}], "inventory_slots": ["odd", {"inventory_id": "Ring1"}]}))
    assert set(r["left_out"]) == {"nothing", "NoSuchGem"} and r["skills"] == 0 and r["notes"] == []


def test_level_intervals():
    assert B._current({}, 60) and B._current({"level_interval": [0, 100]}, 60) and B._current({"level_interval": 5}, 60)
    assert not B._current({"level_interval": [0, 30]}, 60) and B._current({"level_interval": [31, 60]}, 60)


def test_markup():
    assert B._unmark("<m>{<red>{Big} words}, <rgb(1, 2, 3)>{colour}") == "Big words, colour"
    assert B._unmark(None) == "" and B._unmark("3 < 5") == "3 < 5"
    assert B._safe("{crafted}+10 to <Life>") == "+10 to Life"
