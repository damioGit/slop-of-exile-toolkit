import json

import pytest

from soe import backup, links
from soe.game import campaign, service


def test_links(tmp_path, monkeypatch):
    monkeypatch.setenv("SOE_LINKS_FILE", str(tmp_path / "links.json"))
    a = links.save({"title": "  My   ring ", "url": "https://www.pathofexile.com/trade2/search/poe2/X/abc", "group": "Trade"})
    assert a["title"] == "My ring" and links.load() == [a]
    again = links.save({"title": "Ring", "url": a["url"]})  # the same address is kept once
    assert again["id"] == a["id"] and [x["title"] for x in links.load()] == ["Ring"]
    assert links.save({"url": "https://poe2db.tw/us/"})["title"] == "poe2db.tw"
    for bad in ("http://x.com", "javascript:alert(1)", "https://", "https://a b.com", "", "https://[bad"):
        with pytest.raises(ValueError):
            links.save({"title": "x", "url": bad})
    links.delete(a["id"])
    assert len(links.load()) == 1
    assert all(x["url"].startswith("https://") and " " not in x["url"] for x in links.defaults("Runes of Aldur"))


def test_backup_round_trip(tmp_path, monkeypatch):
    tr = campaign.Tracker(tmp_path / "campaign.json")
    tr.saved["client_log"] = "D:/here/Client.txt"
    tr._write()
    monkeypatch.setattr(service, "_tracker", tr)
    names = ("desktop", "regex", "notes", "links", "price_rules", "lootfilter")
    paths = {n: tmp_path / f"{n}.json" for n in names} | {"campaign": tr.file}
    monkeypatch.setattr(backup, "files", lambda: paths)
    paths["desktop"].write_text('{"notes_overlay": "f9"}', encoding="utf-8")
    paths["lootfilter"].write_text('{"folder": "D:/here", "source": "mine.filter"}', encoding="utf-8")

    saved = json.loads(json.dumps(backup.export()))
    assert saved["parts"]["desktop"] == {"notes_overlay": "f9"} and "notes" not in saved["parts"]
    assert "D:/here" not in json.dumps(saved)  # paths of this computer stay out

    paths["desktop"].write_text('{"notes_overlay": "f2"}', encoding="utf-8")
    paths["lootfilter"].write_text('{"folder": "E:/new", "source": "other.filter"}', encoding="utf-8")
    paths["notes"].write_text('{"pages": []}', encoding="utf-8")
    saved["parts"]["campaign"]["furthest"] = 7
    saved["parts"]["../evil"] = {"x": 1}
    res = backup.restore(saved)
    assert "../evil" not in res["restored"]
    assert json.loads(paths["desktop"].read_text()) == {"notes_overlay": "f9"}
    assert json.loads(paths["lootfilter"].read_text()) == {"source": "mine.filter", "folder": "E:/new"}
    assert paths["notes"].exists()  # not in the backup: left alone
    assert tr.saved["furthest"] == 7 and tr.saved["client_log"] == "D:/here/Client.txt"
    before = json.loads(open(res["safety"], encoding="utf-8").read())
    assert before["parts"]["desktop"] == {"notes_overlay": "f2"}  # the restore can be undone

    for bad in ({}, {"kind": "other", "parts": {}}, {**saved, "version": 99}, {**saved, "parts": {"desktop": [1]}}):
        with pytest.raises(ValueError):
            backup.restore(bad)


def test_run_history(tmp_path):
    f = tmp_path / "c.json"
    tr = campaign.Tracker(f)
    r = campaign.route()

    def run(start, hours):
        tr.on_event({"kind": "area", "id": "G1_1", "level": 1, "ts": start})
        tr.on_event({"kind": "area", "id": r.finish_zone, "level": 65, "ts": start + 3600 * hours})

    run(1000.0, 6)
    run(100_000.0, 5)
    run(200_000.0, 7)
    run(200_000.0, 7)  # the log read again after a restart
    runs = tr.runs_view()["runs"]
    assert [x["finish"] / 3600 for x in runs] == [7, 5, 6]
    assert [x["best"] for x in runs] == [False, True, False] and runs[0]["delta"] == 3600 * 2
    tr.compare_with(1000.0)
    assert tr.view(0)["timer"]["pb"] == 3600 * 6 and not tr.view(0)["timer"]["is_pb"]
    tr.delete_run(1000.0)
    tr.delete_run(100_000.0)
    assert tr.saved["pb"]["finish"] == 3600 * 7 and tr.saved["compare"] is None
    tr.delete_run(200_000.0)
    assert tr.saved["pb"] is None and tr.runs_view() == {"runs": []}

    # a file from an older version has only the best run
    f.write_text(json.dumps({"pb": {"start": 5.0, "finish": 9.0, "acts": {}, "splits": {}}}), encoding="utf-8")
    assert len(campaign.Tracker(f).runs_view()["runs"]) == 1
