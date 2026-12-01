"""Files for the game's Build Planner (*.build) and new builds from a class.

The format is GGG's (pathofexile.com/developer/docs/game#buildplanner, "Version 1 (Experimental)"): JSON with a name,
an ascendancy, passives, skills with supports, and notes for the inventory slots. The game reads the files from
"Documents/My Games/Path of Exile 2/BuildPlanner"; it only shows them, it never builds the character.

Ids: passives from GGG's tree export (soe/kb/gametrees.py), gems are the game ids PoB saves in its builds
(`gemId`; PoB's own table keys, which the knowledge base has, are something else). The documentation's
example names nine inventory slots and no others, so the off hand and the second weapon set go into the weapon's
note, and flasks, charms and jewels into the description, instead of guessed names.
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from soe.i18n import t
from soe.kb import gametrees

SLOTS = {"Weapon 1": "Weapon1", "Body Armour": "BodyArmour1", "Boots": "Boots1", "Helmet": "Helm1", "Gloves": "Gloves1",
         "Belt": "Belt1", "Ring 1": "Ring1", "Ring 2": "Ring2", "Amulet": "Amulet1"}
WITH_WEAPON = ("Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap")
MAX_FILE = 2_000_000
MAX_LIST = 3000


def folder() -> Path:
    from soe.lootfilter import service

    return Path(os.environ.get("SOE_BUILDPLANNER_DIR") or
                service._documents() / "My Games" / "Path of Exile 2" / "BuildPlanner")


def _unmark(text) -> str:
    """Text from a .build file without the game's markup: <b>{words} becomes words."""
    return re.sub(r"[{}]", "", re.sub(r"<[a-z]+(?:\([\d, ]*\))?>\{", "", str(text or ""))).strip()


def _safe(text: str) -> str:
    """PoB's text for a .build file: without its {tags} and without the characters of the game's markup."""
    return re.sub(r"[<>{}]", "", re.sub(r"\{[^{}]*\}", "", text or "")).strip()


def _item_text(it: dict) -> str:
    from soe.advisor.checkup import split_item

    head, implicits, explicits = split_item(it["raw"])
    lines = [_safe(x) for x in [*implicits, *explicits]]
    return "\n".join([_safe(it["name"])] + [x for x in lines if x])


def export(session, name: str | None = None) -> dict:
    """{"build": the .build file's content, "left_out": what it cannot carry}."""
    session._need_build()
    pob, kb = session.pob, session.kb
    root = ET.fromstring(pob.export_xml())
    head = root.find("Build")
    asc_name, cls = head.get("ascendClassName"), head.get("className")
    left: list[str] = []
    build: dict = {"name": (name or "").strip()[:80] or f"{asc_name if asc_name not in (None, '', 'None') else cls} "
                                                        f"{head.get('level')}"}
    asc = next((k for k, v in gametrees.ascendancies().items() if v["name"] == asc_name and v["class"] == cls), None)
    if asc:
        build["ascendancy"] = asc
    elif asc_name not in (None, "", "None"):
        left.append(t(f"ascendancy {asc_name}", f"ascendancy {asc_name}"))

    ids = gametrees.passive_ids()
    passives = []
    for n in pob.allocated_nodes():
        pid = ids.get(int(n["id"]))
        if not pid:
            left.append(t(f"passive {n['name']}", f"pasywka {n['name']}"))
        elif n.get("weapon_set"):
            passives.append({"id": pid, "weapon_set": int(n["weapon_set"])})
        else:
            passives.append(pid)
    build["passives"] = passives

    skills, seen = [], set()
    skill_set = _active_set(root)
    for grp in skill_set.findall("Skill") if skill_set is not None else []:
        if grp.get("enabled") == "false" or grp.get("source"):  # off, or given by an item or a passive
            continue
        active, supports, meta = [], [], False
        for g in grp.findall("Gem"):
            gid = g.get("gemId") or ""
            if g.get("enabled") == "false" or not gid.startswith("Metadata/"):
                continue
            row = next(iter(kb._rows("SELECT name, kind, tags FROM gems WHERE skill_id = ?", (g.get("skillId"),))), None)
            if not row or not pob.gem_by_game_id(gid):
                left.append(g.get("nameSpec") or gid)
            elif row["kind"] == "support":
                supports.append(gid)
            elif "meta" in (row["tags"] or []):
                meta = True
                left.append(t(f"{row['name']} (the planner does not support meta gems)",
                              f"{row['name']} (planer nie obsługuje meta gemów)"))
            else:
                active.append((gid, row["name"]))
        for gid, gem in active:
            # the same skill twice (for example with other supports) would be two hints for one gem
            if gid in seen:
                left.append(t(f"{gem} a second time, with other supports", f"{gem} drugi raz, z innymi supportami"))
                continue
            seen.add(gid)
            # supports in a meta gem's group may be meant for the meta gem, not for the skill inside it
            skills.append({"id": gid, **({"support_skills": supports} if supports and not meta else {})})
        if meta and supports:
            left.append(t("supports next to a meta gem", "supporty przy meta gemie"))
    build["skills"] = skills

    items = {it["slot"]: it for it in pob.items()}
    slots, other = [], []
    for slot, inv in SLOTS.items():
        it = items.pop(slot, None)
        text = [_item_text(it)] if it else []
        if slot == "Weapon 1":
            for s in WITH_WEAPON:
                if s in items:
                    text.append(f"<b>{{{s}}}\n" + _item_text(items.pop(s)))
        if not text:
            continue
        rec = {"inventory_id": inv}
        if it and str(it.get("rarity")).upper() == "UNIQUE":
            rec["unique_name"] = it["raw"].split("\n")[1].strip()
        rec["additional_text"] = "\n\n".join(text)
        slots.append(rec)
    for slot, it in items.items():
        other.append(f"{slot}: {_safe(it['name'])}")
    build["inventory_slots"] = slots
    if other:
        build["description"] = "\n".join(other)
    return {"build": build, "left_out": list(dict.fromkeys(left))}


