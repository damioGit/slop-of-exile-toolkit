"""Hotkeys, the action wheel, overlays and the look."""
import types

import pytest

from soe.desktop import app, config


def test_wheel_takes_only_known_actions():
    assert config.valid_wheel(config.DEFAULTS["wheel"]) and config.valid_wheel([])
    ok = {"label": "Go", "action": "chat", "arg": "/hideout"}
    assert config.valid_wheel([ok] * 12) and not config.valid_wheel([ok] * 13)
    for bad in ({"action": "chat", "arg": "hello"}, {"action": "chat", "arg": "/a\n/b"}, {"action": "chat", "arg": None},
                {"action": "regex", "arg": 9}, {"action": "regex", "arg": True}, {"action": "overlay", "arg": "hub"},
                {"action": "run", "arg": "x"}, {"label": " "}, {"label": 5}):
        assert not config.valid_wheel([{**ok, **bad}]), bad
    assert not config.valid_wheel("x") and not config.valid_wheel(["x"])


def test_every_overlay_has_a_page_and_every_key_a_name():
    from soe.web.app import OVERLAYS, STATIC

    assert set(app.PANELS) <= set(OVERLAYS) and all((STATIC / p).exists() for p in OVERLAYS.values())
    assert set(config.DEFAULTS["panels"]) == set(app.PANELS) | {"draw"}
    keys = config.describe_keys(config.DEFAULTS)
    assert {"key": "ctrl+d", "label": "Price check"} in keys and {"key": "f5", "label": "/hideout"} in keys
    names = [k["key"] for k in keys]
    assert len(names) == len(set(names)) and all(config.validate_hotkey(k) for k in names)
    assert not {k["label"] for k in keys} & set(app.PANELS)  # names, not ids


@pytest.fixture()
def desk(monkeypatch):
    d = app.Desktop()
    d.cfg = {**config.DEFAULTS}
    d.calls = []
    win = lambda n: types.SimpleNamespace(show=lambda: d.calls.append(n + ":show"), hide=lambda: d.calls.append(n + ":hide"),
                                          evaluate_js=lambda js: None)
    d.windows = {n: win(n) for n in ("notes", "stash")}
    monkeypatch.setattr(app, "focus_game", lambda *a: d.calls.append("focus"))
    monkeypatch.setattr(app, "game_in_front", lambda: d.in_game)
    monkeypatch.setattr(app, "game_window", lambda: 1)
    monkeypatch.setattr(app, "let_clicks_through", lambda title, on: d.calls.append(("through", on)) or True)
    d.in_game = True
    return d


def test_panels_only_open_over_the_game(desk):
    desk.in_game = False
    desk.toggle_panel("stash")
    assert desk.calls == [] and not desk.panels_shown  # F8 in another program does nothing
    desk.toggle_panel("stash", force=True)
    assert desk.calls == ["stash:show"]
    desk.toggle_panel("stash")  # closing always works
    assert desk.calls[-1] == "stash:hide" and not desk.panels_shown
    desk.in_game, desk.calls = True, []
    desk.toggle_panel("stash")
    assert desk.calls == ["stash:show", "focus"]
    desk.api.hide("stash")
    assert desk.calls[-1] == "stash:hide" and "stash" not in desk.panels_shown


def test_drawing_is_started_and_ended_by_its_key(desk, monkeypatch):
    class Proc:
        running = True

        def __init__(self, args, **kw):
            desk.calls.append(args[1:3])

        def poll(self):
            return None if self.running else 0

        def terminate(self):
            self.running = False

        def wait(self):
            return 0

    monkeypatch.setattr(app.subprocess, "Popen", Proc)
    desk.in_game = False
    desk.toggle_draw()
    assert desk.calls == []
    desk.show_overlay("draw")  # from the wheel
    assert ["-m", "soe.desktop.draw"] in desk.calls
    n = desk.calls.count(["-m", "soe.desktop.draw"])
    desk.toggle_draw()
    assert desk._draw.poll() == 0 and desk.calls.count(["-m", "soe.desktop.draw"]) == n  # ended, not started twice


def test_drawing_history():
    from soe.desktop.draw import History

    shown = {}
    h = History(lambda line, on: shown.__setitem__(line, on))
    h.add("a")
    h.add("b")
    h.erase(["a", "gone"])
    assert h.visible == {"b"} and shown["a"] is False
    h.undo()
    assert h.visible == {"a", "b"}
    h.undo()
    assert h.visible == {"a"} and shown["b"] is False
    h.redo()
    h.clear()
    assert h.visible == set() and not h.undone
    h.undo()
    assert h.visible == {"a", "b"}  # one step brings back everything that was cleared
    h.erase(["nothing"])
    assert h.undone  # erasing nothing is not a step
    h.redo()
    h.redo()
    assert h.visible == set()


def test_locked_notes_can_always_be_unlocked(desk):
    desk.toggle_notes_lock()
    assert desk.calls == []  # nothing to lock while they are hidden
    desk.toggle_notes()
    desk.toggle_notes_lock()
    assert desk.notes_locked and desk.calls[-1] == ("through", True)
    desk.in_game = False
    desk.toggle_notes_lock()  # unlocking works anywhere
    assert not desk.notes_locked and desk.calls[-1] == ("through", False)
    desk.toggle_notes_lock()
    assert not desk.notes_locked  # locking only over the game
    desk.in_game = True
    desk.toggle_notes_lock()
    desk.toggle_notes()
    desk.toggle_notes()
    assert not desk.notes_locked  # hiding unlocks: the notes never come back unclickable


def test_wallpaper_ascendancies_and_keys(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from soe.web.app import app as web

    monkeypatch.setenv("SOE_WALLPAPER_DIR", str(tmp_path))
    c = TestClient(web)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    assert c.get("/api/wallpaper").status_code == 404
    assert c.post("/api/wallpaper", content=png).json() == {"set": True} and c.get("/api/wallpaper").content == png
    for bad in (b"<svg onload=x>", b"RIFF1234WAVE", b"\x89PNG\r\n\x1a\n" + b"0" * 12_000_001):
        assert c.post("/api/wallpaper", content=bad).status_code == 400
    assert c.get("/api/wallpaper").content == png  # a refused picture leaves the old one
    c.post("/api/wallpaper", content=b"\xff\xd8\xff123")
    assert [p.name for p in tmp_path.iterdir()] == ["wallpaper.jpg"]
    assert c.post("/api/wallpaper", content=b"").json() == {"set": False} and not list(tmp_path.iterdir())
    r = c.post("/api/desktop/settings", json={"settings": {"wheel": [{"label": "x", "action": "run", "arg": "x"}]}})
    assert r.status_code == 400
    assert any(k["key"] == "f8" for k in c.get("/api/desktop/keys").json()["keys"])
