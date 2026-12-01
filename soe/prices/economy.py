"""Economy tables from GGG's currency exchange history and poe.ninja (the same cached files the price index uses).

- table(type): every item of a category with its price, 7-day change, the 7-day line and how much trades
- movers(): what rose or fell most in 7 days among items that really trade (volume / listings above a floor),
  the early-league "what is going up" view
- flips(): items whose price differs between the currencies they are paid for in (GGG's exchange history)
- daily snapshots of every price (data/prices/<league>/history.jsonl, one line a day) so the history grows beyond
  poe.ninja's 7 days while the app runs

Nothing here is advice to buy: a rise on low volume is noise, and poe.ninja shows asking prices for uniques.
"""
from __future__ import annotations

import json
import time

from soe.i18n import t
from soe.prices.ninja import EXCHANGE_TYPES, UNIQUE_TYPES, _norm

CDN = "https://web.poecdn.com"  # exchange images are paths on the game CDN
LABELS = {
    "Currency": ("Currency", "Waluta"), "Essences": ("Essences", "Esencje"), "Runes": ("Runes", "Runy"),
    "Fragments": ("Fragments", "Fragmenty"), "SoulCores": ("Soul Cores", "Soul Cores"),
    "UncutGems": ("Uncut gems", "Nieoszlifowane gemy"), "LineageSupportGems": ("Lineage supports", "Lineage supporty"),
    "Abyss": ("Abyss", "Abyss"), "Ritual": ("Ritual", "Ritual"), "Expedition": ("Expedition", "Expedition"),
    "Delirium": ("Delirium", "Delirium"), "Breach": ("Breach", "Breach"),
    "UniqueWeapons": ("Unique weapons", "Unikatowe bronie"), "UniqueArmours": ("Unique armour", "Unikatowe pancerze"),
    "UniqueAccessories": ("Unique jewellery", "Unikatowa biżuteria"), "UniqueFlasks": ("Unique flasks", "Unikatowe flaszki"),
    "UniqueCharms": ("Unique charms", "Unikatowe charmy"), "UniqueJewels": ("Unique jewels", "Unikatowe klejnoty"),
}
MIN_VOLUME = 20      # exchange: divine-value traded per day
MIN_LISTINGS = 10    # uniques: listings


GGG = "GGGExchange"  # GGG's own currency exchange history (official, public)
LABELS[GGG] = ("Currency exchange (GGG, real trades)", "Wymiana walut (GGG, prawdziwe transakcje)")


def categories() -> list[dict]:
    return [{"type": GGG, "label": t(*LABELS[GGG]), "kind": "ggg"}] + \
        [{"type": k, "label": t(*LABELS.get(k, (k, k))), "kind": "exchange" if k in EXCHANGE_TYPES else "stash"}
         for k in EXCHANGE_TYPES + UNIQUE_TYPES]


def _ggg_table(prices) -> list[dict]:
    from urllib.parse import quote

    from soe.prices.ggg_exchange import Exchange

    ex = Exchange(prices.cache_dir, offline=prices.offline)
    rows = []
    trends = ex.trends(prices.league)
    for name, rec in ex.prices(prices.league).items():
        tr = trends.get(name) or {}
        rows.append({"name": name, "type": GGG, "divine": rec["divine"], "volume": rec["volume"], "listings": None,
                     "change": tr.get("change"), "span": tr.get("span"), "spark": tr.get("spark") or [], "image": "/api/icon?name=" + quote(name), "unit": "traded"})
    return rows


def _spark(s: dict | None) -> tuple[float | None, list]:
    if not s:
        return None, []
    return s.get("totalChange"), [x for x in (s.get("data") or [])]


