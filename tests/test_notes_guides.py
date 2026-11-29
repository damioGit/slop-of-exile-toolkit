import pytest

from soe import guides, notes


def test_notes_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, "FILE", tmp_path / "notes.json")
    assert notes.pages()[0]["id"] == "start"  # a first page exists before anything is saved
    a = notes.save({"kind": "text", "title": "  Trade  list ", "text": "buy +2 amulet"})
    b = notes.save({"kind": "board", "title": "", "drawing": "data:image/png;base64,AAAA"})
    assert a["title"] == "Trade list" and b["title"] == "Board"
    assert [p["id"] for p in notes.pages()] == [a["id"], b["id"]]
    assert "text" not in notes.pages()[0] and notes.get(a["id"])["text"] == "buy +2 amulet"
    notes.save({**a, "text": "changed"})
    assert notes.get(a["id"])["text"] == "changed" and len(notes.pages()) == 2
    with pytest.raises(ValueError):
        notes.save({"kind": "board", "drawing": "javascript:alert(1)"})
    notes.delete(a["id"])
    assert [p["id"] for p in notes.pages()] == [b["id"]]


def test_guides_in_both_languages():
    en, pl = guides.listing("en"), guides.listing("pl")
    assert [g["id"] for g in en] == [g["id"] for g in pl] and len(en) >= 6
    assert all(g["title"] for g in en + pl)
    for g in en:
        assert guides.get(g["id"], "pl") != guides.get(g["id"], "en")  # each guide has its Polish version
    assert guides.get("../secrets", "en") is None
