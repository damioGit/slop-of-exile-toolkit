"""Price check for an item copied in game.

- currency, fragments, essences, runes, soul cores, gems and uniques: poe.ninja (one lookup, no request to trade)
- rares, magic and normal gear (and uniques poe.ninja does not list): a search on the official trade site with the
  item's base and its explicit mods at ~85% of their rolls, the cheapest listings, converted to divine
- with a loaded build: the item measured in its slot with PoB (DPS, EHP, resistances), best of the two ring slots

Every price says where it came from. Trade searches are cached for 5 minutes per item, so pressing the hotkey
twice does not hit the site twice.
"""
from __future__ import annotations

import hashlib
import re
import statistics
import time
import urllib.parse

from soe.i18n import t as _t
from soe.items.parse import base_type, parse, pob_text, slots_for
from soe.prices import trade

GEAR = ("Normal", "Magic", "Rare", "Unique")
ROLL = 0.85            # search minimum = 85% of the item's roll
_CACHE: dict[str, tuple[float, dict]] = {}
CACHE_TTL = 300
HISTORY: list[dict] = []  # last checks, newest first (shown in the overlay)
HISTORY_MAX = 20


def _fmt(prices, div: float | None) -> str:
    """Like Prices.fmt, but cheap items show in chaos instead of "0 ex"."""
    ex, ch = prices.rates.get("exalted"), prices.rates.get("chaos")
    if div is not None and ex and div * ex < 0.95:
        return f"{div * ch:.1f} chaos" if ch else "< 1 ex"
    return prices.fmt(div)


def _key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _ninja(item: dict, prices) -> dict | None:
    names = []
    if item["rarity"] == "Unique":
        names.append(item["name"])
    else:
        names += [item["base"], item["name"]]
        if item["rarity"] == "Gem" and item.get("level"):
            names.insert(0, f"{item['base']} {item['level']}")
    for n in names:
        if not n:
            continue
        p = prices.price(n)
        if p:
            qty = item.get("stack") or 1
            each = p["divine"]
            return {"source": "poe.ninja", "league": prices.league, "name": p["name"], "each_divine": each,
                    "qty": qty, "divine": round(each * qty, 4), "text": _fmt(prices, each * qty),
                    "each_text": _fmt(prices, each), "volume": p.get("volume") or p.get("listings")}
    return None


def _scaled_min(mod: dict) -> float | None:
    vals = [r[0] for r in mod.get("ranges") or []] or None
    if vals is None:
        nums = re.findall(r"-?\d+(?:\.\d+)?", mod["text"])
        vals = [float(x) for x in nums]
    if not vals:
        return None
    v = sum(vals) / len(vals)  # "Adds 3 to 7" -> trade compares the average
    if v <= 0:
        return None
    return int(v * ROLL) if v >= 4 else v


# mods a weapon's DPS already includes: searched through the pDPS / eDPS filters instead
_DPS_MOD = re.compile(r"^(\d+% increased physical damage|adds \d+ to \d+ \w+ damage|\d+% increased attack speed|"
                      r"\+?\d+% to quality)$", re.I)  # whole lines: "Companions have ... Attack Speed" stays a mod


def _range_avg(v: str) -> float:
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", v or "")]
    return (nums[0] + nums[1]) / 2 if len(nums) >= 2 else (nums[0] if nums else 0.0)


def weapon_dps(item: dict) -> tuple[float, float]:
    """(physical DPS, elemental DPS) from the copied weapon's properties; (0, 0) for other items."""
    props = item.get("props") or {}
    aps = _range_avg(props.get("Attacks per Second", ""))
    if not aps:
        return 0.0, 0.0
    phys = _range_avg(props.get("Physical Damage", ""))
    ele = sum(_range_avg(props.get(k, "")) for k in ("Fire Damage", "Cold Damage", "Lightning Damage", "Elemental Damage"))
    return round(phys * aps, 1), round(ele * aps, 1)


