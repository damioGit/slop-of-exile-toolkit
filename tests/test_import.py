"""Character import from poe.ninja is off: poe.ninja allows apps only its economy endpoints."""
import urllib.request

import pytest

import soe.prices.characters as ch


def test_import_explains_and_never_calls_the_network(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("the importer must not call poe.ninja")

    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    with pytest.raises(ch.Unavailable, match="Path of Building"):
        ch.fetch_character("Gracz#1234", "Postac")


def test_no_forbidden_poe_ninja_endpoints_in_the_code():
    """Only poe.ninja's economy endpoints may be called (poe.ninja/docs/api)."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    bad = []
    for f in list((root / "soe").rglob("*.py")) + list((root / "scripts").glob("*.py")):
        text = f.read_text(encoding="utf-8")
        for needle in ("/api/data/index-state", "/builds/", "/character?", "api/data/"):
            if "poe.ninja" in text and needle in text:
                bad.append(f"{f.relative_to(root)}: {needle}")
    assert not bad, bad
