"""Item names on the screen, from text that Windows recognised (soe/desktop/ocr.py), with their prices.

Recognised text has mistakes, and many names differ by one word or one digit ("Greater", "Level 19"). A name is
taken when it is there letter for letter, or when the text is very close to one name, clearly closer than to any
other, and has the same numbers. Anything less certain is left out: no price is better than a wrong one.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

CLOSE = 0.88   # how alike a misread name must be
MARGIN = 0.05  # and how much more alike than the next best one
MIN_CLOSE = 12  # shorter names ("Bear Idol", "Boar Idol") must be read letter for letter
MAX_LINES = 400
# words that tell otherwise equal names apart: never a reading mistake
APART = {"lesser", "greater", "perfect", "ancient", "gnawed", "preserved", "altered", "corrupted", "sinistral",
         "dextral"}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower().replace("’", "'").replace("'", "")).strip()


def _split(line: str) -> tuple[str, int]:
    """"3x Chaos Orb", "Chaos Orb x3" or "3 × Chaos Orb" -> ("Chaos Orb", 3)"""
    line = line.strip()
    m = re.match(r"^(\d{1,5})\s*[xX×]\s*(?=\D)(.+)$", line) or re.match(r"^(\d{1,5})\s+(?=[A-Za-z])(.+)$", line)
    if m:
        return m[2].strip(), int(m[1])
    m = re.match(r"^(.+?)\s*[xX×]\s*(\d{1,5})$", line)
    return (m[1].strip(), int(m[2])) if m else (line, 1)


def match(line: str, names: dict[str, str]) -> tuple[str, int, bool] | None:
    """(item name, how many, read exactly) for one line of text. `names`: norm(name) -> name."""
    text, n = _split(line)
    key = norm(text)
    if len(key) < 4:
        return None
    if key in names:
        return names[key], max(1, n), True
    if norm(line) in names:  # a name that starts or ends with a number
        return names[norm(line)], 1, True
    if len(key) < MIN_CLOSE:
        return None
    digits, words = re.findall(r"\d+", key), set(key.split())
    best, second = (0.0, ""), 0.0
    for k in names:
        if abs(len(k) - len(key)) > 4:
            continue
        sm = SequenceMatcher(None, key, k, autojunk=False)
        if sm.quick_ratio() < CLOSE - MARGIN:
            continue
        r = sm.ratio()
        if r > best[0]:
            best, second = (r, k), best[0]
        elif r > second:
            second = r
    r, k = best
    if r < CLOSE or r - second < MARGIN or re.findall(r"\d+", k) != digits or (set(k.split()) ^ words) & APART:
        return None
    return names[k], max(1, n), False


def find(lines: list, prices) -> dict:
    """{"items": [{"name", "qty", "divine", "text", "each", "exact", "seen"}] dearest first, "total", "lines"}."""
    from soe.prices.pricecheck import _fmt

    texts = [str(x)[:120] for x in lines if isinstance(x, str) and x.strip()][:MAX_LINES]
    names = {norm(rec["name"]): rec["name"] for rec in prices.index.values() if rec.get("name")}
    names.pop("", None)
    out = []
    for line in texts:
        hit = match(line, names)
        p = prices.price(hit[0]) if hit else None
        if not p or p.get("divine") is None:
            continue
        name, n, exact = hit
        worth = p["divine"] * n
        out.append({"name": name, "qty": n, "divine": worth, "text": _fmt(prices, worth), "each": _fmt(prices, p["divine"]),
                    "exact": exact, "seen": line})
    out.sort(key=lambda r: -r["divine"])
    return {"league": prices.league, "items": out, "lines": len(texts),
            "total": _fmt(prices, sum(r["divine"] for r in out)) if out else None}
