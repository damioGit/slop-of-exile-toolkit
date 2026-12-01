"""Desktop settings (data/user/desktop.json): hotkeys, chat commands, port. Read by the desktop app and the web app."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = Path(os.environ.get("SOE_DESKTOP_SETTINGS") or ROOT / "data" / "user" / "desktop.json")
DEFAULTS = {
    "port": 8770,
    "hotkeys": {"price": "ctrl+d"},  # same as Exiled Exchange 2: turn one of them off
    "advanced_copy": False,  # Ctrl+Alt+C (mod tiers, roll ranges); off by default: plain Ctrl+C is the safest in game
    "copy_preview": False,  # a quick price after the player's own Ctrl+C on an item (no trade search)
    "chat": {"f5": "/hideout"},
    "regex": {"shift+1": 1, "shift+2": 2, "shift+3": 3, "shift+4": 4},  # key -> saved pattern slot
    "regex_overlay": "shift+space",
    "campaign_overlay": "f6",  # shows / hides the campaign guide and speedrun timer
    "notes_overlay": "f7",     # notes and whiteboards over the game
    # more overlays, each shown and hidden by its key (see PANELS in app.py)
    "panels": {"stash": "f8", "economy": "f9", "sheets": "f10"},
    "wheel_key": "ctrl+space",  # the quick action wheel at the cursor
    # wheel actions: chat (a command), regex (a pattern slot), overlay (show one), price_list (the list mode)
    "wheel": [
        {"label": "Hideout", "action": "chat", "arg": "/hideout"},
        {"label": "Pattern 1", "action": "regex", "arg": 1},
        {"label": "Pattern 2", "action": "regex", "arg": 2},
        {"label": "Campaign", "action": "overlay", "arg": "campaign"},
        {"label": "Notes", "action": "overlay", "arg": "notes"},
        {"label": "Invite last", "action": "chat", "arg": "/invite @last"},
        {"label": "Patterns", "action": "overlay", "arg": "regex"},
        {"label": "Log out", "action": "chat", "arg": "/exit"},
    ],
    "only_in_game": True,   # hotkeys act only while the game window is in front
}
REPLACE = ("chat", "regex", "wheel")
# chat commands to pick from (one key sends one command)
CHAT_COMMANDS = [
    ("/hideout", "Go to your hideout", "Idź do kryjówki"),
    ("/exit", "Log out to character selection", "Wyloguj do wyboru postaci"),
    ("/leave", "Leave the party", "Opuść party"),
    ("/invite @last", "Invite who whispered you last", "Zaproś ostatniego, kto pisał"),
    ("/kick @last", "Kick who whispered you last", "Wyrzuć ostatniego, kto pisał"),
    ("/tradewith @last", "Trade with who whispered you last", "Handel z ostatnim, kto pisał"),
    ("@last ty", "Say thanks to who whispered you last", "Podziękuj ostatniemu, kto pisał"),
    ("/dnd", "Do not disturb on/off", "Nie przeszkadzać wł./wył."),
    ("/afk", "Away on/off", "AFK wł./wył."),
    ("/remaining", "Monsters left in the area", "Ile potworów zostało"),
    ("/played", "Time played on this character", "Czas gry tą postacią"),
    ("/passives", "Passive points from quests", "Punkty pasywne z questów"),
    ("/deaths", "Deaths on this character", "Śmierci tej postaci"),
]


def validate_hotkey(key: str) -> bool:
    try:
        import keyboard

        keyboard.parse_hotkey(key)
        return True
    except Exception:
        return False


def load_settings() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        user = json.loads(SETTINGS.read_text(encoding="utf-8"))
        for k, v in user.items():
            if k in REPLACE:  # the player's list replaces the defaults (so a default can be removed)
                cfg[k] = v
            elif isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except (OSError, ValueError):
        pass
    return cfg


def save_settings(cfg: dict) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