def table(prices, typ: str) -> list[dict]:
    kind = "exchange" if typ in EXCHANGE_TYPES else "stash" if typ in UNIQUE_TYPES else "ggg" if typ == GGG else None
    if not kind:
        raise ValueError(f"unknown category {typ}")
    rows = []
    if kind == "ggg":
        rows = _ggg_table(prices)
        data = {}
    else:
        data = prices._load(kind, typ) or {}
    if kind == "exchange":
        items = {i["id"]: i for i in data.get("items", [])}
        for ln in data.get("lines", []):
            it = items.get(ln["id"])
            if not it or ln.get("primaryValue") is None:
                continue
            ch, sp = _spark(ln.get("sparkline"))
            rows.append({"name": it["name"], "type": typ, "divine": ln["primaryValue"],
                         "volume": ln.get("volumePrimaryValue"), "listings": None, "change": ch, "spark": sp,
                         "image": CDN + it["image"] if it.get("image", "").startswith("/") else it.get("image")})
    else:
        for ln in data.get("lines", []):
            if ln.get("primaryValue") is None:
                continue
            ch, sp = _spark(ln.get("sparkLine") or ln.get("sparkline"))
            rows.append({"name": ln["name"], "base": ln.get("baseType"), "type": typ, "divine": ln["primaryValue"],
                         "volume": None, "listings": ln.get("listingCount"), "change": ch, "spark": sp,
                         "corrupted": bool(ln.get("corrupted")), "image": ln.get("icon")})
    for r in rows:
        r["text"] = _fmt(prices, r["divine"])
        # poe.ninja's volume is already in divine; GGG's is in items
        traded = (r["volume"] or 0) * (r["divine"] if r.get("unit") == "traded" else 1)
        r["liquid"] = traded >= MIN_VOLUME or (r["listings"] or 0) >= MIN_LISTINGS
    rows.sort(key=lambda r: r["divine"], reverse=True)
    return rows



_trends: dict = {"key": None, "rows": {}}


