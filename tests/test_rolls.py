"""What can still roll: which sets of mods explain an item's lines, and what that means for the next mod."""
import pytest

from soe.items import rolls as Q
from soe.items import simulator as S
from soe.items.parse import parse


@pytest.fixture(scope="module")
def kb(kb_path):
    from soe.kb.query import KB

    return KB(kb_path)


def _item(base, cls, mods, rarity="Rare", ilvl=82, tail="", quality=""):
    names = "Test Item\n" + base if rarity == "Rare" else base
    text = f"Item Class: {cls}\nRarity: {rarity}\n{names}\n--------\n"
    if quality:
        text += quality + "\n--------\n"
    text += f"Item Level: {ilvl}\n--------\n" + "\n".join(mods) + "\n"
    return parse(text + (f"--------\n{tail}\n" if tail else ""))


def _cand(side, fam, *tiers):
    """tiers: texts with " / " between lines"""
    parts = [sorted(Q.line_key(p) for p in x.split(" / ")) for x in tiers]
    return Q.Cand(side, frozenset([fam]), tuple(k for k, _ in parts[0]),
                  tuple(tuple(tuple(b) for _, b in t) for t in parts), fam)


LIM = {"Prefix": 3, "Suffix": 3}
LIFE = _cand("Prefix", "Life", "+(50-59) to maximum Life", "+(10-49) to maximum Life")
HYBRID = _cand("Prefix", "ArmourLife", "(20-30)% increased Armour / +(10-20) to maximum Life")
ARMOUR = _cand("Prefix", "Armour", "(15-60)% increased Armour")
RARITY_P = _cand("Prefix", "RarityP", "(5-20)% increased Rarity of Items found")
RARITY_S = _cand("Suffix", "RarityS", "(5-20)% increased Rarity of Items found")


def _groups(lines, pool, limits=LIM, **item):
    mods = [{"text": x, "source": "explicit"} if isinstance(x, str) else x for x in lines]
    sets = Q.explain({"mods": mods, **item}, pool, limits)
    return sets if not sets else {frozenset((c.group) for c, _, _ in s) for s in sets}


def test_line_key():
    assert Q.line_key("+(50-59) to maximum Life") == ("+# to maximum life", [(50, 59)])
    assert Q.line_key("Adds 1 to (4-6.5) Damage") == ("adds # to # damage", [(1, 1), (4, 6.5)])
    assert Q.line_key("(-9--1)% to X")[1] == [(-9, -1)]


def test_hybrids_and_added_up_lines():
    pool = [LIFE, HYBRID, ARMOUR]
    # could be the hybrid alone, or two mods, or (life added up) more
    assert frozenset(["ArmourLife"]) in _groups(["25% increased Armour", "+15 to maximum Life"], pool)
    assert frozenset(["Life", "Armour"]) in _groups(["25% increased Armour", "+15 to maximum Life"], pool)
    # 75 life is more than either mod can give: both must be there
    assert all({"Life", "ArmourLife"} <= g for g in _groups(["25% increased Armour", "+75 to maximum Life"], pool))
    assert _groups(["25% increased Armour", "+500 to maximum Life"], pool) == []   # nothing gives that
    assert _groups(["+55 to maximum Life", "Something new"], pool) == []           # an unknown line


def test_a_line_that_can_be_either_side():
    got = _groups(["15% increased Rarity of Items found"], [RARITY_P, RARITY_S])
    assert got == {frozenset(["RarityP"]), frozenset(["RarityS"]), frozenset(["RarityP", "RarityS"])}
    assert _groups(["35% increased Rarity of Items found"], [RARITY_P, RARITY_S]) == {frozenset(["RarityP", "RarityS"])}
    assert _groups(["15% increased Rarity of Items found"], [RARITY_P, RARITY_S], {"Prefix": 0, "Suffix": 1}) == \
        {frozenset(["RarityS"])}


def test_fixed_numbers():
    # "per 10" stays 10 with two such mods, while two "+1 to Level" are shown as +2: both are possible
    a = _cand("Prefix", "A", "(1-5)% more per 10 Strength")
    b = _cand("Suffix", "B", "(1-5)% more per 10 Strength")
    assert _groups(["9% more per 10 Strength"], [a, b]) == {frozenset(["A", "B"])}
    assert _groups(["3% more per 30 Strength"], [a, b]) == []
    c, d = _cand("Prefix", "C", "+1 to Level of all Skills"), _cand("Suffix", "D", "+1 to Level of all Skills")
    assert _groups(["+2 to Level of all Skills"], [c, d]) == {frozenset(["C", "D"])}
    assert _groups(["+3 to Level of all Skills"], [c, d]) == []