def trade_filters(item: dict) -> tuple[list[dict], list[str]]:
    """Trade stat filters for the explicit mods (and desecrated/fractured), with the mods trade does not know.
    On weapons the damage mods are left to the DPS filters; local stats use their "(Local)" trade ids."""
    ids = trade.stat_ids()
    filters, unknown = [], []
    pdps, edps = weapon_dps(item)
    local = bool(item.get("props", {}).get("type")) or pdps or edps  # weapon / armour: local stats
    for m in item["mods"]:
        if m["source"] in ("implicit", "rune", "enchant"):
            continue
        if (pdps or edps) and _DPS_MOD.search(m["text"]):
            continue
        key = trade._norm(m["text"])
        sid_map = (ids.get(key + " (local)") if local else None) or ids.get(key)
        if not sid_map:
            unknown.append(m["text"])
            continue
        sid = (sid_map.get(m["source"]) or sid_map.get("explicit") or sid_map.get("fractured")
               or next(iter(sid_map.values())))
        f: dict = {"id": sid}
        mn = _scaled_min(m)
        if mn is not None:
            f["value"] = {"min": mn}
        filters.append(f)
    return filters, unknown


def _category(item_class: str) -> str | None:
    """Trade category for the game's Item Class ("Body Armours" -> armour.chest)."""
    c = item_class.lower().rstrip("s")
    for name, cat in trade.CATEGORY.items():
        n = name.lower()
        if c == n or c.startswith(n) or n.startswith(c) or (c == "focu" and n == "focus") or                 (c == "stave" and n == "staff"):
            return cat
    return None