def _ggg_trends(prices) -> dict:
    """GGG's trends take over a second to work out, and change once an hour."""
    from soe.prices.ggg_exchange import Exchange

    key = (str(prices.cache_dir), prices.league, int(time.time()) // 900)
    if _trends["key"] != key:
        rows = Exchange(prices.cache_dir, offline=prices.offline).trends(prices.league)
        _trends.update(key=key, rows=rows)
    return _trends["rows"]


def trend(prices, name: str) -> dict | None:
    """How the price of one item moved: {"points" (None = too few trades), "unit": "divine" or "percent" (against
    the first day), "change" in %, "span" in hours, "source"}. From the same source as its price where it can be."""
    rec = prices.index.get(_norm(name))
    if not rec or _norm(name) == "divine orb":  # prices are in divine: its own change says nothing here
        return None
    if rec.get("source") == "GGG exchange":
        tr = _ggg_trends(prices).get(rec["name"])
        if tr:
            return {"points": tr["spark"], "unit": "divine", "change": tr["change"], "span": tr["span"],
                    "source": "GGG exchange"}
    if rec.get("type") not in EXCHANGE_TYPES + UNIQUE_TYPES:
        return None
    rows = [r for r in table(prices, rec["type"]) if _norm(r["name"]) == _norm(name) and r["spark"]]
    if not rows:
        return None
    r = min(rows, key=lambda x: abs(x["divine"] - rec["divine"]))  # a unique's variants: the one the price is from
    if sum(v is not None for v in r["spark"]) < 2 or r["change"] is None:
        return None
    return {"points": r["spark"], "unit": "percent", "change": r["change"], "span": 168, "source": "poe.ninja"}


def _fmt(prices, div: float | None) -> str:
    ex, ch = prices.rates.get("exalted"), prices.rates.get("chaos")
    if div is not None and ex and div * ex < 0.95:
        return f"{div * ch:.1f} chaos" if ch else "< 1 ex"
    return prices.fmt(div)


def movers(prices, limit: int = 25, min_divine: float = 0.05) -> dict:
    """Biggest risers and fallers among items that trade: GGG's real trades where they exist (over the saved
    hours, up to 7 days, see "span"), poe.ninja's 7-day change for the rest."""
    rows, known = [], set()
    for c in categories():  # GGG's table comes first
        try:
            tab = table(prices, c["type"])
        except Exception:
            continue
        rows += [r for r in tab if r["liquid"] and r["change"] is not None and _norm(r["name"]) not in known
                 and r["divine"] >= min_divine and not r.get("corrupted")]
        if c["type"] == GGG:
            known = {_norm(r["name"]) for r in tab}
    up = sorted((r for r in rows if r["change"] > 0), key=lambda r: r["change"], reverse=True)[:limit]
    down = sorted((r for r in rows if r["change"] < 0), key=lambda r: r["change"])[:limit]
    return {"league": prices.league, "rising": up, "falling": down,
            "note": t("Exchange items: GGG's real trades over the time shown next to the change (it grows to 7 days "
                      "while the app collects hours). Uniques: the 7-day change on poe.ninja. Only items that trade. "
                      "A rise is not a promise; check the volume before buying in.",
                      "Przedmioty z giełdy: prawdziwe transakcje GGG z okresu podanego przy zmianie (rośnie do 7 dni, "
                      "gdy aplikacja zbiera kolejne godziny). Unikaty: zmiana z 7 dni na poe.ninja. Tylko to, czym "
                      "się handluje. Wzrost to nie obietnica; sprawdź obrót, zanim kupisz.")}


def flips(prices, limit: int = 40, min_turnover: float = 5, min_gap: float = 3) -> dict:
    """Items that cost less in one currency than in another, the most traded first."""
    from urllib.parse import quote

    from soe.prices.ggg_exchange import Exchange

    ex = Exchange(prices.cache_dir, offline=prices.offline)
    rows = [r for r in ex.gaps(prices.league) if r["turnover"] >= min_turnover and r["gap"] >= min_gap]
    rows.sort(key=lambda r: r["turnover"], reverse=True)
    for r in rows:
        r["image"] = "/api/icon?name=" + quote(r["name"])
        r["text"] = _fmt(prices, r["divine"])
    return {"league": prices.league, "rows": rows[:limit],
            "note": t("The same item paid for in two currencies over the last 6 hours (GGG's exchange history): cheaper "
                      "in one, dearer in the other. These are typical past prices, not offers you can take now, and "
                      "the gold fee and the swap back between currencies are not counted, so the real margin is "
                      "smaller. A huge gap with few items means a handful of mispriced offers, not a market you can "
                      "repeat. Check both markets in game first.",
                      "Ten sam item płacony w dwóch walutach w ostatnich 6 godzinach (historia giełdy GGG): w jednej "
                      "taniej, w drugiej drożej. To typowe ceny z przeszłości, a nie oferty na teraz, i nie ma w nich "
                      "opłaty w złocie ani wymiany waluty z powrotem, więc prawdziwy zarobek jest mniejszy. Ogromna "
                      "różnica przy kilku sztukach to pojedyncze źle wycenione oferty, a nie rynek, który da się "
                      "powtarzać. Najpierw sprawdź oba rynki w grze.")}


# ---- daily history ----------------------------------------------------------------------------------------
def _history_file(prices):
    return prices._file("history", "x").with_name("history.jsonl")


def snapshot(prices, force: bool = False) -> bool:
    """Write today's prices once a day (name -> divine). Returns True when a line was written."""
    f = _history_file(prices)
    day = time.strftime("%Y-%m-%d")
    if f.exists() and not force:
        try:
            with open(f, "rb") as fh:
                fh.seek(max(0, f.stat().st_size - 300_000))
                last = fh.read().decode("utf-8", "replace").strip().splitlines()[-1]
            if json.loads(last).get("day") == day:
                return False
        except (OSError, ValueError, IndexError):
            pass
    idx = prices.index
    line = {"day": day, "p": {k: round(v["divine"], 5) for k, v in idx.items() if v.get("divine") is not None}}
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, separators=(",", ":")) + "\n")
    return True


def history(prices, name: str) -> dict:
    """Daily prices of one item from our snapshots, plus poe.ninja's 7-day line."""
    key = _norm(name)
    days = []
    f = _history_file(prices)
    if f.exists():
        for ln in f.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if key in d["p"]:
                days.append({"day": d["day"], "divine": d["p"][key]})
    cur = prices.price(name)
    return {"name": name, "league": prices.league, "days": days, "current": cur,
            "note": t("One point a day while the app runs; poe.ninja's 7-day line is in the table.",
                      "Jeden punkt dziennie, gdy aplikacja działa; 7 dni z poe.ninja jest w tabeli.")}
