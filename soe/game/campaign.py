"""Campaign guide and speedrun timer, driven by the zones the game writes to Client.txt.

- the route (soe/game/data, from PoE2 MultiTool, MIT) lists steps per zone: bosses, quest items, NPCs, waypoints,
  rewards (passive points, spirit, resistances); English and Polish
- entering a zone shows its steps and the next ones; steps of zones the route has passed count as done, a step can
  also be ticked by hand
- the speedrun timer starts when a new character enters The Riverbank (area level 1), splits when you first enter
  each zone and each act, and stops in the endgame town; times come from the log, so loading screens count (RTA)
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from soe.i18n import lang, t

DATA = Path(__file__).parent / "data"
ROOT = Path(__file__).resolve().parents[2]
USER = Path(os.environ.get("SOE_GAME_STATE") or ROOT / "data" / "user" / "campaign.json")
TOWNS = ("town", "hideout")


def _load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8-sig"))


class Route:
    def __init__(self):
        en, pl = _load("campaign-route-poe2.json"), _load("campaign-route-poe2-pl.json")
        pl_steps = {s["id"]: s for a in pl["acts"] for s in a["steps"]}
        self.steps: list[dict] = []
        self.acts: list[dict] = []
        for a in en["acts"]:
            self.acts.append({"number": a["actNumber"], "name": a["actName"]})
            for s in a["steps"]:
                p = pl_steps.get(s["id"], {})
                self.steps.append({**s, "act": a["actNumber"], "zoneId": s["zoneId"].lower(),
                                   "pl_description": p.get("description"), "pl_hint": p.get("hint")})
        self.zone_name: dict[str, str] = {}
        self.zone_act: dict[str, int] = {}
        for a in _load("campaign-zones-poe2.json")["zonesByAct"]:
            for z in a["zones"]:
                self.zone_name[z["id"].lower()] = z["name"]
                self.zone_act[z["id"].lower()] = a["actNumber"]
        sp = _load("speedrun-route.json")
        self.start_zone, self.finish_zone = sp["startZone"].lower(), sp["finishZone"].lower()
        self.speed_acts = [{"number": a["number"], "name": a["name"], "zones": [z["id"].lower() for z in a["zones"]]}
                           for a in sp["acts"]]
        for a in sp["acts"]:
            for z in a["zones"]:
                self.zone_name.setdefault(z["id"].lower(), z["name"])
        # first route index of each zone
        self.first_index: dict[str, int] = {}
        for i, s in enumerate(self.steps):
            self.first_index.setdefault(s["zoneId"], i)

    def step_view(self, s: dict, done: bool) -> dict:
        pl = lang() == "pl"
        return {"id": s["id"], "type": s["type"], "zone": s["zone"], "act": s["act"],
                "text": (s.get("pl_description") if pl else None) or s["description"],
                "hint": (s.get("pl_hint") if pl else None) or s.get("hint"),
                "reward": s.get("reward"), "optional": s["type"] == "optional", "done": done}


_route: Route | None = None


def route() -> Route:
    global _route
    if _route is None:
        _route = Route()
    return _route


class Tracker:
    """Keeps the campaign position and the speedrun of the character playing now."""

    def __init__(self, state_file: Path = USER):
        self.file = Path(state_file)
        self.lock = threading.Lock()
        self.zone: str | None = None
        self.zone_level: int | None = None
        self.scene: str | None = None
        self.levels: dict[str, dict] = {}
        self.whispers: list[dict] = []
        self.saved = self._read()

    # ---- persistence -------------------------------------------------------------------------------------
    def _read(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        d.setdefault("done", [])        # steps ticked by hand
        d.setdefault("furthest", -1)    # route index reached
        d.setdefault("run", None)       # current speedrun
        d.setdefault("pb", None)        # best finished run
        d.setdefault("character", None)
        return d

    def _write(self) -> None:
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(self.saved, indent=1), encoding="utf-8")
        except OSError:
            pass

    # ---- events ------------------------------------------------------------------------------------------
    def on_event(self, ev: dict) -> None:
        with self.lock:
            k = ev["kind"]
            if k == "area":
                self._enter(ev["id"].lower(), ev["level"], ev["ts"])
            elif k == "scene":
                self.scene = ev["name"]
            elif k == "level":
                self.levels[ev["name"]] = {"cls": ev["cls"], "level": ev["level"], "ts": ev["ts"]}
            elif k == "whisper" and not ev.get("replay"):
                self.whispers.insert(0, {k2: ev[k2] for k2 in ("direction", "who", "text", "ts")})
                del self.whispers[20:]

    def _enter(self, zone: str, level: int, ts: float) -> None:
        r = route()
        self.zone, self.zone_level = zone, level
        changed = False
        # a new character: The Riverbank at area level 1 starts a new campaign and a new run
        if zone == r.start_zone and level == 1:
            self.saved.update(done=[], furthest=-1,
                              run={"start": ts, "splits": {}, "acts": {}, "finish": None})
            changed = True
        idx = r.first_index.get(zone)
        if idx is not None and idx > self.saved["furthest"] and not zone.endswith("_town"):
            self.saved["furthest"] = idx
            changed = True
        run = self.saved.get("run")
        if run and not run.get("finish"):
            if zone not in run["splits"]:
                run["splits"][zone] = ts - run["start"]
                changed = True
            act = next((a["number"] for a in r.speed_acts if zone in a["zones"]), None)
            if act is not None and str(act) not in run["acts"]:
                run["acts"][str(act)] = ts - run["start"]
                changed = True
            if zone == r.finish_zone:
                run["finish"] = ts - run["start"]
                pb = self.saved.get("pb")
                if not pb or run["finish"] < pb["finish"]:
                    self.saved["pb"] = dict(run)
                changed = True
        if changed:
            self._write()

    # ---- actions -----------------------------------------------------------------------------------------
    def toggle(self, step_id: str) -> None:
        with self.lock:
            done = self.saved["done"]
            (done.remove(step_id) if step_id in done else done.append(step_id))
            self._write()

    def reset_run(self) -> None:
        with self.lock:
            self.saved["run"] = None
            self._write()

    def reset_campaign(self) -> None:
        with self.lock:
            self.saved.update(done=[], furthest=-1)
            self._write()

    # ---- view --------------------------------------------------------------------------------------------
    def view(self, now: float, ahead: int = 6) -> dict:
        r = route()
        with self.lock:
            zone = self.zone
            done_ids = set(self.saved["done"])
            furthest = self.saved["furthest"]
            here, nxt = [], []
            if zone and zone in r.first_index:
                i0 = r.first_index[zone]
                here = [r.step_view(s, s["id"] in done_ids) for s in r.steps if s["zoneId"] == zone]
                after = [s for s in r.steps[i0:] if s["zoneId"] != zone]
                nxt = [r.step_view(s, s["id"] in done_ids) for s in after[:ahead]]
            elif furthest >= 0:  # in a hideout or a zone the route does not know: continue from where you were
                nxt = [r.step_view(s, s["id"] in done_ids) for s in r.steps[furthest:furthest + ahead]]
            run = self.saved.get("run")
            timer = None
            if run:
                elapsed = run["finish"] if run.get("finish") is not None else max(0.0, now - run["start"])
                pb = self.saved.get("pb") or {}
                acts = []
                for a in r.speed_acts:
                    key = str(a["number"])
                    if key in run["acts"]:
                        best = (pb.get("acts") or {}).get(key)
                        acts.append({"act": a["number"], "name": a["name"], "at": run["acts"][key],
                                     "pb": best, "delta": run["acts"][key] - best if best is not None else None})
                timer = {"elapsed": elapsed, "finished": run.get("finish") is not None, "acts": acts,
                         "pb": pb.get("finish"), "zones_done": len(run["splits"])}
            act = r.zone_act.get(zone) if zone else None
            act_name = next((a["name"] for a in r.acts if a["number"] == act), None)
            me = self._me()
            return {"zone": {"id": zone, "name": r.zone_name.get(zone or "") or self.scene, "level": self.zone_level,
                             "act": act, "act_name": act_name, "in_route": bool(zone and zone in r.first_index),
                             "town": bool(zone and (zone.endswith("_town") or "hideout" in zone))},
                    "steps": here, "next": nxt, "timer": timer, "character": me,
                    "progress": {"step": max(furthest, 0), "of": len(r.steps)},
                    "whispers": self.whispers[:5]}

    def _me(self) -> dict | None:
        name = self.saved.get("character")
        if name and name in self.levels:
            return {"name": name, **self.levels[name]}
        if not self.levels:
            return None
        # the character that levelled most recently (party members also show up here)
        name, rec = max(self.levels.items(), key=lambda kv: kv[1]["ts"])
        return {"name": name, **rec}


def fmt_time(sec: float | None) -> str:
    if sec is None:
        return "–"
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def describe(view: dict) -> str:
    """One line for logs and the tray tooltip."""
    z = view["zone"]
    if not z["id"]:
        return t("Waiting for the game log", "Czekam na log gry")
    return t(f"{z['name']} (act {z['act']})", f"{z['name']} (akt {z['act']})") if z["act"] else str(z["name"])
