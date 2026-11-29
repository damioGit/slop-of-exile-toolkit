"""Character import: not available.

poe.ninja's API rules (poe.ninja/docs/api, read 2026-11-29) allow third-party apps to use only the economy
endpoints; the builds / profiles API and every character endpoint are internal and "not available for third-party
use". The toolkit therefore does not fetch characters from poe.ninja. The player opens the character on the
poe.ninja website in a browser, copies its Path of Building code and pastes it into the toolkit.

GGG's official API could serve characters, but it needs the toolkit registered with GGG (OAuth); see
https://www.pathofexile.com/developer/docs. Until then this module only explains how to get the code.
"""
from __future__ import annotations

from soe.i18n import t


class Unavailable(ValueError):
    pass


def how_to() -> str:
    return t("Importing characters from poe.ninja is not allowed for apps (poe.ninja's API rules). Open your "
             "character on poe.ninja in the browser, use its Path of Building export, and paste the code here.",
             "Import postaci z poe.ninja jest zabroniony dla aplikacji (zasady API poe.ninja). Otwórz swoją postać "
             "na poe.ninja w przeglądarce, użyj eksportu do Path of Building i wklej kod tutaj.")


def fetch_character(ref: str, name: str | None = None, max_leagues: int = 8) -> dict:
    raise Unavailable(how_to())
