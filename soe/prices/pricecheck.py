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
import json
import re
import statistics
import time
import urllib.parse

from soe.i18n import t as _t
from soe.items.craft import resolve_ranges
from soe.items.parse import base_type, parse, pob_text, slots_for
from soe.prices import trade
from soe.prices.rules import load as load_rules, matches as rule_matches, mod_value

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
            return {"source": p.get("source") or "poe.ninja", "league": prices.league, "name": p["name"], "each_divine": each,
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


def at_max_quality(item: dict, top: int = 20) -> list[dict]:
    """What a weapon's physical DPS or an armour's defences become at 20% quality: [{"name", "now", "then"}]. Quality
    is a "more" multiplier on them, so the value grows by (100 + 20) / (100 + now). Nothing for a corrupted item
    (its quality cannot change) or one that already has it."""
    q = item.get("quality") or 0
    if item.get("corrupted") or item.get("unidentified") or q >= top:
        return []
    props = item.get("props") or {}
    k = (100 + top) / (100 + q)
    pdps = weapon_dps(item)[0]
    if pdps:
        edps = weapon_dps(item)[1]
        rows = [(_t("Physical DPS", "Fizyczne DPS"), pdps, pdps * k)]
        if edps:
            rows.append((_t("Total DPS", "Łączne DPS"), pdps + edps, pdps * k + edps))
    else:
        rows = [(label, v, v * k) for key, label in (
            ("Armour", _t("Armour", "Pancerz")), ("Evasion Rating", _t("Evasion", "Unik")),
            ("Energy Shield", "Energy Shield")) if (v := _range_avg(props.get(key, "")))]
    return [{"name": n, "now": round(a), "then": round(b)} for n, a, b in rows]


def search_rows(item: dict) -> tuple[list[dict], list[str]]:
    """Everything the item can be searched by, as rows the player can switch: {"id", "text", "source", "value",
    "min", "on"}; and the mods the trade site does not know. Weapon DPS are rows too ("pdps", "edps"); the damage
    mods inside them, implicits, runes and enchants start switched off."""
    ids = trade.stat_ids()
    rows, unknown = [], []
    pdps, edps = weapon_dps(item)
    for key, label, v in (("pdps", _t("Physical DPS", "Fizyczne DPS"), pdps),
                          ("edps", _t("Elemental DPS", "Żywiołowe DPS"), edps)):
        if v >= 20:
            rows.append({"id": key, "text": label, "source": "dps", "value": v, "min": int(v * ROLL), "on": True})
    weapon = bool(pdps or edps)
    local = bool(item.get("props", {}).get("type")) or weapon  # weapon / armour: local stats
    for m in item["mods"]:
        key = trade._norm(m["text"])
        sid_map = (ids.get(key + " (local)") if local else None) or ids.get(key)
        side = m["source"] in ("implicit", "rune", "enchant")
        in_dps = weapon and bool(_DPS_MOD.search(m["text"]))
        if not sid_map:
            if not side and not in_dps:
                unknown.append(m["text"])
            continue
        src = "augment" if m["source"] == "rune" else m["source"]
        if side and src not in sid_map:
            continue  # e.g. an implicit the site only knows as an explicit: another stat
        sid = (sid_map.get(src) or sid_map.get("explicit") or sid_map.get("fractured")
               or next(iter(sid_map.values())))
        rows.append({"id": sid, "text": m["text"], "source": m["source"], "value": mod_value(m["text"]),
                     "min": _scaled_min(m), "on": not side and not in_dps})
    return rows, unknown


def _default_need(n: int) -> int:
    # 1-2 mods must match; with more, about 60% of them (similar items, not this exact one)
    return n if n <= 2 else max(2, -(-n * 6 // 10))


def options(item: dict, kb=None) -> dict:
    """The default search, for the overlay's filter panel."""
    rows, _ = search_rows(item)
    n = sum(1 for r in rows if r["on"] and r["source"] != "dps")
    return {"rows": rows, "base": base_type(item, kb) if _category(item.get("class")) else None,
            "use_base": _default_use_base(item), "need": _default_need(n)}


def apply_search(item: dict, search: dict) -> tuple[list[dict], dict]:
    """The player's choice from the filter panel -> (filters, choice). Rows are named by their index in
    `search_rows`, so nothing but this item's own stats can be searched."""
    rows, _ = search_rows(item)
    out = []
    for r in search.get("rows") or []:
        i = r.get("i")
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(rows):
            raise ValueError("unknown filter row")
        mn = r.get("min")
        if mn is not None and (isinstance(mn, bool) or not isinstance(mn, (int, float))):
            raise ValueError("a minimum must be a number")
        out.append((rows[i], mn))
    filters = [{"id": r["id"], **({"value": {"min": mn}} if mn is not None else {})}
               for r, mn in out if r["source"] != "dps"]
    need = search.get("need")
    need = int(need) if isinstance(need, (int, float)) and not isinstance(need, bool) else len(filters)
    return filters, {"dps": {r["id"]: mn for r, mn in out if r["source"] == "dps"},
                     "use_base": bool(search.get("use_base", True)), "need": max(1, min(need, max(1, len(filters))))}


def trade_filters(item: dict) -> tuple[list[dict], list[str]]:
    """Trade stat filters of the default search, with the mods trade does not know."""
    rows, unknown = search_rows(item)
    return [{"id": r["id"], **({"value": {"min": r["min"]}} if r["min"] is not None else {})}
            for r in rows if r["on"] and r["source"] != "dps"], unknown


def annotate_tiers(item: dict, kb) -> None:
    """Fill in each mod's tier, how many tiers there are and this tier's range from the base's mod pool, so plain
    Ctrl+C is enough. Only when the line is one whole mod in every set of mods that explains the item (a line can be
    two mods added up, or part of a hybrid); a tier the game itself copied is kept."""
    if kb is None or item["rarity"] not in ("Magic", "Rare") or item.get("unidentified"):
        return
    base = base_type(item, kb)
    if not base or not kb.base(base):
        return
    from soe.items.craft import _matches, identify, pool_by_group
    from soe.items.rolls import sole_groups

    groups = pool_by_group(kb, base, 100)  # every tier of the base, so T1 is the best there is
    sole = sole_groups(item, kb, kb.base(base))
    if sole is None:
        return
    for m in item["mods"]:
        if m["source"] in ("implicit", "rune", "enchant", "desecrated") or m.get("tier"):
            continue
        found = identify(m["text"], groups)
        if len(found) != 1:
            continue
        side, grp, tier = found[0]
        if sole.get(m["text"]) != (side, grp):
            continue
        tiers = groups.get((side, grp)) or []
        if not 1 <= tier <= len(tiers) or " / " in tiers[tier - 1]["text"]:
            continue  # out of range, or one line of a hybrid mod
        # neighbouring tiers can overlap ("Adds 24 to 36" fits two of them): then every one that fits is named
        fit = [i for i, x in enumerate(tiers, 1) if _matches(m["text"], x["text"])] or [tier]
        m.update(tier=fit[0], tier_to=fit[-1], tiers=len(tiers), kind=side.lower(),
                 tier_text="; ".join(tiers[i - 1]["text"] for i in fit))


# Item Class names whose plural hides the trade category's name
_CLASS_CATEGORY = {"quarterstaves": "weapon.warstaff", "staves": "weapon.staff", "foci": "armour.focus",
                   "jewels": "jewel"}


def _category(item_class: str) -> str | None:
    """Trade category for the game's Item Class ("Body Armours" -> armour.chest)."""
    low = (item_class or "").lower().strip()
    if low in _CLASS_CATEGORY:
        return _CLASS_CATEGORY[low]
    c = low.rstrip("s")
    if not c:
        return None
    for name, cat in trade.CATEGORY.items():
        n = name.lower()
        if c == n or c.startswith(n) or n.startswith(c):
            return cat
    return None


def _default_use_base(item: dict) -> bool:
    """Rare and magic weapons are searched across their whole class: the base is already inside the DPS, and one
    base alone leaves a few overpriced listings. Everything else keeps its base (defences, implicits)."""
    return not (item["rarity"] in ("Magic", "Rare") and weapon_dps(item) != (0, 0) and _category(item.get("class")))


def _query(item: dict, kb, filters: list[dict], loose: float = 1.0, choice: dict | None = None) -> dict:
    q: dict = {"status": {"option": "securable"}, "filters": {}}
    if item["rarity"] == "Unique":
        q["name"] = item["name"]
        q["type"] = item["base"]
    else:
        base = base_type(item, kb)
        known = kb.base(base) if (kb is not None and base) else None
        use_base = choice["use_base"] if choice is not None else _default_use_base(item)
        cat = _category(item.get("class"))
        # without a known category the base stays: a search across every kind of item would mean nothing
        if base and (kb is None or known) and (use_base or not cat):
            q["type"] = base
        elif cat:
            q["filters"]["type_filters"] = {"filters": {"category": {"option": cat}}}
        q["filters"].setdefault("type_filters", {"filters": {}})["filters"]["rarity"] = {"option": "nonunique"}
    if choice is not None:
        wf = {k: {"min": v} for k, v in choice["dps"].items() if v is not None}
    else:
        wf = {k: {"min": int(v * ROLL * loose)} for k, v in zip(("pdps", "edps"), weapon_dps(item)) if v >= 20}
    if wf:
        q["filters"]["equipment_filters"] = {"filters": wf}
    if filters:
        n = len(filters)
        need = choice["need"] if choice is not None else _default_need(n)
        if loose < 1:
            need = max(1, need - 1)
        group = {"type": "and", "filters": filters} if need >= n else \
            {"type": "count", "value": {"min": need}, "filters": filters}
        q["stats"] = [group]
    if item["rarity"] != "Unique" and not filters and not wf and item.get("ilvl"):
        # a white/magic base without useful mods: price by item level (crafting bases)
        q["filters"].setdefault("type_filters", {"filters": {}})["filters"]["ilvl"] = {"min": item["ilvl"]}
    if item.get("corrupted"):
        q["filters"].setdefault("misc_filters", {"filters": {}})["filters"]["corrupted"] = {"option": "true"}
    return {"query": q, "sort": {"price": "asc"}}


def _trade(item: dict, kb, prices, limit: int = 10, search: dict | None = None) -> dict:
    filters, unknown = trade_filters(item)
    choice = None
    if search is not None:
        filters, choice = apply_search(item, search)
    league = prices.league
    loose = 1.0
    # nothing listed: once more with lower minimums and one mod less (never behind the player's own filters)
    for loose in ((1.0, 0.8) if choice is None else (1.0,)):
        f2 = [{**f, "value": {"min": round(f["value"]["min"] * loose, 1)}} if f.get("value") else f for f in filters]
        res = trade._req(f"{trade.API}/search/poe2/{urllib.parse.quote(league)}", 
                         _query(item, kb, f2, loose, choice))
        if res.get("result") or not (filters or weapon_dps(item) != (0, 0)):
            break
    ids, qid = res.get("result", []), res.get("id")
    link = f"{trade.SITE}/{urllib.parse.quote(league)}/{qid}" if qid else None
    out = {"source": "trade", "league": league, "found": res.get("total", len(ids)), "link": link,
           "searched": len(filters), "unknown_mods": unknown, "listings": [], "loosened": loose < 1,
           "custom": choice is not None,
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


def check(text: str, session=None, prices=None, use_trade: bool = True, lock=None, search: dict | None = None,
          keep: bool = True) -> dict:
    """Price (and build impact) for one copied item. `search` = the player's own filters (see `apply_search`):
    then the price always comes from the trade site. keep=False: a quick look that stays out of the history."""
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
    if search is not None and item["rarity"] not in GEAR:
        raise ValueError("only gear can be searched with filters")
    key = _key(prices.league + text + (json.dumps(search, sort_keys=True) if search is not None else ""))
    hit = _CACHE.get(key)
    price = None
    if hit and time.time() - hit[0] < CACHE_TTL:
        price = hit[1]
    else:
        price = _ninja(item, prices) if search is None else None
        if price is None and use_trade and item["rarity"] in GEAR:
            try:
                price = _trade(item, kb, prices, search=search)
            except trade.TradeError as e:
                price = {"source": "trade", "error": str(e)}
        if price is None:
            price = {"source": None, "note": _t("No saved price. The full price check searches for it on trade.",
                                                "Brak zapisanej ceny. Pełna wycena poszuka go na trade.")
                     if item["rarity"] in GEAR and not use_trade else
                     _t("No price: no price source lists it and it is not gear.",
                        "Brak ceny: żadne źródło cen tego nie ma, a to nie jest ekwipunek.")}
        if not price.get("error") and price.get("source"):
            _CACHE[key] = (time.time(), price)
    if lock is not None:
        with lock:
            impact = build_impact(item, session)
    else:
        impact = build_impact(item, session)
    try:
        annotate_tiers(item, kb)
    except Exception:  # tiers are a nicety: the price must show without them
        pass
    rules = load_rules()
    for m in item["mods"]:
        m["valuable"] = rule_matches(m["text"], rules)
    rolls = None
    try:
        from soe.items.rolls import analyse

        rolls = analyse(item, kb)
        for r in (rolls or {}).get("rows", []):
            # a mod with a rule of the player's that its best tier here can meet
            r["valuable"] = any(rule_matches(resolve_ranges(p, "max"), rules) for p in r["text"].split(" / "))
    except Exception as e:  # never in the way of the price
        print("what can roll failed:", type(e).__name__, e)
    opts = None
    if use_trade and item["rarity"] in GEAR:
        try:
            opts = options(item, kb)
        except trade.TradeError:
            pass  # the list of stats could not be fetched
    res = {"item": item, "price": price, "build": impact, "checked_at": int(time.time()), "raw": text,
           "options": opts, "rolls": rolls, "search": search, "max_quality": at_max_quality(item),
           "rates": {k: prices.rates.get(k) for k in ("exalted", "chaos")}}
    if not keep:
        return res
    # the same item again moves to the top instead of filling the history
    HISTORY[:] = [h for h in HISTORY if h["raw"] != text]
    HISTORY.insert(0, {"name": item["name"], "base": item["base"], "rarity": item["rarity"],
                       "text": price.get("text"), "source": price.get("source"), "at": res["checked_at"],
                       "divine": price.get("divine"), "raw": text, "search": search})
    del HISTORY[HISTORY_MAX:]
    return res

