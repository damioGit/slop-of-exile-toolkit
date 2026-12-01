import re

import pytest

from soe.regex import builder, data

UNIVERSE = [
    "#% increased movement speed",
    "#% increased movement speed during any flask effect",
    "#% to fire resistance",
    "#% to cold resistance",
    "#% to lightning resistance",
    "#% to all elemental resistances",
    "# to maximum life",
    "# to maximum mana",
    "#% increased fire damage",
    "rarity: rare",
    "rarity: magic",
    "waystone tier: #",
    "area level: #",
]


@pytest.fixture(autouse=True)
def fake_universe(monkeypatch):
    monkeypatch.setattr(data, "lines", lambda ctx, kb=None: UNIVERSE)


def game(line: str, n: int) -> str:
    return line.replace("#", str(n))


def hits(term: str, line: str) -> bool:
    return builder.matches(term, line)


@pytest.mark.parametrize("n", [1, 5, 9, 10, 15, 25, 30, 99, 100, 150])
def test_at_least(n):
    rx = re.compile(builder.at_least(n))
    for v in range(0, 400):
        assert bool(rx.search(str(v))) == (v >= n), (n, v)


def test_cover_is_unique():
    targets = ["#% to fire resistance", "#% to cold resistance"]
    others = [u for u in UNIVERSE if u not in targets]
    pieces = builder.cover(targets, others)
    rx = re.compile("|".join(builder._esc(p) for p in pieces))
    assert all(rx.search(t) for t in targets)
    assert not any(rx.search(o) for o in others)


def test_build_any_and_threshold():
    r = builder.build("gear", [{"lines": ["#% increased movement speed"], "min": 25},
                               {"lines": ["#% to fire resistance"]}])
    term = r["regex"]
    assert term.startswith('"') and term.endswith('"') and not r["over_limit"]
    assert hits(term, game("#% increased movement speed", 25))
    assert hits(term, game("#% increased movement speed", 30))
    assert not hits(term, game("#% increased movement speed", 20))
    assert hits(term, game("#% to fire resistance", 12))
    for o in ("#% to cold resistance", "# to maximum life", "#% increased fire damage"):
        assert not hits(term, game(o, 40)), o


def test_build_all_and_avoid():
    r = builder.build("waystone", [{"lines": ["waystone tier: #"], "min": 15}, {"lines": ["rarity: rare"]}],
                      avoid=[{"lines": ["#% to all elemental resistances"]}], match_all=True)
    terms = re.findall(r'"[^"]*"', r["regex"])
    assert len(terms) == 3 and terms[-1].startswith('"!')
    tier = terms[0]
    assert hits(tier, "waystone tier: 16") and not hits(tier, "waystone tier: 14")
    assert not hits(tier, "area level: 80")
    assert not hits(terms[-1], "+10% to all elemental resistances")


def test_presets_name_real_entries():
    from soe.regex import catalog

    for ctx, sets in catalog.PRESETS.items():
        ids = {e[0] for e in catalog.CATALOG[ctx]}
        assert all(set(p[3]) <= ids for p in sets), ctx
        assert len({p[0] for p in sets}) == len(sets)
    for ctx, rows in catalog.CATALOG.items():
        assert len({r[0] for r in rows}) == len(rows), ctx
