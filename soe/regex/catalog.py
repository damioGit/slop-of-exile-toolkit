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
TABLET = []
RELIC = []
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


def all_lines(ctx: str, kb=None) -> list[dict]:
    """Every mod line of the context, for picking anything the catalog does not list."""
    return [{"line": u, "has_number": u.count("#") == 1} for u in data.lines(ctx, kb)]
