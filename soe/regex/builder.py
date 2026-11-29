"""Shortest search patterns for the game's search box (stash, vendors, waystones, tablets, relics).

The game's search takes terms separated by spaces (all must match); a term in quotes is a regular expression,
`a|b` matches either, a term starting with `!` must not match. It runs on the whole item text, case-insensitive,
up to 250 characters.

For each thing you want, the builder picks the shortest piece of text that every wanted line contains and that no
other line of the context contains (checked against every mod line from poe2db / the knowledge base). When no
single piece covers all wanted lines it covers them with several, fewest characters first. A minimum value
("movement speed at least 25%") becomes a number pattern bound to the text right after the number.
"""
from __future__ import annotations

import re

from soe.regex import data

LIMIT = 250
_SPECIAL = set(".^$*+?()[]{}|\\\"#")
MAX_PIECE = 24


def at_least(n: int) -> str:
    """Regex for integers >= n. The game matches substrings, and a piece of a number is never bigger than the
    number, so any match means the whole number is at least n."""
    if n <= 0:
        return r"\d+"
    s = str(n)
    d = len(s)
    alts = []
    for i, ch in enumerate(s):
        dig = int(ch)
        rest = r"\d" * (d - i - 1)
        if i == d - 1:
            alts.append(s[:i] + ("\\d" if dig == 0 else ch if dig == 9 else f"[{dig}-9]"))
        elif dig < 9:
            nxt = dig + 1
            alts.append(s[:i] + (str(nxt) if nxt == 9 else f"[{nxt}-9]") + rest)
    alts.append(r"\d" * (d + 1))
    # "1[5-9]|[2-9]\d|\d\d\d": keep only what can occur (values over 999 do not exist on these lines)
    return alts[0] if len(alts) == 1 else "(" + "|".join(alts) + ")"


def _pieces(line: str):
    """Plain pieces of a line (never across a number); a piece at the start/end of the line also comes anchored."""
    segs = line.split("#")
    for si, seg in enumerate(segs):
        n = len(seg)
        for i in range(n):
            for j in range(i + 2, min(n, i + MAX_PIECE) + 1):
                p = seg[i:j]
                if not p.strip() or set(p) & _SPECIAL:
                    continue
                yield p
                if si == len(segs) - 1 and j == n:
                    yield p + "$"
                if si == 0 and i == 0:
                    yield "^" + p


def _hit(piece: str, line: str) -> bool:
    if piece.startswith("^"):
        return line.startswith(piece[1:])
    if piece.endswith("$"):
        return line.endswith(piece[:-1])
    return piece in line


def cover(targets: list[str], others: list[str]) -> list[str]:
    """Fewest-characters set of pieces: every target contains one, no other line contains any."""
    blob = chr(10).join(others)
    left = list(dict.fromkeys(targets))
    chosen: list[str] = []
    while left:
        best, best_key = None, None
        seen = set()
        for t in left:
            for p in _pieces(t):
                if p in seen:
                    continue
                seen.add(p)
                if p.endswith("$"):
                    if any(o.endswith(p[:-1]) for o in others):
                        continue
                elif p.startswith("^"):
                    if any(o.startswith(p[1:]) for o in others):
                        continue
                elif p in blob:
                    continue
                cov = sum(1 for x in left if _hit(p, x))
                key = (cov / (len(p) + 1), -len(p))
                if best_key is None or key > best_key:
                    best, best_key = p, key
        if best is None:  # a target equal to (or inside) another line: use its longest piece
            best = max(left[0].split("#"), key=len).strip() or left[0]
        chosen.append(best)
        left = [x for x in left if not _hit(best, x)]
    return chosen


def _esc(p: str) -> str:
    """Escape regex characters, keeping a leading ^ and a trailing $ anchor."""
    head = "^" if p.startswith("^") else ""
    tail = "$" if p.endswith("$") and len(p) > 1 else ""
    core = p[len(head): len(p) - len(tail)]
    return head + re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", core) + tail


