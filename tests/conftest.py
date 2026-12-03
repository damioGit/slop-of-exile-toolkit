import os
import tempfile
from pathlib import Path

import pytest

BUILDS = Path(__file__).parent / "builds"
# temporary files next to the project, not on the system drive (which can be full)
_TMP = Path(__file__).resolve().parents[1] / ".pytest-tmp" / "soe"
_TMP.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(_TMP)

# tests never call poe.ninja: prices come from an empty offline cache unless a test builds its own
os.environ["SOE_PRICES_OFFLINE"] = "1"
os.environ["SOE_PRICES_DIR"] = tempfile.mkdtemp(prefix="soe-prices-")
os.environ["SOE_LEAGUE"] = "Test League"
# nor poe2db: saved pages in data/poe2db are used when present, else PoB data with equal weights
os.environ["SOE_POE2DB"] = "offline"
# nor the auto-updater (GitHub, git, poe2db refresh)
os.environ["SOE_AUTOUPDATE"] = "0"
# tests never read the real game log or write the player's campaign, regex or desktop files
os.environ["SOE_LOGWATCH"] = "0"
os.environ["SOE_GAME_STATE"] = os.path.join(tempfile.mkdtemp(prefix="soe-game-"), "campaign.json")
os.environ["SOE_REGEX_FILE"] = os.path.join(tempfile.mkdtemp(prefix="soe-regex-"), "regex.json")
os.environ["SOE_NOTES_FILE"] = os.path.join(tempfile.mkdtemp(prefix="soe-notes-"), "notes.json")
os.environ["SOE_FILTER_SETTINGS"] = os.path.join(tempfile.mkdtemp(prefix="soe-filter-"), "lootfilter.json")
os.environ["SOE_DESKTOP_SETTINGS"] = os.path.join(tempfile.mkdtemp(prefix="soe-desk-"), "desktop.json")
os.environ["SOE_LINKS_FILE"] = os.path.join(tempfile.mkdtemp(prefix="soe-links-"), "links.json")
os.environ["SOE_PRICE_RULES"] = os.path.join(tempfile.mkdtemp(prefix="soe-rules-"), "price_rules.json")
os.environ["SOE_TREES"] = "offline"  # nor the game's tree data
os.environ["SOE_TREES_DIR"] = tempfile.mkdtemp(prefix="soe-trees-")
os.environ["SOE_ATLAS_FILE"] = os.path.join(tempfile.mkdtemp(prefix="soe-atlas-"), "atlas.json")
os.environ["SOE_MARKS_FILE"] = os.path.join(tempfile.mkdtemp(prefix="soe-marks-"), "marks.json")
os.environ["SOE_WALLPAPER_DIR"] = tempfile.mkdtemp(prefix="soe-wall-")
os.environ["SOE_STASH_FILE"] = os.path.join(tempfile.mkdtemp(prefix="soe-stash-"), "stash.json")
os.environ["SOE_PRICE_OVERRIDES"] = os.path.join(tempfile.mkdtemp(prefix="soe-own-"), "price_overrides.json")
os.environ["SOE_PRICE_SETTINGS"] = os.path.join(tempfile.mkdtemp(prefix="soe-league-"), "prices.json")
os.environ["SOE_LAST_BUILD"] = os.path.join(tempfile.mkdtemp(prefix="soe-last-"), "last_session.json")


@pytest.fixture(scope="session")
def kb_path(tmp_path_factory):
    """Knowledge base built once per test run into a temp file."""
    from soe.kb.build import build

    path = tmp_path_factory.mktemp("kb") / "kb.sqlite"
    info = build(path)
    assert info["gems"] > 500 and info["mods"] > 5000 and info["uniques"] > 300 and info["nodes"] > 3000
    return path


@pytest.fixture(scope="session")
def spirit_walker_code():
    return (BUILDS / "spirit_walker.txt").read_text(encoding="utf-8")