def test_catalyst_quality_raises_values():
    line = ["+65 to maximum Life"]
    assert _groups(line, [LIFE]) == []
    assert _groups(line, [LIFE], **{"quality": 20, "class": "Rings"}) == {frozenset(["Life"])}
    assert _groups(line, [LIFE], **{"quality": 20, "class": "Boots"}) == []  # quality there is something else


def test_marked_mods_are_kept_together():
    des = [{"text": t_, "source": "desecrated"} for t_ in ("25% increased Armour", "+15 to maximum Life")]
    assert _groups(des, [LIFE, HYBRID, ARMOUR]) == {frozenset(["ArmourLife"])}  # one desecrated mod per item
    adv = [{"text": "25% increased Armour", "source": "explicit", "affix": 1, "game_kind": "prefix"},
           {"text": "+15 to maximum Life", "source": "explicit", "affix": 2, "game_kind": "prefix"}]
    assert _groups(adv, [LIFE, HYBRID, ARMOUR]) == {frozenset(["Life", "Armour"])}
    one = [{"text": "15% increased Rarity of Items found", "source": "explicit", "affix": 1, "game_kind": "suffix"}]
    assert _groups(one, [RARITY_P, RARITY_S]) == {frozenset(["RarityS"])}
    # two mods of one family cannot be on an item
    assert _groups([{"text": "+55 to maximum Life", "source": "fractured"}, "+20 to maximum Life"], [LIFE]) == []


def test_too_many_possibilities_gives_up():
    pool = [_cand("Prefix", f"F{i}", "(1-99) to X") for i in range(Q.MAX_CANDIDATES + 1)]
    assert _groups(["50 to X"], pool) is None


def test_advanced_copy_numbers_its_mods():
    it = parse("Item Class: Rings\nRarity: Rare\nA\nSapphire Ring\n--------\nItem Level: 80\n--------\n"
               '{ Prefix Modifier "X" (Tier: 1) }\n+10(5-15) to Mana\n5% increased Y\n'
               '{ Suffix Modifier "Z" (Tier: 2) }\n+12(11-13)% to Fire Resistance\n')
    assert [(m["affix"], m["game_kind"]) for m in it["mods"]] == [(1, "prefix"), (1, "prefix"), (2, "suffix")]
    assert parse("Item Class: Rings\nRarity: Rare\nA\nSapphire Ring\n--------\n+5 to Mana\n")["mods"][0]["affix"] is None


def test_limits_of_special_bases(kb):
    assert Q.affix_limits(kb.base("Sapphire Ring")) == LIM
    assert Q.affix_limits(kb.base("Dusk Amulet")) == {"Prefix": 4, "Suffix": 2}
    assert Q.affix_limits(kb.base("Gloam Amulet")) == {"Prefix": 2, "Suffix": 4}
    assert Q.affix_limits(kb.base("Absent Amulet")) == {"Prefix": 2, "Suffix": 2}
    assert Q.affix_limits(kb.base("Penumbra Amulet")) == {"Prefix": 5, "Suffix": 1}
    assert Q.affix_limits(kb.base("Sapphire Ring"), "Magic") == {"Prefix": 1, "Suffix": 1}
    # the simulator follows them too
    import random

    s = S.Sim(kb, "Dusk Amulet", 82)
    s.rng = random.Random(1)
    s.act("Orb of Alchemy")
    while "Exalted Orb" in {a["id"] for a in s.actions()}:
        s.act("Exalted Orb")
    assert s.counts() == {"Prefix": 4, "Suffix": 2} and any("limit" in x or "fit" in x for x in s.assumptions())


def test_analyse_rare(kb):
    r = Q.analyse(_item("Sapphire Ring", "Rings", ["+80 to maximum Life", "+30% to Fire Resistance"]), kb)
    assert r["possible"] and r["currency"] == "Exalted Orb" and r["open"] == {"Prefix": [2, 2], "Suffix": [2, 2]}
    texts = " ".join(x["text"] for x in r["rows"])
    assert "maximum Life" not in texts and "to Fire Resistance" not in texts  # those families are taken
    assert "to Cold Resistance" in texts
    assert abs(sum(x["chance"][0] for x in r["rows"]) - 100) < 1 and all(x["chance"][0] == x["chance"][1] for x in r["rows"])
    # the item level limits the tiers
    low = Q.analyse(_item("Sapphire Ring", "Rings", ["+20 to maximum Life"], ilvl=20), kb)
    cold = next(x for x in low["rows"] if "to Cold Resistance" in x["text"])
    assert all(t_["level"] <= 20 for t_ in cold["tiers"]) and cold["all_tiers"] > len(cold["tiers"])


