"""Crafting tab: the mod pool of a base, and craft routes for mods the player picks."""
import pytest

from soe.items.crafter import craft_bases, craft_pool, craft_routes
from soe.kb.query import KB


@pytest.fixture(scope="module")
def kb(kb_path):
    return KB(kb_path)


def _fam(pool, text, typ=None):
    return next(f for f in pool["families"] if text in f["text"] and (typ is None or f["type"] == typ))


def _want(f, min_level=0):
    return {"group": f["group"], "type": f["type"], "min_level": min_level}


def test_bases_and_pool(kb):
    rings = craft_bases(kb, "Ring")
    assert rings and all(b["type"] == "Ring" for b in rings)
    pool = craft_pool(kb, "Gold Ring", 82)
    cold = _fam(pool, "to Cold Resistance", "Suffix")
    assert cold["tiers"][0]["level"] >= cold["tiers"][-1]["level"]  # T1 = best
    assert any("Thawing" in e["name"] for e in cold["essences"])


def test_essence_only_mods_are_listed(kb):
    body = next(b for b in craft_bases(kb, "Body Armour"))
    pool = craft_pool(kb, body["name"], 82)
    pct = _fam(pool, "increased maximum Life", "Prefix")
    assert pct.get("essence_only") and any(e["perfect"] for e in pct["essences"])


def test_routes_rank_and_essence(kb):
    pool = craft_pool(kb, "Gold Ring", 82)
    wanted = [_want(_fam(pool, "to maximum Life", "Prefix")), _want(_fam(pool, "to Cold Resistance", "Suffix")),
              _want(_fam(pool, "to Lightning Resistance", "Suffix"))]
    r = craft_routes(kb, "Gold Ring", 82, wanted, sims=400)
    assert r["possible"]
    keys = {x["key"] for x in r["routes"]}
    assert {"random", "alchemy", "essence"} <= keys
    ess = next(x for x in r["routes"] if x["key"] == "essence")
    rnd = next(x for x in r["routes"] if x["key"] == "random")
    assert ess["chance_pct"] > rnd["chance_pct"]  # a guaranteed mod is more deterministic
    assert ess["at_least_pct"][1] == 100.0
    best = [x for x in r["routes"] if "surest" in (x.get("badges") or [])]
    assert len(best) == 1 and best[0]["key"] != "chaos"
    for x in r["routes"]:
        assert 0 <= x["chance_pct"] <= 100 and x["steps"]
    # finishing on one base and farming cheap bases are compared too, with the cost of stopping at fewer mods
    assert any(x["key"].startswith("loop") for x in r["routes"]) and any(x["key"].startswith("farm") for x in r["routes"])
    real = {x["hits"]: x["expected_divine"] for x in r["realistic"]}
    assert set(real) == {1, 2, 3} and real[1] <= real[2] <= real[3]


def test_perfect_essence_route_for_essence_only_mod(kb):
    body = next(b for b in craft_bases(kb, "Body Armour"))
    pool = craft_pool(kb, body["name"], 82)
    wanted = [_want(_fam(pool, "increased maximum Life", "Prefix")), _want(_fam(pool, "to Cold Resistance", "Suffix"))]
    r = craft_routes(kb, body["name"], 82, wanted, sims=400)
    perf = next(x for x in r["routes"] if x["key"] == "perfect")
    assert perf["chance_pct"] > 0 and any(s["orb"].startswith("Perfect Essence") for s in perf["steps"])
    assert next(x for x in r["routes"] if x["key"] == "random")["chance_pct"] == 0  # it never rolls on its own


def test_impossible_picks(kb):
    pool = craft_pool(kb, "Gold Ring", 82)
    sufs = [f for f in pool["families"] if f["type"] == "Suffix"][:4]
    r = craft_routes(kb, "Gold Ring", 82, [_want(f) for f in sufs], sims=50)
    assert not r["possible"] and any("3 at most" in p for p in r["problems"])
    life = _fam(pool, "to maximum Life", "Prefix")
    r = craft_routes(kb, "Gold Ring", 82, [_want(life, min_level=999)], sims=50)
    assert not r["possible"]


def _run(kb, base, seed=1):
    import random

    from soe.items import crafter as C
    from soe.items.craft import affix_limits, pool_by_group

    b = kb.base(base)
    pool = C._Pool(pool_by_group(kb, base, 82), set(b["tags"]), None, 82, affix_limits(b))
    return C._Run(pool, C._Want([]), random.Random(seed))


