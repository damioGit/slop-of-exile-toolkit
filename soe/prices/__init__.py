"""Market prices (poe.ninja)."""
from soe.prices.ninja import Prices, default_prices


def safe_price(name: str | None) -> dict | None:
    """Compact price for display ({'divine', 'text'}), or None if unknown or poe.ninja is unreachable."""
    if not name:
        return None
    try:
        p = default_prices().price(name)
    except Exception:
        return None
    if not p:
        return None
    return {"divine": p["divine"], "text": p["text"], "source": p.get("source"), "volume": p.get("volume"),
            "league": p.get("league"), **({"market_divine": p["market_divine"]} if p.get("market_divine") is not None else {})}


def price_sheet(names) -> dict:
    """The price of every item a result used, with where it comes from, for the "prices used" table:
    {"league", "missing": [...], "rows": [{"name", "divine", "text", "source", "volume", "market_divine"}], "ages"}."""
    rows, missing = [], []
    for n in dict.fromkeys(x for x in names if x):
        p = safe_price(n)
        if n == "Divine Orb" and p and p.get("source") != "player":
            rows.append({"name": n, "divine": 1.0, "text": "1 div", "source": "unit"})  # what everything is counted in
            continue
        if p is None:
            missing.append(n)
            rows.append({"name": n, "divine": None, "text": "?", "source": None})
        else:
            rows.append({"name": n, **p})
    try:
        from soe.pipeline.autoupdate import price_ages
        ages = price_ages()
    except Exception:
        ages = {}
    for r in rows:  # how old each source is (see soe.pipeline.autoupdate.price_ages)
        r["stale"] = bool(ages.get("ggg_old")) if r.get("source") == "GGG exchange" else \
            bool(ages.get("ninja_old")) if r.get("source") == "poe.ninja" else False
    return {"league": ages.get("league"), "missing": missing, "rows": rows, "ages": ages,
            "stale": any(r["stale"] for r in rows)}


__all__ = ["Prices", "default_prices", "price_sheet", "safe_price"]
