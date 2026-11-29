"""Saved search patterns: 8 slots, the first ones bound to Shift+1..4 in game (data/user/regex.json)."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILE = Path(os.environ.get("SOE_REGEX_FILE") or ROOT / "data" / "user" / "regex.json")
COUNT = 8


def _empty(i: int) -> dict:
    return {"slot": i + 1, "name": "", "ctx": "gear", "regex": "", "state": None}


def load() -> list[dict]:
    try:
        saved = json.loads(FILE.read_text(encoding="utf-8")).get("slots", [])
    except (OSError, ValueError):
        saved = []
    out = [_empty(i) for i in range(COUNT)]
    for s in saved:
        i = int(s.get("slot", 0)) - 1
        if 0 <= i < COUNT:
            out[i].update({k: s.get(k, out[i][k]) for k in ("name", "ctx", "regex", "state")})
    return out


def save(slots: list[dict]) -> list[dict]:
    cur = load()
    for s in slots:
        i = int(s.get("slot", 0)) - 1
        if 0 <= i < COUNT:
            cur[i].update({k: s[k] for k in ("name", "ctx", "regex", "state") if k in s})
            cur[i]["regex"] = str(cur[i]["regex"] or "")[:250]
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"slots": cur}, indent=2, ensure_ascii=False), encoding="utf-8")
    return cur


def regex_for(slot: int) -> str:
    s = load()
    return s[slot - 1]["regex"] if 1 <= slot <= COUNT else ""
