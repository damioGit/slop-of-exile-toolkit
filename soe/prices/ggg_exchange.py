"""Currency prices from GGG's own Currency Exchange history (the official, public API).

GET https://web.poecdn.com/api/currency-exchange/poe2/<hour> returns, for one hour, every market (a pair of items)
that traded in every league: volume and the lowest/highest exchange ratio. It is "purely historical", one digest per
hour, and an hour never changes once written, so each hour is downloaded once and kept in data/prices/cx/.

Prices in divine: from markets paired with the Divine Orb directly; other items through the Exalted or Chaos Orb
rate. Each price is the volume-weighted middle of the hour's ratios over the last day.

Items are game metadata paths (Metadata/Items/Currency/CurrencyModValues = Divine Orb); their names come from
RePoE's base_items.json (generated from the game files), cached for a week.

This covers what the in-game exchange trades (currency, omens, runes, soul cores, essences, emotions, catalysts...),
not uniques or rares. GGG's rules apply: an identifying User-Agent, at most once an hour, stop at the end of the
stream, back off on 429.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "prices"
API = "https://web.poecdn.com/api/currency-exchange/poe2"
NAMES_URL = "https://repoe-fork.github.io/poe2/base_items.json"
UA = "slop-of-exile-toolkit/0.3 (local Path of Exile 2 toolkit; currency exchange history, hourly)"
DIVINE = "Metadata/Items/Currency/CurrencyModValues"
EXALTED = "Metadata/Items/Currency/CurrencyAddModToRare"
CHAOS = "Metadata/Items/Currency/CurrencyRerollRare"
HOURS = 24
MAX_STEPS = 30  # hours fetched in one refresh at most (catching up after the app was off)


def _get(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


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
    def _hour_file(self, ts: int) -> Path:
        return self.dir / f"{ts}.json"

    def refresh(self) -> int:
        """Download the hours missing from the last day (each hour once). Returns how many were fetched."""
        if self.offline:
            return 0
        now = int(time.time()) // 3600 * 3600
        start = now - HOURS * 3600
        have = sorted(int(p.stem) for p in self.dir.glob("[0-9]*.json")) if self.dir.exists() else []
        ts = max([start] + [h + 3600 for h in have if h >= start])
        fetched = 0
        while ts < now and fetched < MAX_STEPS:
            try:
                d = _get(f"{API}/{ts}")
            except urllib.error.HTTPError as e:
                self.errors.append(f"hour {ts}: {e.code}")
                break  # 429 or a refusal: try again next hour
            except (urllib.error.URLError, OSError, ValueError) as e:
                self.errors.append(f"hour {ts}: {type(e).__name__}")
                break
            nxt = int(d.get("next_change_id") or 0)
            self.dir.mkdir(parents=True, exist_ok=True)
            self._hour_file(ts).write_text(json.dumps({"ts": ts, "next": nxt, "markets": d.get("markets", [])}),
                                           encoding="utf-8")
            fetched += 1
            if nxt <= ts:  # the end of the stream: the next hour is not written yet
                break
            ts = nxt
        # keep a week of hours
        for p in self.dir.glob("[0-9]*.json"):
            if int(p.stem) < now - 7 * 86400:
                p.unlink(missing_ok=True)
        return fetched

    # ---- prices -------------------------------------------------------------------------------------------
    def rates(self, league: str, hours: int = HOURS) -> dict[str, dict]:
        """metadata -> {"divine", "volume"} for the league over the last `hours` hours."""
        now = int(time.time()) // 3600 * 3600
        pair_rates: dict[tuple, list] = defaultdict(list)  # (item, quote) -> [(price of item in quote, volume)]
        for p in sorted(self.dir.glob("[0-9]*.json")) if self.dir.exists() else []:
            if int(p.stem) < now - hours * 3600:
                continue
            for m in json.loads(p.read_text(encoding="utf-8")).get("markets", []):
                if m.get("league") != league or len(m.get("market_pair", [])) != 2:
                    continue
                a, b = m["market_pair"]
                lo, hi, vol = m.get("lowest_ratio", {}), m.get("highest_ratio", {}), m.get("volume_traded", {})
                try:
                    # a ratio {a: x, b: y} means x of a trade for y of b: one a is worth y/x of b
                    mid_a_in_b = ((lo[b] / lo[a]) + (hi[b] / hi[a])) / 2
                except (KeyError, ZeroDivisionError, TypeError):
                    continue
                # volume of each side in its own units (how many of that item changed hands)
                pair_rates[(a, b)].append((mid_a_in_b, vol.get(a) or 0))
                pair_rates[(b, a)].append((1 / mid_a_in_b, vol.get(b) or 0))

        def avg(pairs):
            tot = sum(v for _, v in pairs) or len(pairs)
            return sum(r * (v or 1) for r, v in pairs) / tot, sum(v for _, v in pairs)

        out: dict[str, dict] = {DIVINE: {"divine": 1.0, "volume": None}}
        via = {}
        for q in (EXALTED, CHAOS):
            if pair_rates.get((q, DIVINE)):
                via[q] = avg(pair_rates[(q, DIVINE)])[0]
        items = {a for a, _ in pair_rates}
        for it in items:
            if it == DIVINE:
                continue
            if pair_rates.get((it, DIVINE)):
                price, vol = avg(pair_rates[(it, DIVINE)])
            else:
                for q, q_div in via.items():
                    if pair_rates.get((it, q)):
                        price, vol = avg(pair_rates[(it, q)])
                        price *= q_div
                        break
                else:
                    continue
            out[it] = {"divine": price, "volume": vol}
        return out

    def prices(self, league: str) -> dict[str, dict]:
        """item name -> {"name", "divine", "volume", "source"} for the league (exchange-traded items only)."""
        names = self.names()
        out = {}
        for meta, rec in self.rates(league).items():
            name = names.get(meta)
            if name:
                out[name] = {"name": name, "divine": rec["divine"], "volume": rec["volume"], "source": "GGG exchange"}
        return out
