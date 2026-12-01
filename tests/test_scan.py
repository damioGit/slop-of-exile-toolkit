"""Screen scan: a wrong price is worse than none, and the screen is only read for a key press in the game."""
import subprocess
import types

import pytest

from soe import scan
from soe.desktop import app, config, ocr

NAMES = {scan.norm(n): n for n in (
    "Chaos Orb", "Exalted Orb", "Perfect Regal Orb", "Greater Regal Orb", "Hinekora's Lock", "Bear Idol", "Boar Idol",
    "Uncut Skill Gem (Level 19)", "Uncut Skill Gem (Level 20)", "Omen of Sinistral Erasure", "Omen of Dextral Erasure",
    "Lesser Storm Rune", "Greater Storm Rune", "Mirror of Kalandra")}


def test_quantities_and_exact_names():
    for line, want in (("Chaos Orb", ("Chaos Orb", 1)), ("3x Chaos Orb", ("Chaos Orb", 3)), ("12 × Exalted Orb", ("Exalted Orb", 12)),
                       ("Chaos Orb x5", ("Chaos Orb", 5)), ("10 Chaos Orb", ("Chaos Orb", 10)), ("HINEKORA’S LOCK", ("Hinekora's Lock", 1)),
                       ("Uncut Skill Gem (Level 20)", ("Uncut Skill Gem (Level 20)", 1))):
        assert scan.match(line, NAMES) == (*want, True), line


def test_misread_names():
    for line, want in (("Mirror of Kalanbra", "Mirror of Kalandra"), ("Omen of Sinistra1 Erasure", None),
                       ("Perfect Rega1 Orb", None), ("Perfect Regol Orb", "Perfect Regal Orb"),
                       ("Hinekoras Lack", "Hinekora's Lock")):
        m = scan.match(line, NAMES)
        assert (m and m[0]) == want, line
        assert m is None or not m[2]


def test_unsure_names_have_no_price():
    for line in ("Regal Orb", "Uncut Skill Gem (Level 18)", "Uncut Skill Gem (Level", "Omen of Erasure", "Storm Rune",
                 "Bor Idol", "Ber Idol", "Chaos", "Orb", "", "123", "Adds 10 to 20 Fire Damage", "Grater Storm Rune",
                 "Omen of Destral Erasure"):
        assert scan.match(line, NAMES) is None, line


def test_find_sorts_and_limits():
    class Prices:
        league, rates = "A", {"exalted": 100.0, "chaos": 20.0}
        index = {"chaos orb": {"name": "Chaos Orb", "divine": 0.05}, "mirror of kalandra": {"name": "Mirror of Kalandra", "divine": 500}}
        price = staticmethod(lambda n: Prices.index.get(n.lower()))
        fmt = staticmethod(lambda d: f"{d:.2f} div")

    r = scan.find(["10x Chaos Orb", None, "Mirror of Kalandra", 5, "words"], Prices)
    assert [(i["name"], i["qty"]) for i in r["items"]] == [("Mirror of Kalandra", 1), ("Chaos Orb", 10)]
    assert r["lines"] == 3 and r["total"] == "500.50 div"
    assert scan.find(["Chaos Orb"] * 1000, Prices)["lines"] == scan.MAX_LINES
    assert scan.find([], Prices)["total"] is None


def test_the_picture_is_always_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "ROOT", tmp_path)
    folder = tmp_path / "data" / "scan"
    folder.mkdir(parents=True)
    (folder / "shot-old.bmp").write_bytes(b"left over")
    seen = []

    def run(reply):
        def fake(args, env, **kw):
            seen.append(open(env["SOE_OCR_FILE"], "rb").read())
            assert "-ExecutionPolicy" not in args and env["SOE_OCR_FILE"] not in " ".join(args)
            if isinstance(reply, Exception):
                raise reply
            return types.SimpleNamespace(stdout=reply)
        monkeypatch.setattr(ocr.subprocess, "run", fake)

    run(b'{"lines":["Chaos Orb","x"]}')
    assert ocr.read(b"BM1") == ["Chaos Orb", "x"] and seen == [b"BM1"] and not list(folder.iterdir())
    run(b'{"lines":"Only one"}')
    assert ocr.read(b"BM") == ["Only one"]
    run(b'{"lines":null}')
    assert ocr.read(b"BM") == []
    for reply, kind in ((b'{"error":"no_english"}', "no_english"), (b"", "failed"), (b"oops", "failed"),
                        (subprocess.TimeoutExpired("x", 1), "failed"), (OSError(), "failed")):
        run(reply)
        with pytest.raises(ocr.OcrError) as e:
            ocr.read(b"BM")
        assert e.value.kind == kind and not list(folder.iterdir())


def test_the_screen_is_read_only_for_a_key_press_in_the_game(monkeypatch):
    d = app.Desktop()
    d.cfg = {**config.DEFAULTS, "only_in_game": False}  # even then: the picture is of the game's window
    calls, front = [], [False]
    win = types.SimpleNamespace(show=lambda: calls.append("show"), hide=lambda: None, evaluate_js=calls.append,
                                events=types.SimpleNamespace(loaded=types.SimpleNamespace(wait=lambda s: True)))
    d.windows["scan"] = win
    monkeypatch.setattr(app, "game_in_front", lambda: front[0])
    monkeypatch.setattr(app, "game_window", lambda: 7)
    monkeypatch.setattr(app, "focus_game", lambda *a: calls.append("focus"))
    monkeypatch.setattr(ocr, "picture", lambda hwnd: calls.append(("picture", hwnd)) or b"BM")
    monkeypatch.setattr(ocr, "read", lambda image: ['a "quoted" line'])
    d.scan()
    assert calls == []
    front[0] = True
    d.scan()
    assert calls[:3] == [("picture", 7), "show", "focus"] and calls.count(("picture", 7)) == 1  # taken before our window shows
    assert calls[-1] == 'window.scanLines(["a \\"quoted\\" line"])'
    with d._scanning:  # still reading the last one
        n = len(calls)
        d.scan()
        assert len(calls) == n

    def fail(hwnd):
        raise ocr.OcrError("no_picture")
    monkeypatch.setattr(ocr, "picture", fail)
    d.scan()
    assert calls[-1] == 'window.scanError("no_picture")' and not d._scanning.locked()