def _query(item: dict, kb, filters: list[dict], loose: float = 1.0) -> dict:
    q: dict = {"status": {"option": "securable"}, "filters": {}}
    if item["rarity"] == "Unique":
        q["name"] = item["name"]
        q["type"] = item["base"]
    else:
        base = base_type(item, kb)
        known = kb.base(base) if (kb is not None and base) else None
        if base and (kb is None or known):
            q["type"] = base
        elif item.get("class"):
            cat = _category(item["class"])
            if cat:
                q["filters"]["type_filters"] = {"filters": {"category": {"option": cat}}}
        q["filters"].setdefault("type_filters", {"filters": {}})["filters"]["rarity"] = {"option": "nonunique"}
    pdps, edps = weapon_dps(item)
    if pdps or edps:
        wf = {}
        if pdps >= 20:
            wf["pdps"] = {"min": int(pdps * ROLL * loose)}
        if edps >= 20:
            wf["edps"] = {"min": int(edps * ROLL * loose)}
        if wf:
            q["filters"]["equipment_filters"] = {"filters": wf}
    if filters:
        n = len(filters)
        # 1-2 mods must match; with more, about 60% of them (similar items, not this exact one)
        need = n if n <= 2 else max(2, -(-n * 6 // 10))
        if loose < 1:
            need = max(1, need - 1)
        group = {"type": "and", "filters": filters} if need >= n else \
            {"type": "count", "value": {"min": need}, "filters": filters}
        q["stats"] = [group]
    if item["rarity"] != "Unique" and not filters and item.get("ilvl"):
        # a white/magic base without useful mods: price by item level (crafting bases)
        q["filters"].setdefault("type_filters", {"filters": {}})["filters"]["ilvl"] = {"min": item["ilvl"]}
    if item.get("corrupted"):
        q["filters"].setdefault("misc_filters", {"filters": {}})["filters"]["corrupted"] = {"option": "true"}
    return {"query": q, "sort": {"price": "asc"}}


def _trade(item: dict, kb, prices, limit: int = 10) -> dict:
    filters, unknown = trade_filters(item)
    league = prices.league
    loose = 1.0
    for loose in (1.0, 0.8):  # nothing listed: once more with lower minimums and one mod less
        f2 = [{**f, "value": {"min": round(f["value"]["min"] * loose, 1)}} if f.get("value") else f for f in filters]
        res = trade._req(f"{trade.API}/search/poe2/{urllib.parse.quote(league)}", _query(item, kb, f2, loose))
        if res.get("result") or not (filters or weapon_dps(item) != (0, 0)):
            break
    ids, qid = res.get("result", []), res.get("id")
    link = f"{trade.SITE}/{urllib.parse.quote(league)}/{qid}" if qid else None
    out = {"source": "trade", "league": league, "found": res.get("total", len(ids)), "link": link,
           "searched": len(filters), "unknown_mods": unknown, "listings": [], "loosened": loose < 1,
           "dps": dict(zip(("pdps", "edps"), weapon_dps(item))) if weapon_dps(item) != (0, 0) else None}
    if not ids:
        return out
    fetched = trade._req(f"{trade.API}/fetch/{','.join(ids[:limit])}?query={qid}&realm=poe2")
    divs = []  # (divine, listing price as the seller wrote it)
    for r in fetched.get("result", []):
        price = ((r or {}).get("listing") or {}).get("price") or {}
        amount, cur = price.get("amount"), price.get("currency")
        if amount is None or not cur:
            continue
        if cur == "divine":
            div = amount
        else:
            p = prices.price(trade.CURRENCY_NAME.get(cur, cur))
            div = amount * p["divine"] if p else None
        it = r.get("item") or {}
        out["listings"].append({"price": f"{amount:g} {cur}", "divine": round(div, 4) if div is not None else None,
                                "text": _fmt(prices, div) if div is not None else f"{amount:g} {cur}",
                                "ilvl": it.get("ilvl"),
                                "online": bool(((r.get("listing") or {}).get("account") or {}).get("online"))})
        if div is not None:
            divs.append((div, f"{amount:g} {cur}"))
    if divs:
        divs.sort()
        # the cheapest listing is often a price fixer: the estimate is the median of the cheapest few
        cheap = [d for d, _ in divs[: max(3, len(divs) // 2)]]
        est = statistics.median(cheap)
        out.update({"divine": round(est, 4), "text": _fmt(prices, est), "min_text": divs[0][1],
                    "max_text": divs[-1][1]})
    return out


def build_impact(item: dict, session) -> dict | None:
    """The item in its slot of the loaded build. Rings: the better of the two ring slots."""
    from soe.advisor.session import diff
    from soe.optimize.objective import Objective

    if session is None or not getattr(session, "base", None) or item["rarity"] not in GEAR:
        return None
    if item.get("unidentified"):
        return {"note": _t("Unidentified: identify it to compare with your build.",
                           "Niezidentyfikowany: zidentyfikuj, żeby porównać z buildem.")}
    slots = slots_for(item, session.kb)
    if not slots:
        return None
    raw = pob_text(item, session.kb)
    obj = Objective()
    best = None
    for slot in slots:
        try:
            w = session.pob.whatif(slot=slot, item_raw=raw)
        except Exception:
            continue
        w.pop("points", None)
        ex = obj.explain(w, session.base)
        cur = session.item(slot)
        row = {"slot": session.pob.resolve_slot(slot), "replaces": (cur or {}).get("name"), **ex,
               "changes": diff(session.base, w)}
        if best is None or row["score"] > best["score"]:
            best = row
    return best


def check(text: str, session=None, prices=None, use_trade: bool = True, lock=None) -> dict:
    """Price (and build impact) for one copied item."""
    from soe.prices import default_prices

    item = parse(text)
    prices = prices or default_prices()
    kb = getattr(session, "kb", None)
    if kb is None:
        try:
            from soe.kb.query import KB
            kb = KB()
        except Exception:
            kb = None
    key = _key(text)
    hit = _CACHE.get(key)
    price = None
    if hit and time.time() - hit[0] < CACHE_TTL:
        price = hit[1]
    else:
        price = _ninja(item, prices)
        if price is None and use_trade and item["rarity"] in GEAR:
            try:
                price = _trade(item, kb, prices)
            except trade.TradeError as e:
                price = {"source": "trade", "error": str(e)}
        if price is None:
            price = {"source": None, "note": _t("No price: poe.ninja does not list it and it is not gear.",
                                                "Brak ceny: poe.ninja tego nie wycenia, a to nie jest ekwipunek.")}
        if not price.get("error"):
            _CACHE[key] = (time.time(), price)
    if lock is not None:
        with lock:
            impact = build_impact(item, session)
    else:
        impact = build_impact(item, session)
    res = {"item": item, "price": price, "build": impact, "checked_at": int(time.time()), "raw": text}
    # the same item again moves to the top instead of filling the history
    HISTORY[:] = [h for h in HISTORY if h["raw"] != text]
    HISTORY.insert(0, {"name": item["name"], "base": item["base"], "rarity": item["rarity"],
                       "text": price.get("text"), "source": price.get("source"), "at": res["checked_at"],
                       "divine": price.get("divine"), "raw": text})
    del HISTORY[HISTORY_MAX:]
    return res