def _active_set(root):
    skills = root.find("Skills")
    if skills is None:
        return None
    sets = skills.findall("SkillSet")
    want = skills.get("activeSkillSet")
    return next((s for s in sets if s.get("id") == want), sets[0] if sets else skills)


def save(session, name: str | None = None) -> dict:
    """Write the build into the game's folder. A file that is already there is never replaced."""
    r = export(session, name)
    d = folder()
    if not d.parent.is_dir():
        raise ValueError(t(f"The game's folder was not found: {d.parent}", f"Nie znaleziono folderu gry: {d.parent}"))
    d.mkdir(exist_ok=True)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", r["build"]["name"]).strip(" .")[:80] or "build"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", stem):
        stem += " build"
    text = json.dumps(r["build"], ensure_ascii=False, indent=2)
    for n in range(1, 1000):
        f = d / (f"{stem}.build" if n == 1 else f"{stem} ({n}).build")
        try:
            with open(f, "x", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            return {"file": str(f), "left_out": r["left_out"]}
        except FileExistsError:
            continue
    raise ValueError(t("Too many files with this name.", "Za dużo plików o tej nazwie."))


def classes() -> list[dict]:
    """[{"class", "ascendancies"}] for a new build."""
    out: dict[str, list] = {}
    for a in gametrees.ascendancies().values():
        out.setdefault(a["class"], []).append(a["name"])
    return [{"class": c, "ascendancies": sorted(v)} for c, v in sorted(out.items())]


def _level(level) -> int:
    try:
        return max(1, min(100, int(level)))
    except (TypeError, ValueError):
        return 100


def _base_xml(session, cls: str, ascendancy: str | None, level) -> ET.Element:
    """A new build's XML. PoB holds one build, so the player's own goes back in afterwards, whatever happens."""
    known = {c["class"]: c["ascendancies"] for c in classes()}
    if cls not in known or (ascendancy and ascendancy not in known[cls]):
        raise ValueError(t("Unknown class or ascendancy.", "Nieznana klasa albo ascendancy."))
    pob = session.pob
    before = pob.export_xml() if session.loaded else None
    try:
        pob.new_build()
        if not pob.set_class(cls, ascendancy):
            raise ValueError(t(f"Path of Building does not know the class {cls}.",
                               f"Path of Building nie zna klasy {cls}."))
        pob.set_level(_level(level))
        return ET.fromstring(pob.export_xml())
    finally:
        if before:
            pob.load_xml(before, session.name)


def new(session, cls: str, ascendancy: str | None = None, level=1) -> dict:
    """Start an empty build of a class."""
    root = _base_xml(session, cls, ascendancy or None, level)
    return session.load(ET.tostring(root, encoding="unicode"), f"{ascendancy or cls}")


def _current(entry: dict, top: int) -> bool:
    """Is the entry still meant at the build's highest level? level_interval is [from, to], or one number."""
    iv = entry.get("level_interval")
    if isinstance(iv, list) and len(iv) == 2 and all(isinstance(x, (int, float)) for x in iv):
        return iv[0] <= top <= iv[1] or iv[1] >= 100
    return True


def _entries(value) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_LIST:
        raise ValueError(t("This is not a .build file.", "To nie jest plik .build."))
    out = []
    for v in value:
        v = {"id": v} if isinstance(v, str) else v
        if isinstance(v, dict) and isinstance(v.get("id"), str):
            out.append(v)
    return out


def load(session, text: str) -> dict:
    """Open a .build file as a Path of Building build: its passives and gems. Its notes about items are text for
    people, so they come back as text."""
    if len(text) > MAX_FILE:
        raise ValueError(t("The file is too big.", "Plik jest za duży."))
    try:
        d = json.loads(text.lstrip("﻿"))
    except ValueError:
        d = None
    if not isinstance(d, dict) or not isinstance(d.get("name"), str):
        raise ValueError(t("This is not a .build file.", "To nie jest plik .build."))
    asc = gametrees.ascendancies().get(d.get("ascendancy"))
    if not asc:
        raise ValueError(t("The file names no known ascendancy, so its class is not known.",
                           "Plik nie podaje znanej ascendancy, więc nie wiadomo, jaka to klasa."))
    passives, skills = _entries(d.get("passives")), _entries(d.get("skills"))
    tops = [e["level_interval"][1] for e in passives + skills if isinstance(e.get("level_interval"), list)
            and len(e["level_interval"]) == 2 and isinstance(e["level_interval"][1], int)]
    top = _level(max(tops)) if tops and len(tops) == len(passives) + len(skills) else 100
    left: list[str] = []

    numbers = {v: k for k, v in gametrees.passive_ids().items()}
    nodes, by_set = [], {1: [], 2: []}
    for e in passives:
        num = numbers.get(e["id"])
        if not num:
            left.append(e["id"])
        elif _current(e, top) and num not in nodes:
            nodes.append(num)
            if e.get("weapon_set") in by_set:
                by_set[e["weapon_set"]].append(num)

    groups = []
    for e in skills:
        if not _current(e, top):
            continue
        ids = [e["id"]] + [s["id"] for s in _entries(e.get("support_skills")) if _current(s, top)]
        gems = []
        for gid in ids:
            gem = session.pob.gem_by_game_id(gid)
            gems.append(gem) if gem else left.append(gid.rsplit("/", 1)[-1])
        if gems:
            groups.append(gems)

    root = _base_xml(session, asc["class"], asc["name"], top)
    spec = root.find("Tree").find("Spec")
    start = [x for x in (spec.get("nodes") or "").split(",") if x]  # the class and ascendancy starts
    spec.set("nodes", ",".join(dict.fromkeys([*start, *map(str, nodes)])))
    for url in spec.findall("URL"):
        spec.remove(url)  # it says the old nodes
    for n, ids in by_set.items():
        for el in spec.findall(f"WeaponSet{n}"):
            spec.remove(el)
        if ids:
            ET.SubElement(spec, f"WeaponSet{n}", nodes=",".join(map(str, ids)))
    skill_set = _active_set(root)
    if groups and skill_set is not None:
        for el in skill_set.findall("Skill"):
            skill_set.remove(el)
        for gems in groups:
            grp = ET.SubElement(skill_set, "Skill", enabled="true", label="", mainActiveSkill="1", mainActiveSkillCalcs="1",
                                includeInFullDPS="false")
            for g in gems:
                ET.SubElement(grp, "Gem", gemId=g["game_id"], variantId=g["variant"] or "", nameSpec=g["name"],
                              skillId=g["skill_id"] or "", enabled="true",
                              level="1" if g["support"] else str(max(1, min(20, top // 4))), quality="0",
                              enableGlobal1="true", enableGlobal2="true", count="1")
    session.load(ET.tostring(root, encoding="unicode"), d["name"][:80])
    taken = {int(n["id"]) for n in session.pob.allocated_nodes()}
    lost = [n for n in nodes if n not in taken]
    if lost:
        left.append(t(f"{len(lost)} passives that do not connect to the rest (a jewel can allow that, and the file "
                      "has no jewels)",
                      f"{len(lost)} pasywek niepołączonych z resztą (może na to pozwalać klejnot, a plik ich nie ma)"))
    notes = [{"slot": str(s.get("inventory_id")), "text": "\n".join(
        str(x) for x in (s.get("unique_name"), _unmark(s.get("additional_text"))) if x)}
        for s in (d.get("inventory_slots") or [])[:60] if isinstance(s, dict)]
    return {"name": d["name"], "passives": len(taken), "skills": len(groups), "left_out": list(dict.fromkeys(left))[:40],
            "notes": [n for n in notes if n["text"]], "description": _unmark(d.get("description"))[:4000]}
