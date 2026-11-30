"""The player's "valuable mod" rules (data/user/price_rules.json).

A rule is one mod line with its numbers taken out ("#% increased movement speed") and the lowest value worth
noticing. The price overlay stars every mod that meets a rule, so a good roll stands out before the price loads.
Rules are only what the player marked: the toolkit does not guess which mods sell.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from soe.prices.trade import _norm

ROOT = Path(__file__).resolve().parents[2]
_lock = threading.Lock()


def _file() -> Path:
    return Path(os.environ.get("SOE_PRICE_RULES") or ROOT / "data" / "user" / "price_rules.json")


def mod_value(text: str) -> float | None:
    """The number a mod is judged by: the average of its numbers (like the trade site for "Adds # to #")."""
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]
    return sum(nums) / len(nums) if nums else None


def load() -> dict[str, float | None]:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def toggle(mod_text: str) -> dict[str, float | None]:
    """Mark a mod as valuable from its current value up, or remove its rule when this mod already meets it."""
    key = _norm(str(mod_text)[:300])
    if not key:
        raise ValueError("empty mod")
    with _lock:
        rules = load()
        if key in rules and matches(mod_text, rules):
            del rules[key]
        else:
            rules[key] = mod_value(mod_text)
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(rules, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, f)
    return rules


def matches(mod_text: str, rules: dict | None = None) -> bool:
    rules = load() if rules is None else rules
    key = _norm(mod_text)
    if key not in rules:
        return False
    need, have = rules[key], mod_value(mod_text)
    return need is None or (have is not None and have >= need)