def test_analyse_range(kb):
    r = Q.analyse(_item("Sapphire Ring", "Rings", ["15% increased Rarity of Items found", "+30% to Fire Resistance"]), kb)
    assert r["sets"] > 1 and r["open"]["Prefix"][0] < r["open"]["Prefix"][1]
    assert any(x["chance"][0] < x["chance"][1] for x in r["rows"])


def test_analyse_other_rarities(kb):
    n = Q.analyse(_item("Sapphire Ring", "Rings", [], rarity="Normal"), kb)
    assert n["currency"] == "Orb of Transmutation" and n["open"] == {"Prefix": [1, 1], "Suffix": [1, 1]}
    m = Q.analyse(_item("Sapphire Ring", "Rings", ["+30% to Fire Resistance"], rarity="Magic"), kb)
    assert m["currency"] == "Orb of Augmentation" and {x["type"] for x in m["rows"]} == {"Prefix"}
    m = Q.analyse(_item("Sapphire Ring", "Rings", ["+30% to Fire Resistance", "+40 to maximum Life"], rarity="Magic"), kb)
    assert m["currency"] == "Regal Orb" and {x["type"] for x in m["rows"]} == {"Prefix", "Suffix"}
    assert not Q.analyse(_item("Dusk Amulet", "Amulets", [], rarity="Normal"), kb)["possible"]


def test_analyse_full_rare_and_the_real_spear(kb):
    mods = ["114% increased Physical Damage", "Adds 6 to 178 Lightning Damage", "Adds 24 to 36 Physical Damage",
            "Leeches 7.04% of Physical Damage as Life", "23% increased Stun Duration", "12% increased Attack Speed"]
    r = Q.analyse(_item("Guardian Spear", "Spears", mods, ilvl=81), kb)
    assert r["currency"] == "Chaos Orb" and r["open_total"] == [0, 0] and r["sets"] == 1
    assert abs(sum(x["chance"][0] for x in r["rows"]) - 100) < 1
    # a fractured mod is never the one removed
    r = Q.analyse(_item("Guardian Spear", "Spears", [mods[0] + " (fractured)", *mods[1:]], ilvl=81), kb)
    assert not any(x["group"] == "LocalPhysicalDamagePercent" for x in r["rows"])


def test_no_answer_instead_of_a_wrong_one(kb):
    strange = ["Does something nobody knows", "Something else entirely", "And a third thing"]
    r = Q.analyse(_item("Sapphire Ring", "Rings", ["+80 to maximum Life", *strange]), kb)
    assert not r["possible"] and r["unknown"] and "rows" not in r
    assert "Corrupted" in Q.analyse(_item("Sapphire Ring", "Rings", ["+80 to maximum Life"], tail="Corrupted"), kb)["why"]
    assert not Q.analyse(_item("Sapphire Ring", "Rings", ["+80 to maximum Life"], tail="Mirrored"), kb)["possible"]
    assert Q.analyse(_item("Not A Base", "Rings", ["+80 to maximum Life"]), kb) is None
    assert Q.analyse(parse("Item Class: Stackable Currency\nRarity: Currency\nDivine Orb\n--------\nStack Size: 1/10\n"), kb) is None


def test_a_tier_needs_one_explanation(kb):
    from soe.prices import pricecheck as pc

    it = _item("Rusted Cuirass", "Body Armours", ["+30 to maximum Life", "35% increased Armour", "+30% to Fire Resistance"])
    pc.annotate_tiers(it, kb)
    tiers = {m["text"]: m["tier"] for m in it["mods"]}
    assert tiers["+30% to Fire Resistance"] and tiers["+30 to maximum Life"] is None  # could be part of a hybrid