def threshold(target: str, others: list[str], n: int) -> str:
    """Pattern for one line with one number: the number at least n, then enough text to be unique.
    Two shapes are tried, the shorter wins: '25% increased mov' and '25% i.+mov'."""
    before, _, after = target.partition("#")
    num = at_least(n)
    other_set = [o for o in others if "#" in o]
    if len(after.strip()) < 2:
        # the number ends the line ("Waystone Tier: 15"): the shortest unique end of the text before it
        for k in range(1, len(before) + 1):
            p = before[-k:]
            if set(p) & _SPECIAL:
                break
            if not any((p + "#") in o for o in other_set):
                return _esc(p) + num
        return _esc(before) + num
    # shape A: the number and the shortest unique start of the text after it
    a = None
    for k in range(1, len(after) + 1):
        p = after[:k]
        if set(p) & _SPECIAL:
            break
        if not any(("#" + p) in o for o in other_set):
            a = num + _esc(p)
            break
    if a is None:
        # the whole rest of the line is shared with longer lines: anchor it at the line end
        a = num + _esc(after) + ("$" if not any(o.endswith("#" + after) for o in other_set) else "")
    # shape B: number, a few characters, any text, then a unique piece further on
    best = a
    for k in range(1, 4):
        head = after[:k]
        if set(head) & _SPECIAL:
            continue
        for piece in sorted(set(_pieces(after[k:])), key=len):
            if piece.startswith("^"):
                continue
            tail = "$" if piece.endswith("$") else ""
            rx = re.compile(re.escape("#" + head) + ".+" + re.escape(piece.rstrip("$")) + tail)
            if rx.search("#" + after) and not any(rx.search(o) for o in other_set):
                cand = num + _esc(head) + ".+" + _esc(piece)
                if len(cand) < len(best):
                    best = cand
                break
    return best


def _quote(alts: list[str], negate: bool = False) -> str:
    body = "|".join(dict.fromkeys(alts))
    return f'"{"!" if negate else ""}{body}"'


def build(ctx: str, wants: list[dict], avoid: list[dict] | None = None, match_all: bool = False,
          kb=None) -> dict:
    """wants/avoid: [{'lines': [normalised lines], 'min': int|None, 'label': str}].
    -> {'regex', 'length', 'over_limit', 'parts': [{'label', 'pattern'}], 'warnings'}"""
    universe = data.lines(ctx, kb)
    if not universe:
        raise ValueError(f"no mod lines for {ctx} (poe2db not reachable and nothing cached)")
    parts, warnings = [], []
    want_set = {ln for w in wants for ln in w["lines"]}
    for w in wants:
        lines = [data.norm(x) for x in w["lines"]]
        others = [u for u in universe if u not in lines]
        if w.get("min") and len(lines) == 1 and lines[0].count("#") == 1:
            pat = threshold(lines[0], others, int(w["min"]))
        else:
            if w.get("min"):
                warnings.append(f"{w.get('label') or lines[0]}: a minimum works on one line with one number; ignored")
            # other wanted lines may share a piece: they are wanted too, so they do not count against it
            others = [u for u in others if u not in want_set]
            pat = "|".join(_esc(p) for p in cover(lines, others))
        parts.append({"label": w.get("label") or lines[0], "pattern": pat})
    avoid_parts = []
    for a in avoid or []:
        lines = [data.norm(x) for x in a["lines"]]
        others = [u for u in universe if u not in lines and u not in want_set]
        pat = "|".join(_esc(p) for p in cover(lines, others))
        avoid_parts.append({"label": a.get("label") or lines[0], "pattern": pat})
    terms = []
    if parts:
        terms += [_quote([p["pattern"]]) for p in parts] if match_all else [_quote([p["pattern"] for p in parts])]
    if avoid_parts:
        terms.append(_quote([p["pattern"] for p in avoid_parts], negate=True))
    regex = " ".join(terms)
    return {"regex": regex, "length": len(regex), "over_limit": len(regex) > LIMIT, "parts": parts,
            "avoid": avoid_parts, "warnings": warnings}


def matches(regex_term: str, line: str) -> bool:
    """Does one quoted term match a normalised line (numbers as given)? For tests and the preview."""
    neg = regex_term.startswith('"!')
    body = regex_term.strip('"').lstrip("!")
    hit = re.search(body, line, re.I) is not None
    return not hit if neg else hit
