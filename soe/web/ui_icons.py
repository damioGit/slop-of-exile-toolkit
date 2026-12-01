"""Which game item stands for each part of the toolkit (its art from poe2db is the icon).

The art is GGG's: it is fetched from poe2db at run time and cached in data/icons (gitignored), never committed.
One map for the tabs, the page titles, the overlays and the action wheel, so the same feature always has the same
icon. At start the app fetches them in the background, so the first visit does not wait for poe2db.
"""
from __future__ import annotations

import threading

GROUPS = {"build": "Uncut Skill Gem", "items": "Exalted Orb", "game": "Expedition Logbook", "toolkit": "Scroll of Wisdom"}
TABS = {
    "assistant": "Omen of Light", "skills": "Uncut Skill Gem", "checkup": "Vaal Orb", "overview": "Mirror of Kalandra",
    "tree": "Ruby", "instill": "Concentrated Liquid Isolation", "plan": "Regal Orb", "combo": "Gemcutter's Prism",
    "gear": "Gold Ring", "upgrade": "Perfect Jeweller's Orb", "craft": "Exalted Orb", "sim": "Chaos Orb",
    "well": "Preserved Jawbone", "stash": "Gold Ring", "atlas": "Simulacrum", "sheets": "Expedition Logbook",
    "classes": "Ruby", "keys": "Fracturing Orb", "draw": "Scroll of Wisdom", "search": "Orb of Transmutation",
    "campaign": "Expedition Logbook", "regex": "Artificer's Orb", "filter": "Orb of Annulment", "economy": "Divine Orb",
    "notes": "Scroll of Wisdom", "links": "Orb of Transmutation", "guides": "Orb of Augmentation", "hotkeys": "Fracturing Orb",
    # overlays and the wheel's actions
    "price": "Divine Orb", "hideout": "Simulacrum", "invite": "Orb of Augmentation", "logout": "Orb of Annulment",
}


def all_names() -> list[str]:
    return sorted(set(GROUPS.values()) | set(TABS.values()))


def warm() -> None:
    """Fetch every UI icon once in the background (poe2db is asked gently, one at a time)."""
    def run():
        from soe.web.icons import icon_file
        for n in all_names():
            try:
                icon_file(n)
            except Exception:
                pass
    threading.Thread(target=run, daemon=True, name="soe-ui-icons").start()
