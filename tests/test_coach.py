"""Craft coach: reading a pasted item, the augment mod pool, fracture strategies from the player's own item."""
import random
from pathlib import Path

import pytest

from soe.items import crafter
from soe.items.coach import coach, parse_item_text, read_item
from soe.items.craft import augment_group
from soe.kb import poe2db
from soe.kb.query import KB

SAMPLE = Path(__file__).parent / "data" / "kolrs_hunt_sample.html"
KOLR = "Kolr's Hunt"

# the Reddit gloves: a magic Kolr's base that hit T1 projectile damage and +2 projectile skills
GLOVES = """Item Class: Gloves
Rarity: Magic
Kolr's Secured Wraps of the Hunt
--------
Evasion Rating: 94
Energy Shield: 29
--------
Requires: Level 80, 55 Dex, 55 Int
--------
Item Level: 80
--------
Can roll Marksman modifiers (enchant)
--------
{ Prefix Modifier "Kolr's" (Tier: 1) — Damage }
32(31-40)% increased Projectile Damage
{ Suffix Modifier "of the Hunt" (Tier: 1) }
+2 to Level of all Projectile Skills
"""


@pytest.fixture(scope="module")
def kb(kb_path):
    return KB(kb_path)


@pytest.fixture(autouse=True)
def kolr_pool():
    """The augment pool from a saved slice of its poe2db page (tests never fetch)."""
    data = poe2db.parse_augment(KOLR, SAMPLE.read_text(encoding="utf-8"))
    key = "_augment_Kolrs_Hunt"
    old = poe2db._mem.get(key)
    poe2db._mem[key] = {**data, **poe2db.POOL_AUGMENTS[KOLR]}
    yield
    if old is None:
        poe2db._mem.pop(key, None)
    else:
        poe2db._mem[key] = old


def test_parse_augment_page():
    d = poe2db.parse_augment(KOLR, SAMPLE.read_text(encoding="utf-8"))
    texts = [(m["type"], m["level"], m["text"]) for m in d["mods"]]
    assert ("Prefix", 75, "(31-40)% increased Projectile Damage") in texts  # the tag badge ("Damage") is dropped
    assert ("Suffix", 65, "+2 to Level of all Projectile Skills") in texts
    assert poe2db.augment_for_text("Can roll Marksman modifiers (enchant)") == KOLR
    assert augment_group("Marksman", "+1 to Level of all Projectile Skills") == \
        augment_group("Marksman", "+2 to Level of all Projectile Skills")


def test_read_pasted_item(kb):
    it = parse_item_text(kb, GLOVES)
    assert it["base"] == "Secured Wraps" and it["rarity"] == "magic" and it["item_level"] == 80
    assert it["augment"] == KOLR and len(it["mods"]) == 2
    assert it["mods"][0]["roll"] == {"value": 32.0, "lo": 31.0, "hi": 40.0} and it["mods"][0]["text"].startswith("32%")
    full = read_item(kb, GLOVES)
    dmg, lvl = full["mods"]
    assert dmg["type"] == "Prefix" and dmg["tier"] == 1 and dmg["augment"] == KOLR
    assert lvl["type"] == "Suffix" and lvl["level"] == 65
    # the plain Ctrl+C text (no tier headers) reads the same
    plain = "\n".join(ln for ln in GLOVES.splitlines() if not ln.startswith("{")).replace("32(31-40)%", "32%")
    assert [m["group"] for m in read_item(kb, plain)["mods"]] == [dmg["group"], lvl["group"]]


def test_augment_only_with_the_augment(kb):
    plain = crafter.craft_pool(kb, "Secured Wraps", 80)
    assert not any(f.get("augment") for f in plain["families"]) and KOLR in plain["augments"]
    marks = crafter.craft_pool(kb, "Secured Wraps", 80, KOLR)
    assert any(f.get("augment") == KOLR and "Projectile Skills" in f["text"] for f in marks["families"])
    assert marks["augment_note"]


def test_coach_from_the_item(kb):
    it = read_item(kb, GLOVES)
    speed = next(g for (a, g) in it["groups"] if "Projectile Speed" in g)
    wanted = [{"group": m["group"], "type": m["type"], "min_level": m["level"]} for m in it["mods"]]
    wanted.append({"group": speed, "type": "Prefix", "min_level": 75})
    r = coach(kb, GLOVES, wanted, sims=150, budget_divine=None)
    assert r["mode"] == "coach" and r["have"] == 2 and r["of"] == 3
    keys = {s["key"] for s in r["strategies"]}
    assert "budget" in keys and "fracture_slam" in keys and "fracture_bis" in keys
    assert "as_is" not in keys  # the goal is not met yet
    fr = next(s for s in r["strategies"] if s["key"] == "fracture_bis")
    labels = {b["when"]: b for b in fr["branches"]}
    junk = labels.get("junk", {"pct": 0})["pct"]
    wanted_lock = sum(b["pct"] for w, b in labels.items() if w != "junk")
    assert wanted_lock > junk  # most fractures lock one of the two mods you already have
    assert all(b["then_chance_pct"] == 0 for w, b in labels.items() if w == "junk")  # a locked junk mod: brick
    assert any(s.get("recommended") for s in r["strategies"])
    div = r["divine"][0]
    assert div["top_pct"] == 10.0 and not div["at_top"]  # 32 of 31-40: one value in ten
    assert any("Divine" in n for n in r["notes"])


def test_fractured_mods_stay_and_tmp_mods_are_not_memoized(kb):
    it = read_item(kb, GLOVES)
    groups = it["groups"]
    base = kb.base("Secured Wraps")
    pool = crafter._Pool(groups, set(base["tags"]), poe2db.for_base(base), 80)
    dmg = it["mods"][0]
    _, resolved = crafter.resolve_wanted(groups, {}, [{"group": dmg["group"], "type": "Prefix",
                                                       "min_level": dmg["level"]}], 80)
    want = crafter._Want(resolved)
    r = crafter._Run(pool, want, random.Random(1))
    e = next(x for x in pool.entries["Prefix"] if x["grp"] == dmg["group"] and x["level"] == dmg["level"])
    r.mods = [{**e, "frac": True, "_tmp": True}]
    for _ in range(40):
        r.chaos()
        r.annul()
    assert any(m.get("frac") for m in r.mods)
    assert all(m.get("frac") is None or want.key_of(m) for m in r.mods)
    assert not want._memo or all(i != id(m) for m in r.mods for i in want._memo if m.get("_tmp"))


def test_rare_essences_work_on_rares(kb):
    base = kb.base("Secured Wraps")
    if not poe2db.for_base(base):
        pytest.skip("no saved poe2db page for gloves")
    ess = crafter._essence_index(kb, base, 80)
    names = {e["name"]: e["perfect"] for rows in ess.values() for e in rows}
    assert names.get("Essence of Hysteria") is True
