"""Quick Upgrade: the best items on the trade site for a slot, by what this build values, under a budget.

1. Stat weights measured in PoB (soe.optimize.stat_weights) rank the stats the trade site knows.
2. The mods that make the current item strong (removing one costs real score) stay as minimum filters, so an
   "upgrade" does not drop the resistances or the skill levels the build relies on.
3. The trade site's weighted search needs a login, so the search asks for at least 2 of the build's most valuable
   stats, the most expensive listings under the budget first (with no budget: the cheapest).
4. Every listing goes into the slot in PoB; the list is ranked by measured gain, with gain per divine.

Two requests per slot (search + fetch). Nothing is bought.
"""
from __future__ import annotations

import re
import urllib.parse

from soe.i18n import t
from soe.prices import trade

SLOTS = ["Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Belt"]


def _amount(line: str) -> float:
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", line)]
    if not nums:
        return 1.0
    if line.lower().startswith("adds") and len(nums) >= 2:
        return (nums[0] + nums[1]) / 2  # trade compares the average of "Adds # to #"
    return nums[0]


def slot_lines(kb, base_name: str) -> set[str]:
    """Normalised texts of every mod that can roll on the base (so the search asks only for possible stats)."""
    out = set()
    for m in kb.mod_pool(base_name):
        for part in re.split(r"\n| / ", m["text"] or ""):
            out.add(trade._norm(part))
    return out


def trade_weights(weights: list[dict], possible: set[str] | None = None) -> list[dict]:
    """Stat weight rows -> [{"id", "weight", "stat"}] for stats the trade site knows (and that can roll on the
    slot, when `possible` is given), scaled so the best is 100."""
    ids = trade.stat_ids()
    rows = []
    for w in weights:
        per = w["score"] / _amount(w["line"])
        if per <= 0:
            continue
        if possible is not None and trade._norm(w["line"]) not in possible:
            continue
        sid = ids.get(trade._norm(w["line"]))
        if not sid:
            continue
        rows.append({"id": sid.get("explicit") or next(iter(sid.values())), "per_point": per, "stat": w["stat"]})
    if not rows:
        return []
    top = max(r["per_point"] for r in rows)
    out = {}
    for r in rows:
        out[r["id"]] = {"id": r["id"], "weight": round(r["per_point"] / top * 100, 2), "stat": r["stat"]}
    return sorted(out.values(), key=lambda r: -r["weight"])


def _unique_name(cur: dict) -> str:
    """PoB's item name carries the base ("Headhunter, Heavy Belt"); the item text has them on lines of their own."""
    lines = cur["raw"].split("\n")
    return lines[1].strip() if len(lines) > 1 else cur["name"]


