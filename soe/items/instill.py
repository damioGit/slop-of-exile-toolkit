"""Instilling: three Liquid Emotions on an amulet allocate one Notable Passive Skill (no path needed).

Rules (poe2db "Liquid Emotions", 2026-11): only amulets; the recipe is three emotions in a set order; a notable you
already have on the tree gives nothing a second time. Recipes come from Path of Building's tree data (the tree
version of the knowledge base), prices from poe.ninja.

Each emotion is one item, by its strength: Ire/Guilt/Greed are "Diluted Liquid ...", Paranoia/Envy/Disgust/Despair
"Liquid ...", Fear/Suffering/Isolation "Concentrated Liquid ...", Contempt/Ferocity/Melancholy "Potent Liquid ...".
"""
from __future__ import annotations

import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

from soe.i18n import t

ROOT = Path(__file__).resolve().parents[2]
TREE_DIR = ROOT / "vendor" / "PathOfBuilding-PoE2" / "src" / "TreeData"
PREFIX = {"Ire": "Diluted Liquid", "Guilt": "Diluted Liquid", "Greed": "Diluted Liquid",
          "Paranoia": "Liquid", "Envy": "Liquid", "Disgust": "Liquid", "Despair": "Liquid",
          "Fear": "Concentrated Liquid", "Suffering": "Concentrated Liquid", "Isolation": "Concentrated Liquid",
          "Contempt": "Potent Liquid", "Ferocity": "Potent Liquid", "Melancholy": "Potent Liquid"}
ORDER = list(PREFIX)  # weakest to strongest


def item_name(emotion: str) -> str:
    return f"{PREFIX.get(emotion, 'Liquid')} {emotion}"


@lru_cache(maxsize=4)
def recipes(tree_version: str) -> dict[int, dict]:
    """node id -> {"name", "recipe": [3 emotions], "stats"} for every notable that can be instilled."""
    f = TREE_DIR / tree_version / "tree.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    out = {}
    for k, n in data.get("nodes", {}).items():
        if n.get("recipe") and str(k).isdigit():
            out[int(k)] = {"id": int(k), "name": n.get("name"), "recipe": list(n["recipe"]), "stats": n.get("stats") or []}
    return out


def _price(prices, emotion: str) -> float | None:
    p = prices.price(item_name(emotion)) if prices else None
    return p["divine"] if p else None


def cost(prices, recipe: list[str]) -> dict:
    each = [_price(prices, e) for e in recipe]
    known = [x for x in each if x is not None]
    return {"items": [item_name(e) for e in recipe], "each_divine": each,
            "divine": round(sum(known), 4) if len(known) == len(each) else None,
            "known_divine": round(sum(known), 4),  # the priced part when some emotion is not on poe.ninja
            "unpriced": [item_name(e) for e, x in zip(recipe, each) if x is None]}


def lookup(tree_version: str, emotions: list[str]) -> list[dict]:
    """Notables these three emotions give (order matters in game; same emotions in another order are listed too)."""
    want = Counter(e.capitalize() for e in emotions)
    out = []
    for r in recipes(tree_version).values():
        if Counter(r["recipe"]) == want:
            out.append({**r, "exact_order": [e.capitalize() for e in emotions] == r["recipe"]})
    out.sort(key=lambda r: not r["exact_order"])
    return out


def rank(session, objective=None, limit: int = 25, prices=None, max_divine: float | None = None) -> dict:
    """Every instillable notable the build does not have, measured in PoB as if allocated (no path), best first."""
    from soe.advisor.session import diff
    from soe.optimize.objective import Objective

    session._need_build()
    obj = objective or Objective()
    tv = session.kb.meta().get("tree_version") or "0_5"
    allocated = {n["id"] for n in session.pob.allocated_nodes()}
    rows = []
    for nid, r in recipes(tv).items():
        if nid in allocated:
            continue
        c = cost(prices, r["recipe"])
        if max_divine is not None and c["divine"] is not None and c["divine"] > max_divine:
            continue
        try:
            w = session.pob.whatif(add_nodes=[nid], with_path=False)
        except Exception:
            continue
        w.pop("points", None)
        ex = obj.explain(w, session.base)
        if ex["score"] <= 0.05:
            continue
        rows.append({**r, **ex, "cost": c, "changes": diff(session.base, w),
                     "per_divine": round(ex["score"] / c["divine"], 2) if c["divine"] else None})
    rows.sort(key=lambda x: x["score"], reverse=True)
    return {"tree_version": tv, "checked": len(recipes(tv)), "items": rows[:limit],
            "note": t("Measured in PoB as if the notable were allocated without a path, under the current config. "
                      "Only amulets can be instilled; a notable you already have gives nothing twice.",
                      "Policzone w PoB, jakby notable był wzięty bez ścieżki, przy obecnym configu. Instilling działa "
                      "tylko na amuletach; notable, który już masz, nie da nic drugi raz.")}
