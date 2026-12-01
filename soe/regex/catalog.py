"""Ready-made things to look for, per context. Each entry picks its lines from the context's mod lines with a
regex, so new mods from a patch are picked up when poe2db / the knowledge base updates."""
from __future__ import annotations

import re

from soe.i18n import t
from soe.regex import data

# (id, English, Polish, line regex, default minimum or None, group)
GEAR = [
    ("move", "Movement speed", "Prędkość ruchu", r"^#% increased movement speed$", 10, "move"),
    ("lvl_all", "+ levels of all skills", "+ poziomy wszystkich skilli", r"^# to level of all skills$", None, "skills"),
    ("lvl_spell", "+ levels of spell skills", "+ poziomy skilli czarów", r"^# to level of all (\w+ )?spell skills$", None, "skills"),
    ("lvl_minion", "+ levels of minion skills", "+ poziomy skilli minionów", r"^# to level of all minion skills$", None, "skills"),
    ("lvl_melee", "+ levels of melee skills", "+ poziomy skilli wręcz", r"^# to level of all melee skills$", None, "skills"),
    ("lvl_proj", "+ levels of projectile skills", "+ poziomy skilli pocisków", r"^# to level of all projectile skills$", None, "skills"),
    ("res_fire", "Fire resistance", "Odporność na ogień", r"^#% to fire resistance$", None, "res"),
    ("res_cold", "Cold resistance", "Odporność na zimno", r"^#% to cold resistance$", None, "res"),
    ("res_light", "Lightning resistance", "Odporność na błyskawice", r"^#% to lightning resistance$", None, "res"),
    ("res_all", "All elemental resistances", "Wszystkie odporności żywiołów", r"^#% to all elemental resistances$", None, "res"),
    ("res_chaos", "Chaos resistance", "Odporność na chaos", r"^#% to chaos resistance$", None, "res"),
    ("flat_attack", "Flat damage to attacks", "Płaskie obrażenia do ataków", r"^adds # to # \w+ damage to attacks$", None, "damage"),
    ("flat_local", "Flat damage on weapons", "Płaskie obrażenia na broni", r"^adds # to # \w+ damage$", None, "damage"),
    ("phys_pct", "% physical damage (weapon)", "% obrażeń fizycznych (broń)", r"^#% increased physical damage$", None, "damage"),
    ("spell_dmg", "% spell damage", "% obrażeń od czarów", r"^#% increased spell damage$", None, "damage"),
    ("attack_speed", "Attack speed", "Szybkość ataku", r"^#% increased attack speed$", None, "damage"),
    ("cast_speed", "Cast speed", "Szybkość rzucania", r"^#% increased cast speed$", None, "damage"),
    ("crit", "Critical hit chance", "Szansa na trafienie krytyczne", r"^#% increased critical hit chance$", None, "damage"),
    ("life", "Maximum life", "Maksymalne życie", r"^# to maximum life$", None, "defence"),
    ("mana", "Maximum mana", "Maksymalna mana", r"^# to maximum mana$", None, "defence"),
    ("es", "Maximum energy shield", "Maksymalna energetyczna tarcza", r"^# to maximum energy shield$", None, "defence"),
    ("spirit", "Spirit", "Spirit", r"^# to spirit$", None, "defence"),
    ("rarity", "Rarity of items found", "Rzadkość znajdowanych itemów", r"^#% increased rarity of items found$", None, "other"),
    ("is_rare", "Rare items", "Rzadkie itemy", r"^rarity: rare$", None, "rarity"),
    ("is_magic", "Magic items", "Magiczne itemy", r"^rarity: magic$", None, "rarity"),
]
WAYSTONE = [
    ("tier", "Waystone tier at least", "Tier waystone'a co najmniej", r"^waystone tier: #$", 15, "tier"),
    ("w_rarity", "Item rarity", "Rzadkość itemów", r"rarity of items", None, "good"),
    ("w_quant", "Item quantity", "Ilość itemów", r"quantity of items|item quantity", None, "good"),
    ("w_pack", "Pack size", "Wielkość paczek", r"pack size", None, "good"),
    ("w_rare", "More rare monsters", "Więcej rzadkich potworów", r"increased rare monsters", None, "good"),
    ("w_magic", "More magic monsters", "Więcej magicznych potworów", r"magic monsters: |magic and rare monsters|number of magic packs", None, "good"),
    ("w_waystones", "More waystones found", "Więcej waystone'ów", r"waystones found", None, "good"),
]
TABLET = [
    ("t_rarity", "Item rarity", "Rzadkość itemów", r"^#% increased rarity of items found in map$", None, "good"),
    ("t_pack", "Pack size", "Wielkość paczek", r"^#% increased pack size in map$", None, "good"),
    ("t_rare", "More rare monsters", "Więcej rzadkich potworów", r"increased number of rare monsters|^map has #% increased monster rarity", None, "good"),
    ("t_magic", "More magic monsters", "Więcej magicznych potworów", r"^map has #% increased magic monsters$", None, "good"),
    ("t_effect", "Monster effectiveness", "Skuteczność potworów", r"^monsters have #% increased effectiveness$", None, "good"),
    ("t_way", "More waystones", "Więcej waystone'ów", r"waystones (found|dropped)", None, "good"),
    ("t_gold", "More gold", "Więcej złota", r"increased gold found in map", None, "good"),
    ("t_exp", "More experience", "Więcej doświadczenia", r"^#% increased experience gain in map$", None, "good"),
    ("t_boss", "Better map bosses", "Lepsi bossowie map", r"map bosses", None, "good"),
    ("t_breach", "Breach", "Breach", r"breach|hiveblood|wombgift", None, "mechanic"),
    ("t_delirium", "Delirium", "Delirium", r"delirium|simulacrum", None, "mechanic"),
    ("t_ritual", "Ritual", "Ritual", r"ritual", None, "mechanic"),
    ("t_expedition", "Expedition", "Expedition", r"expedition|runic monster|verisium", None, "mechanic"),
    ("t_abyss", "Abyss", "Abyss", r"abyss", None, "mechanic"),
    ("t_vaal", "Vaal beacons", "Latarnie Vaal", r"vaal beacon", None, "mechanic"),
    ("t_boxes", "Strongboxes, shrines, essences, exiles", "Skrzynie, kapliczki, esencje, wygnańcy",
     r"^map (contains|has|is inhabited).*(strongbox|shrine|essence|exile|spirit|chest|circle)", None, "mechanic"),
]
RELIC = [
    ("r_resist", "Honour resistance", "Odporność na utratę honoru", r"^#% to (maximum )?honour resistance$", None, "honour"),
    ("r_max", "Maximum honour", "Maksymalny honor", r"^#% increased maximum honour$", None, "honour"),
    ("r_restore", "Restores honour", "Przywraca honor", r"^restore # honour|increased honour restored|if you were to lose all your honour", None, "honour"),
    ("r_boss", "Easier bosses", "Łatwiejsi bossowie", r"^bosses (deal|take)", None, "fight"),
    ("r_monster", "Easier monsters", "Łatwiejsze potwory", r"^(rare )?monsters (deal|take|have #% reduced)", None, "fight"),
    ("r_traps", "Weaker traps", "Słabsze pułapki", r"^traps deal", None, "fight"),
    ("r_speed", "Movement speed", "Prędkość ruchu", r"^#% increased movement speed$", None, "fight"),
    ("r_water", "Sacred water", "Święta woda", r"sacred water", None, "good"),
    ("r_keys", "More and better keys", "Więcej i lepsze klucze", r"\bkeys?\b", None, "good"),
    ("r_relics", "More relics", "Więcej reliktów", r"quantity of relics", None, "good"),
    ("r_merchant", "Better merchant", "Lepszy handlarz", r"merchant", None, "good"),
    ("r_rooms", "More rooms revealed", "Więcej odkrytych pokoi", r"rooms are revealed", None, "other"),
    ("r_afflict", "Avoids afflictions", "Unikanie afflictions", r"avoid gaining an affliction", None, "other"),
]
# one click picks several entries: (id, English, Polish, entry ids)
PRESETS = {
    "gear": [
        ("campaign", "Campaign: any build", "Kampania: każdy build", ["move", "res_fire", "res_cold", "res_light", "res_all", "life"]),
        ("campaign_attack", "Campaign: attacks", "Kampania: ataki", ["move", "flat_attack", "flat_local", "phys_pct", "attack_speed", "lvl_melee", "lvl_proj"]),
        ("campaign_spell", "Campaign: spells", "Kampania: czary", ["move", "lvl_all", "lvl_spell", "spell_dmg", "cast_speed"]),
        ("campaign_minion", "Campaign: minions", "Kampania: miniony", ["move", "lvl_all", "lvl_minion", "spirit"]),
        ("res", "Any resistance", "Dowolna odporność", ["res_fire", "res_cold", "res_light", "res_all", "res_chaos"]),
    ],
    "waystone": [("loot", "More loot", "Więcej łupów", ["w_rarity", "w_quant", "w_pack", "w_rare"])],
    "tablet": [("loot", "More loot", "Więcej łupów", ["t_rarity", "t_pack", "t_rare", "t_effect"])],
    "relic": [("honour", "Keep your honour", "Utrzymaj honor", ["r_resist", "r_max", "r_restore"]),
              ("rewards", "Rewards", "Nagrody", ["r_keys", "r_relics", "r_water"])],
}
CATALOG = {"gear": GEAR, "waystone": WAYSTONE, "tablet": TABLET, "relic": RELIC}


def entries(ctx: str, kb=None) -> list[dict]:
    """Catalog entries with the lines they cover (entries without lines in this patch are left out)."""
    universe = data.lines(ctx, kb)
    out = []
    for cid, en, pl, rx, mn, group in CATALOG.get(ctx, []):
        r = re.compile(rx)
        lines = [u for u in universe if r.search(u)]
        if lines:
            out.append({"id": cid, "label": t(en, pl), "lines": lines, "min": mn, "group": group,
                        "has_number": len(lines) == 1 and lines[0].count("#") == 1})
    return out


def presets(ctx: str, kb=None) -> list[dict]:
    """Ready sets of entries (only entries with lines in this patch)."""
    known = {e["id"] for e in entries(ctx, kb)}
    out = [{"id": pid, "label": t(en, pl), "entries": [i for i in ids if i in known]} for pid, en, pl, ids in PRESETS.get(ctx, [])]
    return [p for p in out if p["entries"]]


def all_lines(ctx: str, kb=None) -> list[dict]:
    """Every mod line of the context, for picking anything the catalog does not list."""
    return [{"line": u, "has_number": u.count("#") == 1} for u in data.lines(ctx, kb)]
