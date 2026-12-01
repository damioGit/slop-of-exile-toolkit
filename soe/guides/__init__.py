"""Short guides shipped with the toolkit: soe/guides/<id>.en.md and <id>.pl.md, first line "# Title"."""
from __future__ import annotations

from pathlib import Path

DIR = Path(__file__).parent
ORDER = ["toolkit", "league-start", "worth", "planning", "crafting", "desecration", "instilling", "loot-filter", "links"]


def _file(gid: str, lang: str) -> Path | None:
    for lg in (lang, "en"):
        f = DIR / f"{gid}.{lg}.md"
        if f.exists():
            return f
    return None


def listing(lang: str = "en") -> list[dict]:
    ids = ORDER + sorted({p.name.split(".")[0] for p in DIR.glob("*.md")} - set(ORDER))
    out = []
    for gid in ids:
        f = _file(gid, lang)
        if f:
            first = f.read_text(encoding="utf-8").splitlines()[0]
            out.append({"id": gid, "title": first.lstrip("# ").strip()})
    return out


def get(gid: str, lang: str = "en") -> str | None:
    if not gid.replace("-", "").isalnum():
        return None
    f = _file(gid, lang)
    return f.read_text(encoding="utf-8") if f else None
