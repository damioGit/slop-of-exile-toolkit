"""Currency prices from GGG's own Currency Exchange history (the official, public API).

GET https://web.poecdn.com/api/currency-exchange/poe2/<hour> returns, for one hour, every market (a pair of items)
that traded in every league: volume and the lowest/highest exchange ratio. It is "purely historical", one digest per
hour, and an hour never changes once written, so each hour is downloaded once and kept (gzipped) in data/prices/cx/
for a week. The last day comes first; older hours are filled in a few at a time, so the first start stays gentle.

Prices in divine: an item trades against divine, exalted and chaos; the market that traded in the most hours counts
(one mistaken trade for a divine must not price an item that sells for exalted all day). The price is the median of
the hours' averages (one side's volume over the other's): what was really paid, without the odd trades that the
lowest and highest ratio of an hour are full of. An hour weighs sqrt(items * paid): by items alone, a few stacks dumped
for nothing would set the price; by what was paid alone, a few overpaid ones would. It covers the last 6 hours, or
the last day when the item did not trade in that time.

Items are game metadata paths (Metadata/Items/Currency/CurrencyModValues = Divine Orb); their names come from
RePoE's base_items.json (generated from the game files), cached for a week.

This covers what the in-game exchange trades (currency, omens, runes, soul cores, essences, emotions, catalysts...),
not uniques or rares. GGG's rules apply: an identifying User-Agent, each hour asked for once, stop at the end of the
stream (and wait for the next hour), back off on 429.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "prices"
API = "https://web.poecdn.com/api/currency-exchange/poe2"
NAMES_URL = "https://repoe-fork.github.io/poe2/base_items.json"
UA = "slop-of-exile-toolkit/0.3 (local Path of Exile 2 toolkit; currency exchange history, hourly)"
DIVINE = "Metadata/Items/Currency/CurrencyModValues"
EXALTED = "Metadata/Items/Currency/CurrencyAddModToRare"
CHAOS = "Metadata/Items/Currency/CurrencyRerollRare"
QUOTES = (DIVINE, EXALTED, CHAOS)
HOURS = 24
RECENT = 6
KEEP = 7 * 24   # hours kept
MAX_STEPS = 30  # newest hours fetched in one refresh at most (catching up after the app was off)
BACKFILL = 12   # older hours fetched in one refresh at most
BUCKET = 6      # hours per point of the trend line
MIN_ITEMS = 10  # items traded (per point of a trend, per side of a gap): below it one odd trade sets the price
_refresh_lock = threading.Lock()


def _get(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _read(path: Path) -> dict:
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


@lru_cache(maxsize=2 * KEEP)
def _rows(path: str, league: str) -> tuple:
    """One hour's markets of a league: (a, b, volume a, volume b, price of a in b at the lowest and highest ratio).
    Cached, because an hour never changes."""
    out = []
    for m in _read(Path(path)).get("markets", []):
        if m.get("league") != league or len(m.get("market_pair", [])) != 2:
            continue
        a, b = m["market_pair"]
        lo, hi, vol = m.get("lowest_ratio", {}), m.get("highest_ratio", {}), m.get("volume_traded", {})
        try:
            # a ratio {a: x, b: y}: x of a trade for y of b, so one a is worth y/x of b
            r1, r2 = lo[b] / lo[a], hi[b] / hi[a]
        except (KeyError, ZeroDivisionError, TypeError):
            continue
        if r1 > 0 and r2 > 0:
            out.append((a, b, vol.get(a) or 0, vol.get(b) or 0, r1, r2))
    return tuple(out)


def _median(pairs: list[tuple[float, float]]) -> float:
    """Weighted median of (value, weight)."""
    pairs = sorted(pairs)
    half, run = sum(w for _, w in pairs) / 2, 0.0
    for v, w in pairs:
        run += w
        if run >= half:
            return v
    return pairs[-1][0]


class Exchange:
    def __init__(self, cache_dir: Path = CACHE, offline: bool = False):
        self.dir = Path(cache_dir) / "cx"
        self.offline = offline
        self.errors: list[str] = []
        self._names: dict[str, str] | None = None

    # ---- names --------------------------------------------------------------------------------------------
    def names(self) -> dict[str, str]:
        if self._names is not None:
            return self._names
        f = self.dir / "_names.json"
        if (not f.exists() or time.time() - f.stat().st_mtime > 7 * 86400) and not self.offline:
            try:
                data = _get(NAMES_URL, timeout=60)
                names = {k: v["name"] for k, v in data.items() if isinstance(v, dict) and v.get("name")}
                self.dir.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(names, ensure_ascii=False), encoding="utf-8")
            except (urllib.error.URLError, OSError, ValueError) as e:
                self.errors.append(f"names: {type(e).__name__}")
        self._names = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        return self._names

    # ---- hours --------------------------------------------------------------------------------------------
    def _files(self) -> dict[int, Path]:
        """hour -> its file (.json.gz; plain .json from older versions)."""
        out: dict[int, Path] = {}
        if self.dir.exists():
            for p in sorted(self.dir.glob("[0-9]*.json*")):
                if p.name.endswith((".json", ".json.gz")):
                    out[int(p.name.split(".")[0])] = p
        return out

    def leagues(self) -> list[dict]:
        """[{"name", "markets"}] with trades in the newest saved hour, busiest first (official data, no request)."""
        files = self._files()
        if not files:
            return []
        n: dict[str, int] = defaultdict(int)
        try:
            for m in _read(files[max(files)]).get("markets", []):
                if m.get("league"):
                    n[m["league"]] += 1
        except (OSError, ValueError, EOFError):
            return []
        return [{"name": k, "markets": v} for k, v in sorted(n.items(), key=lambda kv: -kv[1])]

    def _save(self, ts: int, d: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f"{ts}.tmp"
        tmp.write_bytes(gzip.compress(json.dumps(d, separators=(",", ":")).encode("utf-8"), 6))
        os.replace(tmp, self.dir / f"{ts}.json.gz")

    def _tidy(self, oldest: int) -> None:
        """Drop hours past a week; gzip the plain files of older versions (about 1.7 MB each), except those saved
        before GGG had finished the hour: they are dropped and fetched again."""
        for ts, p in self._files().items():
            if ts < oldest:
                p.unlink(missing_ok=True)
            elif p.suffix == ".json":
                try:
                    d = _read(p)
                except (OSError, ValueError):
                    d = {"next": 0}
                if d.get("next", ts + 1) > ts:
                    self._save(ts, d)
                p.unlink(missing_ok=True)

    def refresh(self) -> int:
        """Download missing hours (each hour once): the last day first, then a few older ones. Returns how many
        were fetched."""
        if self.offline or not _refresh_lock.acquire(blocking=False):
            return 0
        try:
            return self._refresh()
        finally:
            _refresh_lock.release()

    def _refresh(self) -> int:
        now = int(time.time()) // 3600 * 3600
        oldest = now - KEEP * 3600
        self._tidy(oldest)
        have = self._files()
        start = now - HOURS * 3600
        fetched = 0
        for ts in [x for x in range(start, now, 3600) if x not in have][:MAX_STEPS]:
            d = self._fetch(ts)
            if d is None:
                return fetched  # a refusal or no network: try again next time
            nxt = int(d.get("next_change_id") or 0)
            if nxt <= ts:
                return fetched  # the end of the stream: this hour is not finished, so it is not saved
            self._save(ts, {"ts": ts, "next": nxt, "markets": d.get("markets", [])})
            fetched += 1
        for ts in [x for x in range(start - 3600, oldest - 1, -3600) if x not in have][:BACKFILL]:
            d = self._fetch(ts, gone_ok=True)
            if d is None:
                break
            self._save(ts, {"ts": ts, "next": ts + 3600, "markets": d.get("markets", [])})
            fetched += 1
        return fetched

    def _fetch(self, ts: int, gone_ok: bool = False) -> dict | None:
        try:
            return _get(f"{API}/{ts}")
        except urllib.error.HTTPError as e:
            if e.code == 404 and gone_ok:
                return {"markets": []}  # GGG may remove old hours: remember that, so it is not asked for again
            self.errors.append(f"hour {ts}: {e.code}")
        except (urllib.error.URLError, OSError, ValueError) as e:
            self.errors.append(f"hour {ts}: {type(e).__name__}")
        return None

    def _window(self, league: str, hours: int, end: int | None = None):
        """The rows of each saved hour among the `hours` hours before `end` (default: now)."""
        end = int(time.time()) // 3600 * 3600 if end is None else end
        for ts, p in sorted(self._files().items()):
            if end - hours * 3600 <= ts < end:
                try:
                    yield _rows(str(p), league)
                except (OSError, ValueError, EOFError):
                    continue  # a damaged file

    # ---- prices -------------------------------------------------------------------------------------------
    def _markets(self, league: str, hours: int, end: int | None = None) -> dict[tuple, dict]:
        """(item, currency) -> {"price" in that currency, "volume" in items, "paid" in the currency, "hours" it
        traded, "low", "high"} over the window."""
        acc: dict[tuple, dict] = defaultdict(lambda: {"avg": [], "volume": 0, "paid": 0, "ratios": []})
        for rows in self._window(league, hours, end):
            for a, b, va, vb, r1, r2 in rows:
                for item, quote, vi, vq, x, y in ((a, b, va, vb, r1, r2), (b, a, vb, va, 1 / r1, 1 / r2)):
                    if quote not in QUOTES:
                        continue
                    c = acc[(item, quote)]
                    c["avg"].append((vq / vi if vi and vq else (x + y) / 2, math.sqrt((vi or 1) * (vq or 1))))
                    c["volume"] += vi
                    c["paid"] += vq
                    c["ratios"] += (x, y)
        return {k: {"price": _median(c["avg"]), "volume": c["volume"], "paid": c["paid"], "hours": len(c["avg"]),
                    "low": min(c["ratios"]), "high": max(c["ratios"])} for k, c in acc.items()}

    @staticmethod
    def _worth(mk: dict) -> dict[str, float]:
        """The currencies prices are quoted in, in divine."""
        return {DIVINE: 1.0, **{q: mk[(q, DIVINE)]["price"] for q in (EXALTED, CHAOS) if (q, DIVINE) in mk}}

    def rates(self, league: str, hours: int = HOURS, end: int | None = None) -> dict[str, dict]:
        """metadata -> {"divine", "volume", "low", "high", "hours", "quote" (the market used)} for the league over the `hours` hours before
        `end`. low/high are the range of the hours' ratios, odd trades included."""
        mk = self._markets(league, hours, end)
        worth = self._worth(mk)
        out: dict[str, dict] = {DIVINE: {"divine": 1.0, "volume": None, "low": None, "high": None, "hours": hours,
                                          "quote": DIVINE}}
        best: dict[str, tuple] = {}
        for (item, quote), m in mk.items():
            # the currencies themselves are always priced in divine, so every other price builds on one rate
            if item == DIVINE or quote not in worth or (item in worth and quote != DIVINE):
                continue
            rank = (m["hours"], m["paid"] * worth[quote])
            if item not in best or rank > best[item][0]:
                best[item] = (rank, quote, m)
        for item, (_, quote, m) in best.items():
            w = worth[quote]
            out[item] = {"divine": m["price"] * w, "volume": m["volume"], "low": m["low"] * w, "high": m["high"] * w,
                         "hours": m["hours"], "quote": quote}
        return out

    def prices(self, league: str) -> dict[str, dict]:
        """item name -> {"name", "divine", "volume" (a day), "low", "high", "source"} (exchange-traded items only).
        The last 6 hours, so prices follow the market; the whole day for items that did not trade in them."""
        names = self.names()
        day = self.rates(league, HOURS)
        out = {}
        for meta, rec in {**day, **self.rates(league, RECENT)}.items():
            name = names.get(meta)
            if name:
                out[name] = {"name": name, "divine": rec["divine"], "volume": (day.get(meta) or rec)["volume"],
                             "low": rec["low"], "high": rec["high"], "source": "GGG exchange"}
        return out

    # ---- trend and spread ---------------------------------------------------------------------------------
    def trends(self, league: str) -> dict[str, dict]:
        """item name -> {"change": %, "span": hours, "spark": prices per 6 hours, oldest first (None = too few
        trades)}, over the saved hours (up to a week).

        Each item is followed in one market, the one it traded in most: the same item often costs different amounts
        in exalted and in divine, and jumping between them would look like a rise. A point needs trades in at least
        half of its hours and 10 items worth half a divine, or 5 divine, changing hands. The change compares the median of the
        first three points with the median of the last three; "span" is the time between their middles."""
        names = self.names()
        files = self._files()
        if not files:
            return {}
        now = int(time.time()) // 3600 * 3600
        n = min(KEEP, (now - min(files)) // 3600) // BUCKET
        if n < 6:
            return {}
        market = {item: rec["quote"] for item, rec in self.rates(league, n * BUCKET).items() if item != DIVINE}
        points: dict[str, list] = {}
        for i in range(n):
            mk = self._markets(league, BUCKET, now - (n - 1 - i) * BUCKET * 3600)
            worth = self._worth(mk)
            for item, quote in market.items():
                m = mk.get((item, quote))
                if not m or quote not in worth or m["hours"] < BUCKET / 2:
                    continue
                paid = m["paid"] * worth[quote]
                if paid >= 5 or (m["volume"] >= MIN_ITEMS and paid >= 0.5):
                    points.setdefault(item, [None] * n)[i] = m["price"] * worth[quote]
        out = {}
        for item, pts in points.items():
            idx = [i for i, v in enumerate(pts) if v]
            if item not in names or len(idx) < 6:
                continue
            first, last = (sorted(pts[i] for i in part)[1] for part in (idx[:3], idx[-3:]))
            out[names[item]] = {"change": (last / first - 1) * 100, "span": (idx[-2] - idx[1]) * BUCKET, "spark": pts}
        return out

    def gaps(self, league: str, hours: int = RECENT, min_share: float = 2 / 3) -> list[dict]:
        """The same item paid for in different currencies: where it was cheapest and dearest, both in divine, when
        both markets traded in most of the hours and at least 10 items each. {"name", "buy"/"sell" (currency), "buy_price"/"sell_price" (in
        that currency), "buy_items"/"sell_items" traded, "gap" in %, "turnover" of the smaller market in divine}."""
        names = self.names()
        mk = self._markets(league, hours)
        worth = self._worth(mk)
        by_item: dict[str, list] = defaultdict(list)
        for (item, quote), m in mk.items():
            if item not in QUOTES and item in names and quote in worth and m["hours"] >= hours * min_share \
                    and m["volume"] >= MIN_ITEMS:
                by_item[item].append((m["price"] * worth[quote], quote, m))
        out = []
        for item, ms in by_item.items():
            if len(ms) < 2:
                continue
            lo, hi = min(ms, key=lambda x: x[0]), max(ms, key=lambda x: x[0])
            out.append({"name": names[item], "buy": names.get(lo[1]), "buy_price": lo[2]["price"],
                        "sell": names.get(hi[1]), "sell_price": hi[2]["price"], "gap": (hi[0] / lo[0] - 1) * 100,
                        "divine": lo[0], "hours": hours,
                        "buy_items": lo[2]["volume"], "sell_items": hi[2]["volume"],
                        "turnover": min(x[2]["paid"] * worth[x[1]] for x in (lo, hi))})
        return out