def search(session, slot: str, budget_divine: float | None = None, objective=None, keep: int = 3,
           limit: int = 10, league: str | None = None, same_unique: bool = False,
           min_rarity: float | None = None) -> dict:
    """same_unique: other copies of the equipped unique (better rolls). min_rarity: only items with at least this
    much "increased Rarity of Items found"."""
    from soe.advisor.session import diff
    from soe.optimize.objective import Objective
    from soe.optimize.stat_weights import stat_weights
    from soe.prices import default_prices

    session._need_build()
    obj = objective or Objective()
    pob, kb = session.pob, session.kb
    cur = session.item(slot)
    base = kb.base(cur["base"]) if cur else None
    cat = trade.CATEGORY.get(base["type"]) if base else None
    if not cat:
        raise trade.TradeError(t(f"No item in {slot}, or no trade category for it.",
                                 f"Brak itemu w {slot} albo brak dla niego kategorii na trade."))
    if same_unique and str(cur.get("rarity")).upper() != "UNIQUE":
        raise trade.TradeError(t(f"{slot} has no unique item.", f"W {slot} nie ma unikatu."))
    rarity = []
    if min_rarity:
        f = trade.stat_filter("10% increased Rarity of Items found")
        if not f:
            raise trade.TradeError(t("The trade site does not know the item rarity stat.",
                                     "Strona trade nie zna statu rzadkości itemów."))
        rarity = [{"id": f["id"], "value": {"min": float(min_rarity)}}]
    weights = [] if same_unique else stat_weights(pob, session.base, obj)["weights"]
    tw_all = [] if same_unique else trade_weights(weights, slot_lines(kb, base["name"]))
    if not tw_all and not same_unique:
        raise trade.TradeError(t("No stat the trade site knows adds score to this build.",
                                 "Żaden stat znany stronie trade nie podnosi wyniku tego buildu."))
    keys = [] if same_unique else trade.key_mods(session, slot, obj, keep=keep)
    must_all = [f for f in (trade.stat_filter(trade._relaxed(k["mod"])) for k in keys) if f]
    filters: dict = {"type_filters": {"filters": {"category": {"option": cat}, "rarity": {"option": "nonunique"}}}}
    if budget_divine:
        filters["trade_filters"] = {"filters": {"price": {"option": "divine", "max": budget_divine}}}
    prices = default_prices()
    league = league or prices.league
    # Weighted searches need a trade login (refused otherwise), so: "at least N of the stats this build values
    # most" (a count group) plus the current item's key mods, best-priced first under the budget; PoB then ranks.
    res, tw, must = None, [], []
    unique = {}
    if same_unique:
        filters.pop("type_filters")
        unique = {"name": _unique_name(cur), "type": cur["base"]}
    for n_w, n_m in ((0, 0),) if same_unique else ((6, 2), (6, 1), (5, 0), (4, 0)):
        tw, must = tw_all[:n_w], must_all[:n_m]
        need = 2 if len(tw) >= 4 else 1
        stats = [{"type": "and", "filters": must + rarity}] if must or rarity else []
        if tw:
            stats.append({"type": "count", "value": {"min": need}, "filters": [{"id": w["id"]} for w in tw]})
        body = {"query": {"status": {"option": "securable"}, **unique, "stats": stats, "filters": filters},
                "sort": {"price": "desc" if budget_divine else "asc"}}
        try:
            res = trade._req(f"{trade.API}/search/poe2/{urllib.parse.quote(league)}", body)
        except trade.TradeError as e:
            if "too complex" not in str(e):
                raise
            continue
        if res.get("result"):
            break  # nothing listed: try again keeping fewer of the current item's mods
    if res is None:
        raise trade.TradeError(t("The trade site refused even a small search.", "Strona trade odrzuciła nawet małe wyszukiwanie."))
    keys = keys[:len(must)]
    ids, qid = res.get("result", []), res.get("id")
    link = f"{trade.SITE}/{urllib.parse.quote(league)}/{qid}" if qid else None
    out = {"slot": pob.resolve_slot(slot), "league": league, "found": res.get("total", len(ids)), "link": link,
           "weights": tw, "kept": keys, "items": [], "budget_divine": budget_divine}
    if not ids:
        out["note"] = t("Nothing listed with these mods under the budget.", "Nic nie jest wystawione z tymi modami w budżecie.")
        return out
    fetched = trade._req(f"{trade.API}/fetch/{','.join(ids[:limit])}?query={qid}&realm=poe2")
    items = []
    for r in fetched.get("result", []):
        if not r:
            continue
        price = (r.get("listing") or {}).get("price") or {}
        amount, cur_name = price.get("amount"), price.get("currency")
        div = None
        if amount is not None and cur_name:
            p = 1.0 if cur_name == "divine" else (prices.price(trade.CURRENCY_NAME.get(cur_name, cur_name)) or {}).get("divine")
            div = amount * p if p is not None else None
        it = r["item"]
        try:
            w = pob.whatif(slot=slot, item_raw=trade._raw_from_listing(it))
        except Exception:
            continue
        w.pop("points", None)
        ex = obj.explain(w, session.base)
        items.append({"name": f"{it.get('name') or ''} {it.get('typeLine') or ''}".strip(), "ilvl": it.get("ilvl"),
                      "price": f"{amount:g} {cur_name}" if amount is not None else "?",
                      "price_divine": round(div, 3) if div is not None else None,
                      "gain_per_divine": round(ex["score"] / div, 2) if div and ex["score"] > 0 else None,
                      "mods": [trade._clean_markup(x) for x in (it.get("explicitMods") or [])],
                      "corrupted": bool(it.get("corrupted")), **ex, "changes": diff(session.base, w),
                      "seller_online": bool(((r.get("listing") or {}).get("account") or {}).get("online"))})
    items.sort(key=lambda x: x["score"], reverse=True)
    out["items"] = items
    out["upgrades"] = sum(1 for i in items if i["score"] > 1)
    out["note"] = t("Copies of your unique, each measured in PoB in your slot. Prices are what sellers ask.",
                    "Egzemplarze Twojego unikatu, każdy zmierzony w PoB w Twoim slocie. Ceny są wystawione przez "
                    "sprzedających.") if same_unique else t("Listings with at least 2 of the stats your build values most (and your item's key mods), each "
                    "measured in PoB in your slot. Prices are what sellers ask.",
                    "Oferty z co najmniej 2 statami, które Twój build ceni najbardziej (i kluczowymi modami Twojego "
                    "itemu), każda zmierzona w PoB w Twoim slocie. Ceny są wystawione przez sprzedających.")
    return out
