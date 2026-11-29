from soe.game import campaign, logwatch

LOG = """2026/11/29 10:00:00 1 a [DEBUG Client 1] Generating level 1 area "G1_1" with seed 4250219502
2026/11/29 10:00:01 2 a [INFO Client 1] [SCENE] Set Source [The Riverbank]
2026/11/29 10:03:00 3 a [INFO Client 1] : Tester (Huntress) is now level 2
2026/11/29 10:06:00 4 a [DEBUG Client 1] Generating level 15 area "G1_town" with seed 1
2026/11/29 10:08:00 5 a [DEBUG Client 1] Generating level 2 area "G1_2" with seed 99
2026/11/29 10:09:00 6 a [INFO Client 1] @From Buyer: Hi, I would like to buy your ring
2026/11/29 10:10:00 7 a [INFO Client 1] : Friend (Mercenary) has joined the area.
"""


def test_parse_lines():
    evs = [logwatch.parse_line(x) for x in LOG.splitlines()]
    kinds = [e["kind"] if e else None for e in evs]
    assert kinds == ["area", "scene", "level", "area", "area", "whisper", "joined"]
    assert evs[0]["id"] == "G1_1" and evs[0]["level"] == 1
    assert evs[2] == {"kind": "level", "ts": evs[2]["ts"], "name": "Tester", "cls": "Huntress", "level": 2}
    assert evs[5]["direction"] == "from" and evs[5]["who"] == "Buyer"
    assert logwatch.parse_line("2026/11/29 10:00:01 2 a [INFO Client 1] [SCENE] Set Source [(null)]") is None


def test_tracker_steps_and_timer(tmp_path):
    tr = campaign.Tracker(tmp_path / "campaign.json")
    w = logwatch.LogWatcher(tmp_path / "none.txt")
    w.subscribe(tr.on_event)
    w.feed(LOG)
    start = tr.saved["run"]["start"]
    v = tr.view(start + 600)
    assert v["zone"]["id"] == "g1_2" and v["zone"]["act"] == 1 and v["zone"]["name"] == "Clearfell"
    assert v["steps"] and all(s["zone"] == "Clearfell" for s in v["steps"])
    assert v["next"] and v["next"][0]["zone"] != "Clearfell"
    assert v["character"]["name"] == "Tester" and v["character"]["level"] == 2
    tm = v["timer"]
    assert tm["elapsed"] == 600 and not tm["finished"] and tm["acts"][0]["at"] == 0
    assert v["whispers"][0]["who"] == "Buyer"
    # ticking a step by hand is saved
    sid = v["steps"][0]["id"]
    tr.toggle(sid)
    tr2 = campaign.Tracker(tmp_path / "campaign.json")
    assert sid in tr2.saved["done"] and tr2.saved["run"]["splits"]["g1_2"] == 480


def test_finish_sets_pb(tmp_path):
    tr = campaign.Tracker(tmp_path / "c.json")
    r = campaign.route()
    tr.on_event({"kind": "area", "id": "G1_1", "level": 1, "ts": 1000.0})
    tr.on_event({"kind": "area", "id": r.finish_zone, "level": 65, "ts": 1000.0 + 3600 * 5})
    assert tr.saved["run"]["finish"] == 3600 * 5 and tr.saved["pb"]["finish"] == 3600 * 5
    tr.on_event({"kind": "area", "id": "G1_1", "level": 1, "ts": 50_000.0})
    tr.on_event({"kind": "area", "id": r.finish_zone, "level": 65, "ts": 50_000.0 + 3600 * 6})
    assert tr.saved["pb"]["finish"] == 3600 * 5  # slower run keeps the old PB
    assert campaign.fmt_time(3725) == "1:02:05"
