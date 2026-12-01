"""Campaign guide and speedrun timer, driven by the zones the game writes to Client.txt.

- the route (soe/game/data, from PoE2 MultiTool, MIT) lists steps per zone: bosses, quest items, NPCs, waypoints,
  rewards (passive points, spirit, resistances); English and Polish
- entering a zone shows its steps and the next ones; steps of zones the route has passed count as done, a step can
  also be ticked by hand
- the speedrun timer starts when a new character enters The Riverbank (area level 1), splits when you first enter
  each zone and each act, and stops in the endgame town; times come from the log, so loading screens count (RTA)
- finished runs are kept; the timer compares with the best one, or with the run the player picks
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
MAX_RUNS = 100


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
        return self._fill(d)

    @staticmethod
    def _fill(d: dict) -> dict:
        d.setdefault("done", [])        # steps ticked by hand
        d.setdefault("furthest", -1)    # route index reached
        d.setdefault("run", None)       # current speedrun
        d.setdefault("pb", None)        # best finished run
        d.setdefault("character", None)
        if "runs" not in d:             # finished runs, oldest first (older versions kept only the best one)
            d["runs"] = [dict(d["pb"])] if d["pb"] else []
        d.setdefault("compare", None)   # start of the run to compare with (None = the best one)
        return d

    def replace(self, saved: dict) -> None:
        """Take other saved settings (restoring a backup)."""
        with self.lock:
            self.saved = self._fill(dict(saved))
            self._write()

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
                self._enter(ev["id"].lower(), ev["level"], ev["ts"], ev.get("tick"))
            elif k == "scene":
                self.scene = ev["name"]
            elif k == "level":
                self.levels[ev["name"]] = {"cls": ev["cls"], "level": ev["level"], "ts": ev["ts"]}
            elif k == "whisper" and not ev.get("replay"):
                self.whispers.insert(0, {k2: ev[k2] for k2 in ("direction", "who", "text", "ts")})
                del self.whispers[20:]

    @staticmethod
    def _since(run: dict, ts: float, tick: int | None) -> float:
        """Seconds from the run's start. The log's dates are whole seconds; its millisecond counter is exact, but it
        starts again with Windows, so it only counts while it agrees with the dates. The start itself stays the date:
        that is how a run is known again when the log is read once more."""
        by_date = ts - run["start"]
        if tick is not None and run.get("tick") is not None:
            exact = (tick - run["tick"]) / 1000
            if abs(exact - by_date) < 1.5:
                return exact
        return by_date

    def _enter(self, zone: str, level: int, ts: float, tick: int | None = None) -> None:
        r = route()
        self.zone, self.zone_level = zone, level
        changed = False
        # a new character: The Riverbank at area level 1 starts a new campaign and a new run
        if zone == r.start_zone and level == 1:
            self.saved.update(done=[], furthest=-1,
                              run={"start": ts, "tick": tick, "splits": {}, "acts": {}, "finish": None})
            changed = True
        idx = r.first_index.get(zone)
        if idx is not None and idx > self.saved["furthest"] and not zone.endswith("_town"):
            self.saved["furthest"] = idx
            changed = True
        run = self.saved.get("run")
        if run and not run.get("finish"):
            at = self._since(run, ts, tick)
            if zone not in run["splits"]:
                run["splits"][zone] = at
                changed = True
            act = next((a["number"] for a in r.speed_acts if zone in a["zones"]), None)
            if act is not None and str(act) not in run["acts"]:
                run["acts"][str(act)] = at
                changed = True
            if zone == r.finish_zone:
                run["finish"] = at
                me = self._me()
                done = {**run, "character": me["name"] if me else None, "cls": me["cls"] if me else None}
                # the log is read again after a restart: the same run is kept once
                runs = [x for x in self.saved["runs"] if x["start"] != run["start"]] + [done]
                best = min(runs, key=lambda x: x["finish"])
                self.saved["runs"] = [x for x in runs if x is best or x in runs[-MAX_RUNS:]]
                self.saved["pb"] = dict(best)
                changed = True
        if changed:
            self._write()

    # ---- actions -----------------------------------------------------------------------------------------
    def toggle(self, step_id: str) -> None:
        with self.lock:
            done = self.saved["done"]
            (done.remove(step_id) if step_id in done else done.append(step_id))
            self._write()

    def delete_run(self, start: float) -> None:
        with self.lock:
            runs = self.saved["runs"] = [x for x in self.saved["runs"] if x["start"] != start]
            self.saved["pb"] = dict(min(runs, key=lambda x: x["finish"])) if runs else None
            if self.saved["compare"] == start:
                self.saved["compare"] = None
            self._write()

    def compare_with(self, start: float | None) -> None:
        with self.lock:
            self.saved["compare"] = start if any(x["start"] == start for x in self.saved["runs"]) else None
            self._write()

    def _reference(self) -> dict:
        """The run the timer compares with: the picked one, else the best one."""
        pick = self.saved.get("compare")
        return next((x for x in self.saved["runs"] if x["start"] == pick), None) or self.saved.get("pb") or {}

    def runs_view(self) -> dict:
        """Finished runs, newest first, with each act's start time and the gap to the compared run."""
        r = route()
        with self.lock:
            ref, pb = self._reference(), self.saved.get("pb") or {}
            out = []
            for x in reversed(self.saved["runs"]):
                acts = []
                for a in r.speed_acts:
                    at, base = x["acts"].get(str(a["number"])), (ref.get("acts") or {}).get(str(a["number"]))
                    if at is not None:
                        acts.append({"act": a["number"], "name": a["name"], "at": at,
                                     "delta": at - base if base is not None and x["start"] != ref.get("start") else None})
                out.append({"start": x["start"], "finish": x["finish"], "acts": acts, "cls": x.get("cls"),
                            "character": x.get("character"), "best": x["start"] == pb.get("start"),
                            "compared": x["start"] == ref.get("start"),
                            "delta": x["finish"] - ref["finish"] if x["start"] != ref.get("start") else None})
            return {"runs": out}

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
            # hideouts, maps and zones the route does not know: no steps (the last character's progress would be noise)
            run = self.saved.get("run")
            timer = None
            if run:
                elapsed = run["finish"] if run.get("finish") is not None else max(0.0, now - run["start"])
                pb = self._reference()
                acts = []
                for a in r.speed_acts:
                    key = str(a["number"])
                    if key in run["acts"]:
                        best = (pb.get("acts") or {}).get(key)
                        acts.append({"act": a["number"], "name": a["name"], "at": run["acts"][key],
                                     "pb": best, "delta": run["acts"][key] - best if best is not None else None})
                timer = {"elapsed": elapsed, "finished": run.get("finish") is not None, "acts": acts,
                         "pb": pb.get("finish"), "is_pb": pb.get("start") == (self.saved.get("pb") or {}).get("start"),
                         "zones_done": len(run["splits"])}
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
