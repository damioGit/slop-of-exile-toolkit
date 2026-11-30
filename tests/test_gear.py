"""Gear view: mod values, currency advice, realistic items for the level, which slot to replace first."""
import pytest

from soe.advisor.session import Session
from soe.items.gear import gear_audit, item_analysis, realistic_item


@pytest.fixture(scope="module")
def s(kb_path, spirit_walker_code):
    sess = Session(kb_path)
    sess.load(spirit_walker_code, "sw")
    return sess


def test_item_analysis_values_and_crafting(s):
    # Kraken Whorl: 36% rarity is more than a prefix (19%) or a suffix (18%) gives, so it is both: the ring is full
    a = item_analysis(s, "Ring 2")
    assert a["rarity"] == "RARE" and a["item_value"]["score"] > 0
    rarity = next(m for m in a["mods"] if "Rarity" in m["text"])
    assert rarity["value"]["score"] < 0.5  # worth nothing to the build
    assert a["mods"][0]["value"]["score"] >= a["mods"][-1]["value"]["score"]  # most valuable first
    assert a["affixes"]["open_prefix_max"] == a["affixes"]["open_suffix_max"] == 0
    c = a["crafting"]
    assert "exalt" not in c  # nothing can be added
    # a Chaos Orb never adds a second "Adds # Lightning damage to Attacks" (the fractured one)
    assert c["chaos"]["possible_outcomes"] > 0
    assert not any("Lightning damage to Attacks" in o["text"] for o in c["chaos"]["best"])
    assert "Rarity" in " ".join(c["annul"]["junk_mods"])
    assert "fracture" not in c  # already has a fractured mod
    assert s.pob.summary() == s.base


def test_unique_cannot_be_crafted(s):
    a = item_analysis(s, "Belt")  # Headhunter
    assert a["crafting"]["possible"] is False


def test_realistic_item_respects_level(s):
    r = realistic_item(s, "Ring 1", level=40)
    assert r["base_level"] <= 40 and r["item_level"] == 40
    assert 1 <= len(r["mods"]) <= 6
    assert sum(m["type"] == "Prefix" for m in r["mods"]) <= 3 and sum(m["type"] == "Suffix" for m in r["mods"]) <= 3


def test_craft_plan_steps_and_odds(s):
    from soe.items.craftplan import craft_plan

    r = craft_plan(s, "Ring 1", sims=500)
    kinds = [st["kind"] for st in r["steps"]]
    assert kinds[0] == "base" and "currency" in kinds
    assert any("Exalted Orb" in st["title"] for st in r["steps"])
    odds = r["odds"]
    assert odds["random_mods"] >= 4 and 0 <= odds["at_least_pct"][1] <= 100
    assert odds["at_least_pct"][1] >= odds["at_least_pct"][2]  # more hits are never more likely
    if r["essence_mod"]:  # the essence step names the mod it guarantees
        assert any(st["title"].startswith(("Lesser Essence", "Essence", "Greater Essence")) for st in r["steps"])
    assert s.pob.summary() == s.base


def test_icon_page_names():
    from soe.web.icons import page_name

    assert page_name("Dialla's Desire") == "Diallas_Desire"
    assert page_name("Gold Ring") == "Gold_Ring"


def test_gear_audit_sorted(s):
    g = gear_audit(s)
    scores = [(x["realistic"] or {}).get("score", -1e9) for x in g["slots"]]
    assert scores == sorted(scores, reverse=True)
    assert not any(x["slot"].startswith(("Flask", "Charm")) for x in g["slots"])
    assert s.pob.summary() == s.base


def test_item_analysis_counts_mods(s):
    """Free slots come from the sets of mods that give the item's lines, and a hybrid is one mod."""
    boots = item_analysis(s, "Boots")
    af = boots["affixes"]
    assert af["known"] and af["unknown_lines"] == ["+53% to Chaos Resistance"]
    hybrid = [m for m in boots["mods"] if len(m["lines"]) > 1]
    assert [m["text"] for m in hybrid] == ["+61 to Evasion Rating / +18 to maximum Energy Shield"]
    assert hybrid[0]["type"] == "Prefix" and len(boots["mods"]) == 5
    assert (af["open_prefix_max"], af["open_suffix"], af["open_suffix_max"]) == (0, 1, 1)
    # the Exalt can only add a suffix here
    ex = boots["crafting"]["exalt"]
    assert ex["possible_outcomes"] > 0 and 0 <= ex["chance_pct"] <= 100
    assert all(o["type"] == "Suffix" for o in ex["best"])

    helmet = item_analysis(s, "Helmet")
    assert "40% increased Energy Shield / +46 to maximum Life" in [m["text"] for m in helmet["mods"]]
    assert helmet["affixes"]["open_prefix_max"] == helmet["affixes"]["open_suffix_max"] == 0
    assert len(helmet["mods"]) == 6  # seven lines
    gloves = item_analysis(s, "Gloves")["affixes"]  # a crafted mod may take no slot
    assert (gloves["open_suffix"], gloves["open_suffix_max"]) == (0, 1)
    assert s.pob.summary() == s.base


def test_saved_icons_never_wait_for_a_download(tmp_path, monkeypatch):
    from soe.web import icons

    (tmp_path / "a.webp").write_bytes(b"x")
    monkeypatch.setattr(icons, "DIR", tmp_path)
    monkeypatch.setattr(icons, "_index", {"item:chaos orb": {"file": "a.webp"}, "item:gone": {"file": "b.webp"},
                                          "item:none": {"file": None}})
    with icons._lock:  # held while another icon is fetched
        assert icons.cached_icon("Chaos Orb") == tmp_path / "a.webp"
        assert [icons.cached_icon(n) for n in ("Gone", "None", "Never asked")] == [None] * 3
    monkeypatch.setattr(icons, "_index", None)  # not read yet
    assert icons.cached_icon("Chaos Orb") is None