@pytest.mark.parametrize("base", ["Sapphire Ring", "Guardian Spear", "Rusted Cuirass", "Dusk Amulet"])
def test_the_truth_is_always_among_the_answers(kb, base):
    """Craft random items, copy them the way the game does (equal stats added up), and compare."""
    import random

    b = kb.base(base)
    for seed in range(15):
        s = S.Sim(kb, base, 82)
        s.rng = random.Random(seed)
        s.act("Orb of Alchemy")
        if seed % 2 and "Exalted Orb" in {a["id"] for a in s.actions()}:
            s.act("Exalted Orb")
        lines: dict[str, list[float]] = {}
        for m in s.mods:
            for part in S.shown(m["text"], m["vals"]).split(" / "):
                key, bounds = Q.line_key(part)
                old = lines.get(key)
                lines[key] = [x + y[0] for x, y in zip(old, bounds)] if old else [y[0] for y in bounds]
        mods = []
        for key, vals in lines.items():
            it = iter(vals)
            mods.append("".join(f"{round(next(it), 2):g}" if c == "#" else c for c in key))
        item = {"mods": [{"text": x, "source": "explicit"} for x in mods], "class": "", "rarity": "Rare",
                "base": base, "ilvl": 82}
        r = Q.analyse(item, kb)
        assert r["possible"], (seed, mods)
        free = {x: Q.affix_limits(b)[x] - s.counts()[x] for x in Q.SIDES}
        assert all(r["open"][x][0] <= free[x] <= r["open"][x][1] for x in free), (seed, mods)


def _loose(lines, pool, limits=LIM):
    mods = [{"text": x, "source": "explicit"} if isinstance(x, str) else x for x in lines]
    sets, unknown = Q.explain_loose({"mods": mods}, pool, limits)
    return {tuple(sorted(c.side for c, _, _ in s)) for s in sets}, unknown


def test_unknown_mods_take_a_slot_on_either_side():
    P, S_ = "Prefix", "Suffix"
    assert _loose(["+55 to maximum Life"], [LIFE]) == ({(P,)}, [])  # explained: nothing approximate
    assert _loose(["+55 to maximum Life", "Odd thing"], [LIFE]) == ({(P, P), (P, S_)}, ["Odd thing"])
    # two strange lines can be two mods or one
    sides, unknown = _loose(["Odd thing", "Odder thing"], [LIFE])
    assert sides == {(P,), (S_,), (P, P), (P, S_), (S_, S_)} and unknown == ["Odd thing", "Odder thing"]
    assert _loose(["+55 to maximum Life", "a thing", "b thing", "c thing"], [LIFE]) == (set(), [])
    # no room for it on the prefix side
    assert _loose(["+55 to maximum Life", "Odd thing"], [LIFE], {P: 1, S_: 3})[0] == {(P, S_)}


def test_impossible_value_keeps_its_family(kb):
    r = Q.analyse(_item("Sapphire Ring", "Rings", ["+80 to maximum Life", "+95% to Fire Resistance"]), kb)
    assert r["possible"] and r["unknown_lines"] == ["+95% to Fire Resistance"]
    assert not any("to Fire Resistance" in x["text"] for x in r["rows"])


def test_crafted_mod_may_take_no_slot():
    craft = {"text": "33% increased Something", "source": "crafted"}
    sides, unknown = _loose(["+55 to maximum Life", craft], [LIFE])
    assert sides == {("Prefix",), ("Prefix", "Prefix"), ("Prefix", "Suffix")} and not unknown


def test_unknown_mod_gives_no_tiers(kb):
    from soe.prices import pricecheck as pc

    it = _item("Sapphire Ring", "Rings", ["+80 to maximum Life", "Does something nobody knows"])
    pc.annotate_tiers(it, kb)
    assert not any(m["tier"] for m in it["mods"])


def test_real_character_items(kb, spirit_walker_code):
    """Rares of a real character (PoB): every one gets an answer, and the strange lines are named."""
    from soe.advisor.session import Session
    from soe.items.craft import pool_by_group

    s = Session()
    s.load(spirit_walker_code)
    got = {}
    for slot in ("Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Belt"):
        it = s.item(slot)
        base = kb.base(it["base"]) if it and it["rarity"].upper() == "RARE" else None
        if base:
            pool = Q.candidates(kb, base, pool_by_group(kb, base["name"], 100))
            sets, unknown = Q.explain_loose(Q.from_pob(it["raw"], base), pool, Q.affix_limits(base))
            assert sets, (slot, it["raw"])
            got[slot] = unknown
    assert got["Boots"] == ["+53% to Chaos Resistance"] and got["Amulet"] == got["Helmet"] == []
    # its catalyst is missing from the PoB code: both damage lines are above every tier
    assert sorted(got["Ring 2"]) == ["Adds 1 to 99 Lightning damage to Attacks", "Adds 40 to 61 Fire damage to Attacks"]
