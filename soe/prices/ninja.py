"""Item prices from poe.ninja (Path of Exile 2), with a disk cache.

Two poe.ninja endpoints:
  /poe2/api/economy/exchange/current/overview?league=..&type=Currency|Essences|LineageSupportGems|...
  /poe2/api/economy/stash/current/item/overview?league=..&type=UniqueArmours|...
Both quote `primaryValue` in Divine Orbs; `core.rates` gives exalted/chaos per divine.

League: SOE_LEAGUE env var, else the first entry of /poe2/api/economy/leagues (the current challenge league).
Cache: data/prices/<league>/<type>.json, refreshed after `ttl` seconds; when poe.ninja cannot be
reached, the last cached copy is used and marked stale. Prices are never invented: unknown = None.

poe.ninja's rules (poe.ninja/docs/api, read 2026-11-29): only the economy endpoints are for third parties; send a
User-Agent that names the app; respect the HTTP cache (ETag); PoE 2 data refreshes about hourly, so do not poll
faster; keep concurrency and volume low. This module: one request at a time, conditional requests with the saved
ETag, at most once an hour per category, and after a refusal (403/429) no request at all for a few hours.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "prices"
API = "https://poe.ninja/poe2/api"
UA = os.environ.get("SOE_NINJA_UA") or "slop-of-exile-toolkit/0.3 (local Path of Exile 2 toolkit, economy endpoints only)"
BLOCK_BACKOFF = 6 * 3600  # after poe.ninja refuses us, wait this long before asking again

# accepted type values from poe.ninja/docs/api (PoE 2)
EXCHANGE_TYPES = ["Currency", "Fragments", "Abyss", "UncutGems", "LineageSupportGems", "Essences", "SoulCores",
                  "Idols", "Runes", "Ritual", "Expedition", "Delirium", "Breach", "Verisium"]
UNIQUE_TYPES = ["UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueCharms", "UniqueJewels",
                "UniqueSanctumRelics", "UniqueTablets", "PrecursorTablets"]


class NotModified(Exception):
    pass


def _get(url: str, timeout: int = 20, etag: str | None = None):
    """GET JSON -> (data, etag). With an ETag, an unchanged answer (304) raises NotModified."""
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if etag:
        headers["If-None-Match"] = etag
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read()), r.headers.get("ETag")
    except urllib.error.HTTPError as e:
        if e.code == 304:
            raise NotModified() from e
        raise


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


class Prices:
    def __init__(self, league: str | None = None, ttl: int = 3600, offline: bool = False, cache_dir: Path = CACHE):
        self.ttl, self.offline, self.cache_dir = ttl, offline, cache_dir
        self._league = league or os.environ.get("SOE_LEAGUE")
        self._league_pinned = bool(self._league)
        self._league_at = 0.0
        self._index: dict[str, dict] | None = None
        self._built_at = 0.0
        self.rates = {"exalted": None, "chaos": None}
        self.stale: list[str] = []
        self.errors: list[str] = []

    # ---- league -----------------------------------------------------------------
    @property
    def league(self) -> str:
        # a new league (e.g. a launch) shows up within a day without restarting the app
        if self._league and (self._league_pinned or self.offline or time.time() - self._league_at < 86400):
            return self._league
        self._league_at = time.time()
        cached = self.cache_dir / "_league.json"
        try:
            if self.offline or self.blocked():
                raise OSError("offline")
            leagues, _ = _get(f"{API}/economy/leagues")  # first entry = the current challenge league
            first = leagues[0] if leagues else {}
            ids = {x["name"]: x["id"] for x in leagues if x.get("name") and x.get("id")}
            self._league = first.get("name") or "Standard"
            self._league_id = first.get("id") or self._league
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps({"league": self._league, "id": self._league_id, "at": time.time(), "ids": ids}),
                              encoding="utf-8")
        except Exception as e:
            self._note_refusal(e)
            d = json.loads(cached.read_text(encoding="utf-8")) if cached.exists() else {}
            self._league = d.get("league") or "Standard"
            self._league_id = d.get("id") or self._league
        return self._league

    @property
    def league_id(self) -> str:
        """The league as poe.ninja's economy endpoints want it (the id from /economy/leagues)."""
        name = self.league
        if self._league_pinned:  # picked by the player: its id from the last list poe.ninja gave us
            return (self._league_file().get("ids") or {}).get(name) or name
        return getattr(self, "_league_id", None) or name

    def _league_file(self) -> dict:
        try:
            return json.loads((self.cache_dir / "_league.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def league_info(self) -> dict:
        """The league in use, the ones that trade now (GGG's exchange data) and a warning when the automatic choice
        is old and another public league trades more."""
        from soe.prices.ggg_exchange import Exchange

        rows = Exchange(self.cache_dir, offline=True).leagues()
        name, at = self.league, self._league_file().get("at") or 0
        main = next((r for r in rows if not re.search(r"\(PL\d+\)|^(HC|SSF|Standard|Hardcore)\b", r["name"])), None)
        now = next((r["markets"] for r in rows if r["name"] == name), 0)
        old = not self._league_pinned and time.time() - at > 2 * 86400
        return {"league": name, "chosen": self._league_pinned, "leagues": rows,
                "checked": time.strftime("%Y-%m-%d", time.localtime(at)) if at and not self._league_pinned else None,
                "busier": main["name"] if old and main and main["name"] != name and main["markets"] > now else None}

    # ---- being a good client ----------------------------------------------------------
    def _block_file(self) -> Path:
        return self.cache_dir / "_blocked.json"

    def blocked(self) -> bool:
        try:
            until = json.loads(self._block_file().read_text(encoding="utf-8")).get("until", 0)
        except (OSError, ValueError):
            return False
        return time.time() < until

    def _note_refusal(self, e: Exception) -> None:
        code = getattr(e, "code", None)
        if code in (403, 429):
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._block_file().write_text(json.dumps({"until": time.time() + BLOCK_BACKOFF, "code": code,
                                                      "at": time.time()}), encoding="utf-8")

    # ---- fetching ------------------------------------------------------------------
    def _file(self, kind: str, typ: str) -> Path:
        return self.cache_dir / re.sub(r"\W+", "_", self.league) / f"{kind}-{typ}.json"

    def _load(self, kind: str, typ: str) -> dict | None:
        f = self._file(kind, typ)
        fresh = f.exists() and time.time() - f.stat().st_mtime < self.ttl
        if fresh or self.offline:
            return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        if self.blocked():
            self.errors.append(f"{typ}: waiting (poe.ninja refused earlier)")
            if f.exists():
                self.stale.append(typ)
                return json.loads(f.read_text(encoding="utf-8"))
            return None
        url = f"{API}/economy/{kind}/current/{'overview' if kind == 'exchange' else 'item/overview'}?" + \
              urllib.parse.urlencode({"league": self.league_id, "type": typ})
        etag_file = f.with_suffix(".etag")
        etag = etag_file.read_text(encoding="utf-8").strip() if (f.exists() and etag_file.exists()) else None
        try:
            data, new_etag = _get(url, etag=etag)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(data), encoding="utf-8")
            if new_etag:
                etag_file.write_text(new_etag, encoding="utf-8")
            return data
        except NotModified:
            os.utime(f)  # unchanged: the saved copy counts as fresh again
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:
            self._note_refusal(e)
            self.errors.append(f"{typ}: {type(e).__name__}" + (f" {e.code}" if hasattr(e, "code") else ""))
            if f.exists():
                self.stale.append(typ)
                return json.loads(f.read_text(encoding="utf-8"))
            return None

    def _build_index(self):
        jobs = [("exchange", t) for t in EXCHANGE_TYPES] + [("stash", t) for t in UNIQUE_TYPES]
        results = [(kt, self._load(*kt)) for kt in jobs]  # one request at a time (poe.ninja asks for low concurrency)
        idx: dict[str, dict] = {}
        for (kind, typ), data in results:
            if not data:
                continue
            rates = data.get("core", {}).get("rates", {})
            if rates.get("exalted") and not self.rates["exalted"]:
                self.rates = {"exalted": rates.get("exalted"), "chaos": rates.get("chaos")}
            if kind == "exchange":
                names = {i["id"]: i["name"] for i in data.get("items", [])}
                for ln in data.get("lines", []):
                    name = names.get(ln["id"])
                    if name and ln.get("primaryValue") is not None:
                        idx.setdefault(_norm(name), {"name": name, "divine": ln["primaryValue"], "type": typ,
                                                     "volume": ln.get("volumePrimaryValue")})
            else:
                for ln in data.get("lines", []):
                    if ln.get("primaryValue") is None:
                        continue
                    rec = {"name": ln["name"], "base": ln.get("baseType"), "divine": ln["primaryValue"], "type": typ,
                           "listings": ln.get("listingCount"), "corrupted": ln.get("corrupted")}
                    key = _norm(ln["name"])
                    # several variants: keep the cheapest uncorrupted listing as "the price"
                    old = idx.get(key)
                    if old is None or (rec["divine"] < old["divine"] and not rec["corrupted"]):
                        idx[key] = rec
        # GGG's own Currency Exchange history (official, public): real trades, preferred for what it covers
        self.exchange_items = 0
        if os.environ.get("SOE_GGG_EXCHANGE") != "0":
            try:
                from soe.prices.ggg_exchange import Exchange

                ex = Exchange(self.cache_dir, offline=self.offline)
                ex.refresh()
                for name, rec in ex.prices(self.league).items():
                    old = idx.get(_norm(name)) or {}
                    idx[_norm(name)] = {**old, "name": name, "divine": rec["divine"], "volume": rec["volume"],
                                        "low": rec.get("low"), "high": rec.get("high"),
                                        "type": old.get("type") or "Exchange", "source": "GGG exchange"}
                    self.exchange_items += 1
                self.errors += [f"GGG exchange {e}" for e in ex.errors]
                ex_rate = idx.get("exalted orb", {}).get("divine")
                ch_rate = idx.get("chaos orb", {}).get("divine")
                if ex_rate and idx["exalted orb"].get("source") == "GGG exchange":
                    self.rates["exalted"] = round(1 / ex_rate, 1)
                if ch_rate and idx["chaos orb"].get("source") == "GGG exchange":
                    self.rates["chaos"] = round(1 / ch_rate, 2)
            except Exception as e:  # the official source must never break prices from the cache
                self.errors.append(f"GGG exchange: {type(e).__name__}")
        # Divine Orb itself is the unit
        idx.setdefault("divine orb", {"name": "Divine Orb", "divine": 1.0, "type": "Currency"})
        self._index = idx

    @property
    def index(self) -> dict[str, dict]:
        # rebuilt after the cache TTL, so an app that runs for days still shows today's prices
        if self._index is None or (not self.offline and time.time() - self._built_at > self.ttl):
            self.stale, self.errors = [], []
            self._build_index()
            self._built_at = time.time()
        return self._index

    # ---- lookups -------------------------------------------------------------------
    def price(self, name: str) -> dict | None:
        """{'name', 'divine', 'exalted', 'chaos', 'text', 'type', 'source'} or None when no source has a price. The
        player's own price of an item (set in the Forge) wins everywhere, with the market's beside it."""
        rec = self.index.get(_norm(name))
        own = self.overrides().get(_norm(name))
        if own:
            market = {"market_divine": rec["divine"], "market_source": rec.get("source") or "poe.ninja"} if rec else {}
            rec = {**(rec or {"name": own["name"], "type": None}), "divine": own["divine"], "source": "player",
                   "volume": None, **market}
        if not rec:
            return None
        return {"source": "poe.ninja", **rec, "league": self.league, **self.convert(rec["divine"])}

    # ---- the player's own prices: {league: {name: {"divine", "at"}}} -------------------------------------------
    def _overrides_file(self) -> Path:
        return Path(os.environ.get("SOE_PRICE_OVERRIDES") or CACHE.parent / "user" / "price_overrides.json")

    def _all_overrides(self) -> dict:
        try:
            d = json.loads(self._overrides_file().read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def overrides(self) -> dict[str, dict]:
        """This league's own prices: norm name -> {"name", "divine", "at"}."""
        mine = self._all_overrides().get(self.league)
        return {_norm(n): {"name": n, **v} for n, v in mine.items()
                if isinstance(v, dict) and isinstance(v.get("divine"), (int, float))} if isinstance(mine, dict) else {}

    def set_override(self, name: str, divine: float | None) -> dict | None:
        """Set the player's price of an item in this league, or (None / 0) go back to the market's."""
        if divine is not None and (divine < 0 or divine != divine or divine > 1e7):
            raise ValueError("a price cannot be negative")
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise ValueError("no such item")
        allp = self._all_overrides()
        mine = allp.setdefault(self.league, {})
        for k in [k for k in mine if _norm(k) == _norm(name)]:
            del mine[k]
        if divine:
            rec = self.index.get(_norm(name))
            mine[rec["name"] if rec else name.strip()] = {"divine": float(divine), "at": time.time()}
        f = self._overrides_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(allp, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, f)
        return self.price(name)

    def convert(self, divine: float | None) -> dict:
        if divine is None:
            return {"text": "?"}
        ex, ch = self.rates.get("exalted"), self.rates.get("chaos")
        res = {"exalted": round(divine * ex, 1) if ex else None, "chaos": round(divine * ch, 1) if ch else None}
        res["text"] = self.fmt(divine)
        return res

    def fmt(self, divine: float | None) -> str:
        if divine is None:
            return "?"
        if divine >= 1:
            return f"{divine:,.1f} div".replace(",", " ")
        ex = self.rates.get("exalted")
        return f"{divine * ex:,.0f} ex".replace(",", " ") if ex else f"{divine:.3f} div"

    def status(self) -> dict:
        idx = self.index
        return {"league": self.league, "items": len(idx), "divine_in_exalted": self.rates.get("exalted"),
                "divine_in_chaos": self.rates.get("chaos"), "stale_types": self.stale, "errors": self.errors,
                "source": "GGG currency exchange + poe.ninja" if getattr(self, "exchange_items", 0) else "poe.ninja",
                "exchange_items": getattr(self, "exchange_items", 0), "ninja_blocked": self.blocked(),
                # the in-game offers for a divine, in exalted (the game shows the best one, near the low end)
                "divine_offers_exalted": self._offer_range()}

    def _offer_range(self):
        ex = (self._index or {}).get("exalted orb") or {}
        if ex.get("low") and ex.get("high"):
            return [round(1 / ex["high"]), round(1 / ex["low"])]
        return None


_default: Prices | None = None


def _settings_file() -> Path:
    return Path(os.environ.get("SOE_PRICE_SETTINGS") or CACHE.parent / "user" / "prices.json")


def chosen_league() -> str | None:
    """The league the player picked (None = the one poe.ninja lists first)."""
    try:
        name = json.loads(_settings_file().read_text(encoding="utf-8")).get("league")
        return name if isinstance(name, str) and name else None
    except (OSError, ValueError, AttributeError):
        return None


def choose_league(name: str | None) -> dict:
    global _default
    if os.environ.get("SOE_LEAGUE"):
        raise ValueError("the league is set by SOE_LEAGUE")
    p = default_prices()
    if name and name not in [r["name"] for r in p.league_info()["leagues"]]:
        raise ValueError(f"no trades in the league {name!r}")
    f = _settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"league": name or None}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)
    _default = None  # a new object: a price index still being built for the old league cannot end up in this one
    return default_prices().league_info()


def default_prices() -> Prices:
    global _default
    if _default is None:
        _default = Prices(league=os.environ.get("SOE_LEAGUE") or chosen_league(), offline=os.environ.get("SOE_PRICES_OFFLINE") == "1",
                          cache_dir=Path(os.environ["SOE_PRICES_DIR"]) if os.environ.get("SOE_PRICES_DIR") else CACHE)
    return _default