def test_magic_items_have_one_mod_a_side(kb):
    """An Augmentation never adds a second prefix or suffix."""
    for seed in range(60):
        r = _run(kb, "Gold Ring", seed)
        r.magic("Orb of Transmutation")
        r.magic("Orb of Augmentation")
        assert r.counts() == {"Prefix": 1, "Suffix": 1}
        r.magic("Orb of Augmentation")
        assert len(r.mods) == 2


@pytest.mark.parametrize("base,limits", [("Gold Ring", (3, 3)), ("Dusk Amulet", (4, 2)), ("Gloam Amulet", (2, 4)),
                                         ("Penumbra Amulet", (5, 1)), ("Absent Amulet", (2, 2))])
def test_exalts_fill_the_base(kb, base, limits):
    for seed in range(8):
        r = _run(kb, base, seed)
        r.fill()
        assert (r.counts()["Prefix"], r.counts()["Suffix"]) == limits


def test_routes_on_a_base_with_other_limits(kb):
    pool = craft_pool(kb, "Dusk Amulet", 82)
    assert pool["limits"] == {"Prefix": 4, "Suffix": 2}
    pre = [f for f in pool["families"] if f["type"] == "Prefix" and not f.get("essence_only")]
    suf = [f for f in pool["families"] if f["type"] == "Suffix" and not f.get("essence_only")]

    def distinct(fams, n):
        out, used = [], set()
        for f in fams:
            if not used & set(f["family"].split("|")):
                out.append(f)
                used |= set(f["family"].split("|"))
        return out[:n]

    four = craft_routes(kb, "Dusk Amulet", 82, [_want(f) for f in distinct(pre, 4)], sims=60)
    assert four["possible"] and four["limits"]["Prefix"] == 4 and "4" in four["note"]
    assert any(r["key"].startswith("loop") and r["chance_pct"] > 0 for r in four["routes"])
    three = craft_routes(kb, "Dusk Amulet", 82, [_want(f) for f in distinct(suf, 3)], sims=60)
    assert not three["possible"] and any("2 at most" in p for p in three["problems"])
    assert not craft_routes(kb, "Gold Amulet", 82, [_want(f) for f in distinct(pre, 4)], sims=60)["possible"]


def test_essence_start_leaves_room(kb):
    """On a base with one suffix, a suffix essence needs a magic item without one."""
    import random

    from soe.items import crafter as C
    from soe.items.craft import affix_limits, pool_by_group

    b = kb.base("Penumbra Amulet")
    groups, ess = pool_by_group(kb, b["name"], 82), C._essence_index(kb, b, 82)
    first = next(e for rows in ess.values() for e in rows if e["affix"] == "Suffix" and not e["perfect"])
    want = C._Want([{"key": C.fkey(first["fams"]), "fams": frozenset(first["fams"]), "type": "Suffix", "min_level": 0}])
    pool = C._Pool(groups, set(b["tags"]), None, 82, affix_limits(b))
    fn = next(d[3] for d in C._routes(pool, want, 82, {**first, "for": want.w[0]["key"]}, [], False, None)
              if d[0] == "essence")
    for seed in range(20):
        r = C._Run(pool, want, random.Random(seed))
        fn(r)
        assert (r.counts()["Prefix"], r.counts()["Suffix"]) == (5, 1)


def test_craft_plan_never_goes_over_the_limit(kb):
    from soe.items import craftplan
    from soe.items.craft import affix_limits, pool_by_group

    b = kb.base("Absent Amulet")
    hist = craftplan._simulate(pool_by_group(kb, b["name"], 82), set(b["tags"]), [], {"none"}, 9, 20, affix_limits(b))
    assert sum(hist) == 20


def test_wanted_mods_are_not_remembered_by_address():
    """Short-lived mods reuse the memory of dropped ones: the answer must depend on the mod alone."""
    from soe.items import crafter as C

    want = C._Want([{"key": "Life", "fams": frozenset(["Life"]), "type": "Prefix", "min_level": 30}])
    for i in range(3000):
        fam, level = ("Life", "Mana")[i % 2], (10, 40, 80)[i % 3]
        m = {"type": "Prefix", "fam": fam, "level": level, "n": [i]}
        assert want.hit(m) == (fam == "Life" and level >= 30)
        del m
    assert not want.hit({"type": "Suffix", "fam": "Life", "level": 80})
