"""Local web app: the same advisor session as the MCP server, behind a small JSON API and one page.

Run: soe web   (http://127.0.0.1:8770)
Single user, local only. Long calls (support optimizer, plan) block for their duration.
"""
from __future__ import annotations

import json
import os
import traceback
from pathlib import Path

from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from soe.i18n import t
from soe.advisor.session import Session

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Slop of Exile Toolkit", docs_url="/api/docs", redoc_url=None)
# the shared stylesheet and the fonts every page and overlay uses (local, so overlays work offline)
from fastapi.staticfiles import StaticFiles  # noqa: E402
app.mount("/static", StaticFiles(directory=STATIC), name="static")
session = Session(os.environ.get("SOE_KB") or None)
# the build the player worked on last; loaded again on start, so a restart never swaps or loses it
LAST = Path(os.environ.get("SOE_LAST_BUILD") or Path(__file__).resolve().parents[2] / "data" / "user" / "last_session.json")


def _save_last():
    if not session.loaded:
        return
    try:
        LAST.parent.mkdir(parents=True, exist_ok=True)
        LAST.write_text(json.dumps({"code": session.export_code(), "name": session.name, "source": session.source,
                                    "original_code": session.original_code}), encoding="utf-8")
    except Exception:
        traceback.print_exc()


def _restore_last():
    if not LAST.exists():
        return
    try:
        d = json.loads(LAST.read_text(encoding="utf-8"))
        with session.lock:
            session.load(d["original_code"] or d["code"], d.get("name") or "build")
            if d.get("code") and d.get("code") != d.get("original_code"):  # changes the player applied
                session.pob.load_code(d["code"], session.name)
                session.base = session.pob.summary()
            session.source = d.get("source")
    except Exception:
        traceback.print_exc()


@app.middleware("http")
async def _build_header(request: Request, call_next):
    """Every answer says which build it was computed on; the page compares it with the build it shows.
    The page's language (X-SOE-Lang: en|pl) applies to every text this request produces."""
    from soe.i18n import reset_lang, set_lang

    token = set_lang(request.headers.get("X-SOE-Lang") or request.query_params.get("lang"))
    try:
        resp = await call_next(request)
    finally:
        reset_lang(token)
    if session.build_id:
        resp.headers["X-SOE-Build"] = session.build_id
    if request.url.path.startswith("/static/"):
        # check for a newer file every time (cheap: ETag), or an update shows new pages in the old style
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.exception_handler(Exception)
async def _errors(request: Request, exc: Exception):
    traceback.print_exc()
    return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)


def _goals(damage: float = 1, survive: float = 1, speed: float = 1):
    from soe.optimize.objective import Objective

    return Objective.from_goals({"damage": damage, "survive": survive, "speed": speed})


def locked(fn, *a, **kw):
    with session.lock:
        return fn(*a, **kw)


def _saved(result):
    with session.lock:
        _save_last()
    return result


@app.get("/")
def index():
    # no-cache: after an update the browser checks for the new page instead of showing the old one
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/status")
def status():
    meta = {}
    try:
        meta = session.kb.meta()
    except Exception as e:  # KB not built yet
        meta = {"error": str(e)}
    return {"loaded": session.loaded, "name": session.name, "kb": meta, "source": session.source,
            "build_id": session.build_id, "summary": session.base if session.loaded else None,
            "poe2db": __import__("soe.kb.poe2db", fromlist=["status"]).status()}


@app.post("/api/load")
def load(payload: dict = Body(...)):
    return _saved(locked(session.load, payload["code"], payload.get("name") or "build"))


@app.post("/api/ask")
def ask(payload: dict = Body(...)):
    from soe.advisor.assistant import ask as run

    return locked(run, session, payload.get("question") or "", payload.get("skill") or None,
                  payload.get("goal") or None, payload.get("budget"))


@app.post("/api/find_upgrade")
def find_upgrade(payload: dict = Body(...)):
    from soe.prices.trade import find_upgrade as run

    return locked(run, session, payload["slot"], payload.get("wanted") or None, payload.get("budget"),
                  _goals(payload.get("damage", 1), payload.get("survive", 1), payload.get("speed", 1)))


@app.post("/api/ai")
def ai_start(payload: dict = Body(...)):
    """Ask Claude (with the soe tools) about the build open in the app; poll /api/ai/{id}."""
    from soe.web.ai import jobs

    def run():
        session._need_build()
        return jobs.start(payload.get("question") or "", session.export_code(), session.base, payload.get("resume"))
    return locked(run)


@app.get("/api/ai/{job_id}")
def ai_poll(job_id: str):
    from soe.web.ai import jobs

    return jobs.view(job_id)


@app.get("/api/skills")
def skills():
    from soe.advisor.assistant import _skill_list

    return locked(lambda: _skill_list(session.pob))


@app.post("/api/main_skill")
def main_skill(payload: dict = Body(...)):
    return _saved(locked(session.apply_changes, [{"op": "set_main_skill", "group": payload["group"], "skill": payload["skill"]}]))


_TREE_CACHE: dict = {}


@app.get("/api/tree")
def tree():
    """Passive tree geometry (from the knowledge base) + what this build has allocated."""
    def build():
        asc = session.base.get("ascendancy")
        key = (session.kb.meta().get("built_at"), asc)
        if key not in _TREE_CACHE:
            nodes = session.kb._rows("SELECT id, name, type, ascendancy, stats, linked, x, y FROM nodes")
            _TREE_CACHE.clear()
            _TREE_CACHE[key] = [n for n in nodes if n["x"] is not None and (not n["ascendancy"] or n["ascendancy"] == asc)
                                and n["type"] not in ("ClassStart",)]
        alloc = {n["id"]: n["weapon_set"] for n in session.pob.allocated_nodes()}
        return {"nodes": _TREE_CACHE[key], "allocated": alloc,
                "active_weapon_set": session.pob.points()["active_weapon_set"]}
    return locked(build)


@app.get("/api/node_path")
def node_path(id: int):
    def run():
        info = session.pob.node_info(id)
        return {"path": session.pob.node_path(id), "node": info}
    return locked(run)


@app.post("/api/import")
def import_character(payload: dict = Body(...)):
    return _saved(locked(session.import_character, payload["ref"], payload.get("name") or None))


@app.post("/api/resync")
def resync():
    return _saved(locked(session.resync))


@app.post("/api/reset")
def reset():
    return _saved(locked(session.reset))


@app.get("/api/export")
def export():
    return {"code": locked(session.export_code)}


@app.get("/api/overview")
def overview(all_skills: bool = True):
    return locked(session.overview, all_skills)


@app.get("/api/item")
def item(slot: str):
    return locked(session.item, slot)


@app.get("/api/config")
def config(search: str | None = None, only_set: bool = True):
    return locked(session.config, search, only_set)


@app.get("/api/checkup")
def checkup(damage: float = 2, survive: float = 2, mana: float = 1, ease: float = 1, speed: float = 1,
            deep: bool = True):
    from soe.advisor.checkup import run_checkup

    return locked(run_checkup, session, {"damage": damage, "survive": survive, "mana": mana, "ease": ease,
                                         "speed": speed}, deep)


@app.get("/api/stat_weights")
def stat_weights(damage: float = 1, survive: float = 1, speed: float = 1):
    from soe.optimize.stat_weights import stat_weights as sw

    return locked(lambda: sw(session.pob, session.base, _goals(damage, survive, speed)))


@app.get("/api/rank_passives")
def rank_passives(metric: str = "dps", max_cost: int = 6, limit: int = 15):
    return locked(session.rank_passives, metric, ("Notable", "Keystone"), max_cost, limit)


@app.get("/api/rank_respec")
def rank_respec(metric: str = "dps", limit: int = 15):
    return locked(session.rank_respec, metric, limit)


@app.post("/api/whatif_passives")
def whatif_passives(payload: dict = Body(...)):
    return locked(session.whatif_passives, payload.get("add"), payload.get("remove"))


@app.post("/api/whatif_item")
def whatif_item(payload: dict = Body(...)):
    return locked(session.whatif_item, payload["slot"], payload.get("item_text"))


@app.post("/api/try")
def try_changes(payload: dict = Body(...)):
    return locked(session.try_changes, payload["steps"])


@app.post("/api/apply")
def apply_changes(payload: dict = Body(...)):
    return _saved(locked(session.apply_changes, payload["steps"]))


@app.get("/api/optimize_supports")
def optimize_supports(group: int | None = None, damage: float = 1, survive: float = 1, speed: float = 1,
                      budget: float | None = None):
    from soe.optimize.supports import optimize_supports as opt

    return locked(opt, session, group, _goals(damage, survive, speed), budget_divine=budget)


@app.get("/api/optimize_tree")
def optimize_tree(damage: float = 1, survive: float = 1, speed: float = 1, max_moves: int = 6):
    from soe.optimize.tree import optimize_tree as opt

    return locked(opt, session, _goals(damage, survive, speed), max_moves)


@app.get("/api/plan")
def plan(damage: float = 1, survive: float = 1, speed: float = 1, top: int = 12, budget: float | None = None):
    from soe.optimize.plan import improvement_plan

    return locked(improvement_plan, session, {"damage": damage, "survive": survive, "speed": speed}, top=top,
                  budget_divine=budget)


@app.get("/api/uniques")
def uniques(slot: str, damage: float = 1, survive: float = 1, limit: int = 15):
    from soe.items.uniques import rank_uniques

    return locked(rank_uniques, session, slot, _goals(damage, survive), limit)


@app.get("/api/try_unique")
def try_unique(name: str, slot: str | None = None, damage: float = 1, survive: float = 1):
    from soe.items.uniques import try_unique as tu

    return locked(tu, session, name, slot, _goals(damage, survive))


@app.get("/api/mod_upgrades")
def mod_upgrades(slot: str, damage: float = 1, survive: float = 1, limit: int = 8):
    from soe.items.craft import mod_upgrades as mu

    return locked(mu, session, slot, _goals(damage, survive), limit)


@app.get("/api/gear_audit")
def gear_audit(damage: float = 1, survive: float = 1):
    from soe.items.gear import gear_audit as ga

    return locked(ga, session, _goals(damage, survive))


@app.get("/api/item_analysis")
def item_analysis(slot: str, damage: float = 1, survive: float = 1):
    from soe.items.gear import item_analysis as ia

    return locked(ia, session, slot, _goals(damage, survive))


@app.get("/api/skill_groups")
def skill_groups():
    """Socket groups with every gem's game text (description, stats at its level cap, tags, requirements)
    and why a support does nothing when it does not apply."""
    from soe.advisor.assistant import explain_not_applied

    def run():
        session._need_build()
        dps = {}
        for d in session.skill_dps():
            k = (d.get("group"), d.get("base_name") or d.get("name"))
            dps[k] = max(dps.get(k, 0), d.get("TotalDPS") or 0, d.get("MinionDPS") or 0, d.get("TotalDotDPS") or 0)
        out = []
        for g in session.pob.groups():
            if not g.get("gems"):
                continue
            gems = []
            for x in g["gems"]:
                kb = session.kb.gem(x["name"]) or {}
                gems.append({**{k: x.get(k) for k in ("name", "support", "level", "quality", "enabled", "applies")},
                             "why_not": explain_not_applied(x["not_applied"]) if x.get("not_applied") else None,
                             "description": kb.get("description"), "stats": kb.get("stats_text") or [],
                             "tags": kb.get("tag_string"), "max_level": kb.get("max_level"),
                             "req": {a: kb.get(f"req_{a}") for a in ("str", "dex", "int") if kb.get(f"req_{a}")}})
            out.append({"index": g["index"], "main": g.get("main"), "enabled": g.get("enabled"), "label": g.get("label"),
                        "skills": g.get("skills") or [], "slot": g.get("slot"), "gems": gems,
                        "dps": max([v for (gi, _), v in dps.items() if gi == g["index"]] or [0])})
        return {"groups": out}
    return locked(run)


@app.get("/api/craft_plan")
def craft_plan(slot: str, damage: float = 1, survive: float = 1):
    from soe.items.craftplan import craft_plan as cp

    return locked(cp, session, slot, _goals(damage, survive))


# ---- data status and updates ------------------------------------------------------------

def _reload_engine():
    """After the updater installed a new PoB or knowledge base: a fresh session with the player's build again."""
    global session
    old = session
    session = Session(os.environ.get("SOE_KB") or None)
    _TREE_CACHE.clear()
    _restore_last()
    try:
        old.close_pool()
    except Exception:
        pass


@app.get("/api/data_status")
def data_status():
    from soe.pipeline.autoupdate import updater

    updater.on_new_engine = updater.on_new_engine or _reload_engine
    updater.maybe_start()  # every visit: checks again when the last check is older than 6 h
    return updater.status()


@app.post("/api/settings")
def set_settings(payload: dict = Body(...)):
    from soe.pipeline.autoupdate import set_setting

    out = {}
    if "auto_update_app" in payload:
        out = set_setting("auto_update_app", bool(payload["auto_update_app"]))
    if payload.get("lang") in ("en", "pl"):  # background updates speak the language the player picked
        out = set_setting("lang", payload["lang"])
    return out


@app.post("/api/rules/accept")
def rules_accept():
    from soe.kb import craft_rules

    return craft_rules.accept()


@app.post("/api/data_update")
def data_update(payload: dict = Body(default={})):
    from soe.pipeline.autoupdate import updater

    updater.on_new_engine = updater.on_new_engine or _reload_engine
    if payload.get("what") == "app":
        r = updater.update_app()
        if r.get("ok") and os.environ.get("SOE_RESTART_CODE"):
            # started by run.bat / start.bat: exit with the restart code, the launcher starts the new version
            import threading

            threading.Timer(1.5, lambda: os._exit(int(os.environ["SOE_RESTART_CODE"]))).start()
            r["restarting"] = True
        return r
    full = payload.get("what") == "full"
    started = updater.maybe_start(force=True, full=full)
    if started and full and os.environ.get("SOE_RESTART_CODE"):
        import threading
        import time

        def restart_when_done():  # a forced update that pulled new app code: start the new version
            time.sleep(2)
            while updater.running:
                time.sleep(1)
            if updater.restart_needed:
                time.sleep(2)
                os._exit(int(os.environ["SOE_RESTART_CODE"]))
        threading.Thread(target=restart_when_done, daemon=True).start()
    return {"started": started, "status": updater.status()}


_QUICK: dict = {}


@app.get("/api/quick")
def quick(damage: float = 1, survive: float = 1):
    """The assistant's quick check-up (no AI): resistances, attributes, spirit, mana, weakest max hit, gear to
    replace first, best passives. Cached per build state and goals."""
    from soe.advisor.quick import quick_check

    def run():
        key = (session.build_id, session.pob.export_xml().__hash__(), damage, survive, __import__("soe.i18n", fromlist=["lang"]).lang())
        if key not in _QUICK:
            _QUICK.clear()
            _QUICK[key] = quick_check(session, _goals(damage, survive))
        return _QUICK[key]
    return locked(run)


@app.get("/api/craft/for_slot")
def craft_for_slot(slot: str, damage: float = 1, survive: float = 1):
    from soe.items.forge_build import slot_target

    return locked(slot_target, session, slot, _goals(damage, survive))


@app.post("/api/craft/value")
def craft_value(payload: dict = Body(...)):
    from soe.items.forge_build import target_value

    if not session.loaded:
        return {"slot": None, "note": t("Load a build to see what this item gives your character.",
                                         "Wczytaj build, żeby zobaczyć, ile ten item da Twojej postaci.")}
    return locked(target_value, session, payload.get("slot"), payload["base"], int(payload.get("ilvl") or 82),
                  payload.get("wanted") or [], _goals(payload.get("damage", 1), payload.get("survive", 1)))


# Crafting tab: KB only (no build, no PoB lock), works before a build is loaded.
@app.get("/api/craft/bases")
def craft_bases(type: str | None = None, q: str | None = None):
    from soe.items.crafter import CRAFT_TYPES, craft_bases as run

    return {"types": list(CRAFT_TYPES), "bases": run(session.kb, type, q)}


@app.get("/api/craft/pool")
def craft_pool(base: str, ilvl: int = 82, augment: str | None = None):
    from soe.items.crafter import craft_pool as run

    return run(session.kb, base, ilvl, augment or None)


@app.post("/api/craft/routes")
def craft_routes(payload: dict = Body(...)):
    from soe.items.crafter import craft_routes as run

    return run(session.kb, payload["base"], int(payload.get("ilvl") or 82), payload.get("wanted") or [],
               sims=int(payload.get("sims") or 2000), augment=payload.get("augment") or None)


@app.post("/api/craft/read")
def craft_read(payload: dict = Body(...)):
    """A pasted item: base, item level, rarity, augment and every mod matched to the pool (Forge: Guide me)."""
    from soe.items.coach import read_item

    it = read_item(session.kb, payload.get("item_text") or "")
    it.pop("groups", None)
    return it


@app.post("/api/craft/coach")
def craft_coach(payload: dict = Body(...)):
    """Strategies from the pasted item to the goal mods, budget to BIS (soe.items.coach)."""
    from soe.items.coach import coach

    b = payload.get("budget_divine")
    return coach(session.kb, payload.get("item_text") or "", payload.get("wanted"),
                 sims=int(payload.get("sims") or 600), budget_divine=float(b) if b not in (None, "") else None)


_ICON_POOL = None


@app.get("/api/icon")
async def icon(name: str, kind: str = "item", fallback: str | None = None):
    """Icon of an item, base or gem from poe2db (cached in data/icons). fallback: tried when name has none
    (a rare's own name -> its base). Runs on its own two threads, so a page full of new icons never queues
    the PoB calculations behind poe2db downloads."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    from fastapi import HTTPException

    from soe.web.icons import cached_icon, icon_file

    global _ICON_POOL
    if _ICON_POOL is None:
        _ICON_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="icons")
    loop = asyncio.get_running_loop()
    for n in [name, fallback]:
        if n:
            p = cached_icon(n, kind) or await loop.run_in_executor(_ICON_POOL, icon_file, n, kind)
            if p:
                return FileResponse(p, headers={"Cache-Control": "public, max-age=604800"})
    raise HTTPException(404, "no icon")


@app.get("/api/equipment")
def equipment():
    """Equipped items (the active weapon set) with their mod lines, for the gear view."""
    from soe.advisor.checkup import split_item
    from soe.items.craft import _clean

    def run():
        session._need_build()
        out = []
        for it in session.pob.items(active_only=True):
            head, imp, exp = split_item(it["raw"])
            flags = lambda ln: [t for t in ("fractured", "desecrated", "crafted", "rune", "enchant") if "{" + t + "}" in ln]
            out.append({"slot": it["slot"], "name": it["name"], "base": it.get("base"), "rarity": it.get("rarity"),
                        "implicits": [{"text": _clean(x), "flags": flags(x)} for x in imp if x.strip()],
                        "mods": [{"text": _clean(x), "flags": flags(x)} for x in exp if x.strip()]})
        return {"level": session.base.get("level"), "items": out}
    return locked(run)


@app.post("/api/search_items")
def search_items(payload: dict = Body(...)):
    """Trade listings with these mods (minimums at ~80% of the given values), each measured in PoB."""
    from soe.prices.trade import _relaxed, search_items as run

    mods = [_relaxed(m) for m in payload["mods"]]
    r = locked(run, session, payload["slot"], mods, payload.get("budget"),
               _goals(payload.get("damage", 1), payload.get("survive", 1), payload.get("speed", 1)))
    r["searched_mods"] = mods
    return r


@app.get("/api/ideal_item")
def ideal_item(slot: str, damage: float = 1, survive: float = 1):
    from soe.items.craft import ideal_item as ii

    return locked(ii, session, slot, _goals(damage, survive))


@app.get("/api/combos")
def combos(damage: float = 1, survive: float = 1):
    from soe.combo.mechanics import suggest_combos

    return locked(suggest_combos, session, _goals(damage, survive))


@app.get("/api/prices")
def prices(names: str = ""):
    from soe.prices import default_prices

    p = default_prices()
    return {"status": p.status(), "prices": {n: p.price(n) for n in names.split("|") if n}}


@app.get("/api/league")
def league():
    from soe.prices import default_prices
    return default_prices().league_info()


@app.post("/api/league")
def set_league(payload: dict = Body(...)):
    from soe.prices import ninja
    try:
        return ninja.choose_league(payload.get("league"))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/prices/override")
def price_override(payload: dict = Body(...)):
    """The player's own price of an item (in divine) for the current league; empty or 0 goes back to poe.ninja."""
    from soe.prices import default_prices

    try:
        div = float(payload["divine"]) if payload.get("divine") not in (None, "") else None
    except (TypeError, ValueError):
        return JSONResponse({"error": t("Not a number.", "To nie jest liczba.")}, status_code=400)
    try:
        return {"price": default_prices().set_override(payload["name"], div)}
    except ValueError:
        return JSONResponse({"error": t("A price cannot be negative.", "Cena nie może być ujemna.")}, status_code=400)


@app.get("/api/prices/overrides")
def price_overrides():
    from soe.prices import default_prices

    p = default_prices()
    return {"league": p.league, "overrides": [{**v, **(p.price(v["name"]) or {})} for v in p.overrides().values()]}


@app.get("/api/kb/search")
def kb_search(q: str, kind: str | None = None, limit: int = 20):
    return session.kb.search(q, kind, limit)


@app.get("/api/kb/gem")
def kb_gem(name: str):
    return session.kb.gem(name)


@app.get("/api/kb/unique")
def kb_unique(name: str):
    return session.kb.unique(name)


def _already_running(url: str) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(url + "/api/status", timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


# ---- overlays (the desktop app shows these pages in always-on-top windows) ----------------------------
OVERLAYS = {"price": "overlay-price.html", "regex": "regex.html", "campaign": "overlay-campaign.html",
            "settings": "settings.html", "sim": "simulator.html", "economy": "economy.html",
            "filter": "lootfilter.html", "upgrade": "quickupgrade.html", "instill": "instill.html",
            "well": "wellofsouls.html", "notes": "notes.html", "wheel": "wheel.html", "guides": "guides.html",
            "links": "links.html", "stash": "stash.html", "atlas": "atlas.html", "sheets": "sheets.html",
            "classes": "classes.html", "keys": "keys.html", "scan": "scan.html"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(STATIC.parents[2] / "assets" / "soe.ico", headers={"Cache-Control": "no-cache"})


@app.get("/overlay/{name}")
def overlay(name: str):
    page = OVERLAYS.get(name)
    if not page:
        return JSONResponse({"error": "unknown overlay"}, status_code=404)
    return FileResponse(STATIC / page, headers={"Cache-Control": "no-cache"})


@app.post("/api/pricecheck")
def pricecheck(payload: dict = Body(...)):
    """Price (and, with a loaded build, the build impact) of an item copied in game."""
    from soe.prices import pricecheck as pc
    try:
        return pc.check(payload.get("text") or "", session if session.base else None,
                        use_trade=payload.get("trade", True), lock=session.lock, search=payload.get("search"),
                        keep=bool(payload.get("keep", True)))
    except ValueError as e:
        kind = "search" if payload.get("search") is not None else "not_item"
        return JSONResponse({"error": str(e), "kind": kind}, status_code=400)


@app.post("/api/pricecheck/rule")
def pricecheck_rule(payload: dict = Body(...)):
    """Mark a mod as valuable from its value up, or remove that mark."""
    from soe.prices import rules
    text = payload.get("text") or ""
    try:
        rules.toggle(text)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return {"valuable": rules.matches(text)}


@app.get("/api/pricecheck/trend")
def pricecheck_trend(name: str):
    """The price chart of one item: asked for after the price, which must not wait for it."""
    from soe.prices import default_prices, economy
    return {"name": name, "trend": economy.trend(default_prices(), name)}


@app.get("/api/pricecheck/history")
def pricecheck_history():
    from soe.prices import pricecheck as pc
    return {"history": [{k: v for k, v in h.items()} | {"i": i} for i, h in enumerate(pc.HISTORY)]}


@app.post("/api/pricecheck/history/clear")
def pricecheck_clear():
    from soe.prices import pricecheck as pc
    pc.HISTORY.clear()
    return {"history": []}


@app.get("/api/pricecheck/history/{i}")
def pricecheck_again(i: int):
    from soe.prices import pricecheck as pc
    if not 0 <= i < len(pc.HISTORY):
        return JSONResponse({"error": "no such entry"}, status_code=404)
    return pricecheck({"text": pc.HISTORY[i]["raw"], "search": pc.HISTORY[i].get("search")})


@app.get("/regex")
def regex_page():
    return FileResponse(STATIC / "regex.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/regex/catalog")
def regex_catalog(ctx: str = "gear"):
    from soe.regex import catalog
    return {"ctx": ctx, "entries": catalog.entries(ctx, session.kb), "lines": catalog.all_lines(ctx, session.kb), "presets": catalog.presets(ctx, session.kb)}


@app.post("/api/regex/build")
def regex_build(payload: dict = Body(...)):
    from soe.regex import builder
    try:
        return builder.build(payload.get("ctx", "gear"), payload.get("wants") or [], payload.get("avoid") or [],
                             bool(payload.get("match_all")), session.kb)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/regex/slots")
def regex_slots():
    from soe.regex import slots
    return {"slots": slots.load()}


@app.post("/api/regex/slots")
def regex_slots_save(payload: dict = Body(...)):
    from soe.regex import slots
    return {"slots": slots.save(payload.get("slots") or [])}


@app.get("/api/game/state")
def game_state(ahead: int = 6):
    """Zone, campaign steps and speedrun timer from the game's Client.txt."""
    from soe.game import service
    return service.state(max(1, min(ahead, 30)))


@app.post("/api/game/step")
def game_step(payload: dict = Body(...)):
    from soe.game import service
    service.tracker().toggle(payload["id"])
    return service.state()


@app.post("/api/game/reset")
def game_reset(payload: dict = Body(...)):
    from soe.game import service
    tr = service.tracker()
    (tr.reset_run if payload.get("what") == "run" else tr.reset_campaign)()
    return service.state()


@app.get("/api/game/runs")
def game_runs():
    """Finished speedruns, newest first."""
    from soe.game import service
    return service.tracker().runs_view()


@app.post("/api/game/runs")
def game_runs_change(payload: dict = Body(...)):
    """{"delete": start} removes a run; {"compare": start or null} picks the run the timer compares with."""
    from soe.game import service
    tr = service.tracker()
    if "delete" in payload:
        tr.delete_run(payload["delete"])
    if "compare" in payload:
        tr.compare_with(payload["compare"])
    return tr.runs_view()


@app.get("/api/links")
def links_list():
    from soe import links
    from soe.prices import default_prices
    return {"links": links.load(), "defaults": links.defaults(default_prices().league)}


@app.post("/api/links")
def links_save(payload: dict = Body(...)):
    from soe import links
    try:
        return {"link": links.save(payload)}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/links/{link_id}/delete")
def links_delete(link_id: str):
    from soe import links
    links.delete(link_id)
    return {"ok": True}


@app.get("/api/backup")
def backup_export():
    """The player's settings in one file (hotkeys, patterns, notes, links, price rules, filter, speedruns)."""
    import time

    from soe import backup
    name = f"soe-settings-{time.strftime('%Y-%m-%d')}.json"
    return JSONResponse(backup.export(), headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/backup/restore")
def backup_restore(payload: dict = Body(...)):
    from soe import backup
    try:
        return backup.restore(payload)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/game/settings")
def game_settings(payload: dict = Body(...)):
    from soe.game import service
    if "client_log" in payload:
        service.set_log(payload.get("client_log"))
    if "read_log" in payload:
        service.set_reading(bool(payload["read_log"]))
    if "character" in payload:
        tr = service.tracker()
        tr.saved["character"] = payload.get("character") or None
        tr._write()
    return service.state()


@app.get("/api/sheet/{name}")
def sheet(name: str):
    """Expedition or Sekhemas facts from poe2db, with the player's marks."""
    from soe.kb import sheets
    from soe.prices import default_prices
    if name not in sheets.NAMES:
        return JSONResponse({"error": "unknown sheet"}, status_code=404)
    d = sheets.load(name)
    if d is None:
        return JSONResponse({"error": t("poe2db could not be read. Try again in 10 minutes.",
                                        "Nie udało się odczytać poe2db. Spróbuj za 10 minut.")}, status_code=503)
    if name == "expedition":
        d = sheets.priced(d, default_prices())
    else:
        from soe.regex import data
        own = {data.norm(p) for p in data.PROPERTIES["relic"]}
        d = {**d, "relics": [x for x in data.lines("relic", session.kb) if x not in own]}
    return {**d, "marks": sheets.marks()}


@app.post("/api/sheets/mark")
def sheet_mark(payload: dict = Body(...)):
    from soe.kb import sheets
    try:
        return {"marks": sheets.mark(str(payload.get("key") or ""), payload.get("mark"))}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


def _atlas(fn):
    """fn(trees), with the player's message when the tree data is missing or the plan is not one."""
    from soe.kb import gametrees
    try:
        return fn(gametrees.atlas_trees())
    except gametrees.NoData:
        return JSONResponse({"error": t("The atlas data could not be fetched. Try again in 10 minutes.",
                                        "Nie udało się pobrać danych Atlasu. Spróbuj za 10 minut.")}, status_code=503)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/atlas")
def atlas():
    from soe import atlasplan
    return _atlas(lambda trees: {"trees": trees, "plans": atlasplan.plans(trees)})


@app.post("/api/atlas/{action}")
def atlas_change(action: str, payload: dict = Body(...)):
    """save {id, name, picks} | delete {id} | encode {picks} | decode {code}"""
    from soe import atlasplan as A
    fn = {"save": lambda tr: {"plans": A.save(payload, tr)},
          "delete": lambda tr: {"plans": A.delete(str(payload.get("id") or ""), tr)},
          "encode": lambda tr: {"code": A.encode(A.clean(payload.get("picks"), tr)[0])},
          "decode": lambda tr: A.decode(str(payload.get("code") or ""), tr)}.get(action)
    return _atlas(fn) if fn else JSONResponse({"error": "unknown action"}, status_code=404)


def _buildfile(fn, *args):
    from soe.kb import gametrees
    try:
        return locked(fn, session, *args)
    except gametrees.NoData:
        return JSONResponse({"error": t("GGG's passive tree data could not be fetched. Try again in 10 minutes.",
                                        "Nie udało się pobrać danych drzewka od GGG. Spróbuj za 10 minut.")}, status_code=503)
    except (ValueError, OSError) as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/classes")
def build_classes():
    from soe import buildfile
    from soe.kb import gametrees
    try:
        return {"classes": buildfile.classes()}
    except gametrees.NoData:
        return {"classes": []}


@app.post("/api/new_build")
def new_build(payload: dict = Body(...)):
    from soe import buildfile
    r = _buildfile(buildfile.new, str(payload.get("class") or ""), payload.get("ascendancy") or None, payload.get("level"))
    return r if isinstance(r, JSONResponse) else _saved(r)


@app.post("/api/buildfile/save")
def buildfile_save(payload: dict = Body(default={})):
    """The loaded build as a .build file in the game's Build Planner folder."""
    from soe import buildfile
    return _buildfile(buildfile.save, payload.get("name") or None)


@app.post("/api/buildfile/load")
def buildfile_load(payload: dict = Body(...)):
    from soe import buildfile
    r = _buildfile(buildfile.load, str(payload.get("text") or ""))
    return r if isinstance(r, JSONResponse) else _saved(r)


@app.post("/api/scan")
def scan_prices(payload: dict = Body(...)):
    """Prices of the item names in recognised text (the desktop app's screen scan)."""
    from soe import scan
    from soe.prices import default_prices
    lines = payload.get("lines")
    if not isinstance(lines, list):
        return JSONResponse({"error": "lines must be a list"}, status_code=400)
    return scan.find(lines, default_prices())


@app.get("/api/desktop/keys")
def desktop_keys():
    """Every hotkey with what it does, for the keyboard page."""
    from soe.desktop import config
    return {"keys": config.describe_keys(config.load_settings())}


@app.get("/api/ascendancies")
def ascendancies():
    """Classes and ascendancies in the knowledge base (the class names come with GGG's tree data)."""
    from soe import buildfile
    from soe.kb import gametrees
    try:
        return {"classes": buildfile.classes()}
    except gametrees.NoData:
        rows = session.kb._rows("SELECT DISTINCT ascendancy FROM nodes WHERE ascendancy IS NOT NULL ORDER BY ascendancy")
        return {"classes": [{"class": t("All", "Wszystkie"), "ascendancies": [r["ascendancy"] for r in rows]}]}


@app.get("/api/ascendancy")
def ascendancy(name: str):
    rows = session.kb._rows("SELECT name, type, stats FROM nodes WHERE ascendancy = ? ORDER BY type DESC, name", (name,))
    out: dict[tuple, dict] = {}
    for r in rows:
        stats = r["stats"] if isinstance(r["stats"], list) else []
        if stats and r["type"] not in ("ClassStart", "AscendClassStart"):
            key = (r["name"], *stats)
            out.setdefault(key, {"name": r["name"], "stats": stats, "notable": r["type"] == "Notable", "times": 0})["times"] += 1
    return {"name": name, "nodes": sorted(out.values(), key=lambda n: (not n["notable"], n["name"]))}


WALLPAPERS = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg", b"RIFF": "webp"}


def _wallpaper() -> Path | None:
    d = Path(os.environ.get("SOE_WALLPAPER_DIR") or Path(__file__).resolve().parents[2] / "data" / "user")
    return next((d / f"wallpaper.{e}" for e in WALLPAPERS.values() if (d / f"wallpaper.{e}").exists()), None)


@app.get("/api/wallpaper")
def wallpaper():
    f = _wallpaper()
    return FileResponse(f, headers={"Cache-Control": "no-cache"}) if f else JSONResponse({"error": "none"}, status_code=404)


@app.post("/api/wallpaper")
async def set_wallpaper(request: Request):
    """The picture behind the main window (the file itself as the body; nothing = take it away). PNG, JPG or WebP,
    told by what is in the file, up to 12 MB."""
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > 12_000_000:
            return JSONResponse({"error": t("The picture is too big (12 MB at most).",
                                            "Obrazek jest za duży (najwyżej 12 MB).")}, status_code=400)
    ext = next((e for head, e in WALLPAPERS.items() if data.startswith(head) and (e != "webp" or data[8:12] == b"WEBP")), None)
    if data and not ext:
        return JSONResponse({"error": t("Pick a PNG, JPG or WebP picture.", "Wybierz obrazek PNG, JPG albo WebP.")}, status_code=400)
    while (old := _wallpaper()) is not None:
        old.unlink()
    if data:
        d = Path(os.environ.get("SOE_WALLPAPER_DIR") or Path(__file__).resolve().parents[2] / "data" / "user")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"wallpaper.{ext}").write_bytes(data)
    return {"set": bool(data)}


def _stash(fn):
    from soe.prices import default_prices
    try:
        return fn(default_prices())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/stash")
def stash_view():
    from soe import stash
    return _stash(stash.view)


@app.post("/api/stash/{action}")
def stash_change(action: str, payload: dict = Body(default={})):
    """add {text, add_up} | qty {name, qty} | undo | save | clear"""
    from soe import stash
    fn = {"add": lambda p: stash.add(str(payload.get("text") or ""), p, bool(payload.get("add_up"))),
          "qty": lambda p: stash.set_qty(str(payload.get("name") or ""), int(payload.get("qty") or 0), p),
          "undo": stash.undo, "save": stash.save_total, "clear": stash.clear}.get(action)
    return _stash(fn) if fn else JSONResponse({"error": "unknown action"}, status_code=404)


@app.get("/api/desktop/settings")
def desktop_settings():
    from soe.desktop import config
    return {"settings": config.load_settings(),
            "commands": [{"command": c, "label": t(en, pl)} for c, en, pl in config.CHAT_COMMANDS],
            "overlays": [{"id": i, "label": t(en, pl)} for i, en, pl in config.WHEEL_OVERLAYS]}


@app.post("/api/desktop/settings")
def desktop_settings_save(payload: dict = Body(...)):
    """Hotkeys and chat commands; the desktop app binds them again after the page saves."""
    from soe.desktop import config
    cfg = config.load_settings()
    new = payload.get("settings") or {}
    bad = []
    keys = [new.get("hotkeys", {}).get("price"), new.get("regex_overlay"), new.get("campaign_overlay"),
            new.get("notes_overlay"), new.get("notes_lock"), new.get("wheel_key"),
            *(new.get("panels") or {}).values(),
            *(new.get("chat") or {}).keys(), *(new.get("regex") or {}).keys()]
    for k in keys:
        if k and not config.validate_hotkey(k):
            bad.append(k)
    used = [k for k in keys if k]
    dup = sorted({k for k in used if used.count(k) > 1})
    if bad or dup:
        return JSONResponse({"error": t("Unknown keys: ", "Nieznane klawisze: ") + ", ".join(bad) if bad else
                             t("The same key twice: ", "Ten sam klawisz dwa razy: ") + ", ".join(dup)}, status_code=400)
    for k in ("hotkeys", "advanced_copy", "chat", "regex", "regex_overlay", "campaign_overlay", "only_in_game",
              "notes_overlay", "wheel_key", "wheel", "panels", "copy_preview", "notes_lock"):
        if k == "wheel" and k in new and not config.valid_wheel(new[k]):
            return JSONResponse({"error": t("The wheel has an action that does not exist.",
                                            "Na kole jest akcja, która nie istnieje.")}, status_code=400)
        if k in new:
            cfg[k] = new[k]
    config.save_settings(cfg)
    return desktop_settings()


def _sim(sid: str, fn=None):
    """Run fn on a simulator session and return its view (400 with the reason when the step is not allowed)."""
    from soe.items import simulator
    try:
        sim = simulator.get(sid)
    except KeyError:
        return JSONResponse({"error": t("This simulation expired: start a new one.",
                                        "Ta symulacja wygasła: zacznij nową.")}, status_code=404)
    try:
        with session.lock:
            if fn:
                fn(sim)
            return sim.view()
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/sim/new")
def sim_new(payload: dict = Body(...)):
    from soe.items import simulator
    try:
        sim = simulator.new(session.kb, payload["base"], int(payload.get("ilvl") or 82))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    if payload.get("wanted"):
        sim.set_wanted(payload["wanted"])
    return sim.view()


@app.get("/api/sim/{sid}")
def sim_view(sid: str):
    return _sim(sid)


@app.post("/api/sim/{sid}/act")
def sim_act(sid: str, payload: dict = Body(...)):
    return _sim(sid, lambda s: s.act(payload["action"], payload.get("omens") or [], outcome=payload.get("outcome")))


@app.post("/api/sim/import")
def sim_import(payload: dict = Body(...)):
    """Start from an item copied in game ("text", or the last price-checked one with "last"). When its lines fit
    several sets of mods: {"options": [...], "text"}, then again with "choice" = the id of one."""
    from soe.items import importer
    try:
        text = _item_text(payload)
        with session.lock:
            sim, info = importer.load(session.kb, text, payload.get("choice"))
            return {**info, "text": text, **({"sim": sim.view()} if sim else {})}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/sim/{sid}/socket")
def sim_socket(sid: str, payload: dict = Body(...)):
    """Put an augment (rune, soul core...) into a socket."""
    return _sim(sid, lambda s: s.socket(payload.get("index"), payload.get("name")))


@app.post("/api/sim/{sid}/hand")
def sim_hand(sid: str, payload: dict = Body(...)):
    """Change the item by hand: {"add": {type, group, tier}}, {"remove": index} or {"clear_cost": true}."""
    def run(s):
        if payload.get("clear_cost"):
            return s.clear_cost()
        if "remove" in payload:
            return s.remove_mod(payload["remove"])
        add = payload.get("add") or {}
        return s.add_mod(add.get("type"), add.get("group"), add.get("tier"))
    return _sim(sid, run)


@app.post("/api/sim/{sid}/series")
def sim_series(sid: str, payload: dict = Body(...)):
    """How many of one Chaos Orb it usually takes to get every wanted mod."""
    return _sim_read(sid, lambda s: s.series(str(payload.get("action") or ""), payload.get("omens") or []))


def _sim_read(sid: str, fn):
    """Something about a simulation that changes nothing in it."""
    from soe.items import simulator
    try:
        with session.lock:
            return fn(simulator.get(sid))
    except KeyError:
        return JSONResponse({"error": t("This simulation expired: start a new one.",
                                        "Ta symulacja wygasła: zacznij nową.")}, status_code=404)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/sim/{sid}/preview")
def sim_preview(sid: str, payload: dict = Body(...)):
    """What Hinekora's Lock foresees for a currency."""
    return _sim_read(sid, lambda s: s.preview(payload.get("action"), payload.get("omens") or []))


@app.get("/api/sim/{sid}/step/{step}")
def sim_step(sid: str, step: int):
    """Replay: the item after that many steps."""
    return _sim_read(sid, lambda s: s.step_view(step))


@app.post("/api/sim/{sid}/branch")
def sim_branch(sid: str, payload: dict = Body(...)):
    """Go on from an earlier step in a new simulation; the old one stays."""
    return _sim_read(sid, lambda s: s.branch(payload.get("step")).view())


@app.post("/api/sim/{sid}/choose")
def sim_choose(sid: str, payload: dict = Body(...)):
    return _sim(sid, lambda s: s.choose(payload.get("index"), bool(payload.get("reroll"))))


@app.post("/api/sim/{sid}/undo")
def sim_undo(sid: str):
    return _sim(sid, lambda s: s.undo())


@app.post("/api/sim/{sid}/reset")
def sim_reset(sid: str):
    return _sim(sid, lambda s: s.reset())


@app.post("/api/sim/{sid}/want")
def sim_want(sid: str, payload: dict = Body(...)):
    return _sim(sid, lambda s: s.set_wanted(payload.get("wanted") or []))


def _economy():
    from soe.prices import default_prices, economy
    p = default_prices()
    try:
        economy.snapshot(p)  # once a day: our own price history
    except Exception:
        pass
    return p, economy


@app.get("/api/economy/categories")
def economy_categories():
    p, economy = _economy()
    return {"league": p.league, "categories": economy.categories(), "status": p.status()}


@app.get("/api/economy/table")
def economy_table(type: str = "Currency"):
    p, economy = _economy()
    try:
        return {"league": p.league, "type": type, "rows": economy.table(p, type)}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/economy/movers")
def economy_movers(min_divine: float = 0.05):
    p, economy = _economy()
    return economy.movers(p, min_divine=min_divine)


@app.get("/api/economy/flips")
def economy_flips():
    p, economy = _economy()
    return economy.flips(p)


@app.get("/api/economy/history")
def economy_history(name: str):
    p, economy = _economy()
    return economy.history(p, name)


def _filter(fn):
    try:
        return fn()
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/filter/files")
def filter_files():
    from soe.lootfilter import service as F
    d = F.folder()
    return {"folder": str(d), "found": d.is_dir(), "files": F.files(), "settings": F.settings()}


@app.post("/api/filter/settings")
def filter_settings(payload: dict = Body(...)):
    from soe.lootfilter import service as F
    cfg = F.settings()
    for k in ("folder", "auto_refresh", "tiers", "exceptional"):
        if k in payload:
            cfg[k] = payload[k] or (None if k == "folder" else payload[k])
    F.save_settings(cfg)
    return filter_files()


@app.post("/api/filter/copy")
def filter_copy(payload: dict = Body(...)):
    from soe.lootfilter import service as F
    from soe.prices import default_prices
    return _filter(lambda: F.make_copy(payload["source"], default_prices()))


@app.get("/api/filter/blocks")
def filter_blocks(name: str):
    from soe.lootfilter import service as F
    return _filter(lambda: F.summary(name))


@app.post("/api/filter/edit")
def filter_edit(payload: dict = Body(...)):
    from soe.lootfilter import service as F
    return _filter(lambda: F.edit(payload["name"], int(payload["i"]), payload.get("change") or {},
                                  bool(payload.get("whole_section"))))


@app.post("/api/filter/undo")
def filter_undo(payload: dict = Body(...)):
    from soe.lootfilter import service as F
    return _filter(lambda: F.go_back(payload["name"], bool(payload.get("redo"))))


@app.post("/api/filter/test")
def filter_test(payload: dict = Body(...)):
    """Which block the game uses for an item (pasted text, or the last price-checked item)."""
    from soe.lootfilter import service as F
    from soe.prices import pricecheck as pc
    text = payload.get("text") or (pc.HISTORY[0]["raw"] if pc.HISTORY and payload.get("last") else "")
    if not text:
        return JSONResponse({"error": t("Paste an item (Ctrl+C in game) or price-check one first.",
                                        "Wklej item (Ctrl+C w grze) albo najpierw go wyceń.")}, status_code=400)
    return _filter(lambda: F.test_item(payload["name"], text, payload.get("area_level"), session.kb))


@app.post("/api/quick_upgrade")
def quick_upgrade(payload: dict = Body(...)):
    """Trade listings for a slot with the stats this build values most, under a budget, measured in PoB."""
    from soe.prices import quickupgrade, trade
    if not session.base:
        return JSONResponse({"error": t("Load your build first.", "Najpierw wczytaj build.")}, status_code=400)
    try:
        return locked(quickupgrade.search, session, payload["slot"], payload.get("budget_divine"),
                      _goals(payload.get("damage", 1), payload.get("survive", 1)),
                      same_unique=bool(payload.get("same_unique")), min_rarity=payload.get("min_rarity"))
    except trade.TradeError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/quick_upgrade/slots")
def quick_upgrade_slots():
    from soe.prices import quickupgrade
    if not session.base:
        return {"slots": [], "loaded": False}
    out = []
    for s_ in quickupgrade.SLOTS:
        it = session.item(s_)
        if it:
            out.append({"slot": s_, "item": it.get("name") or it.get("base"),
                        "unique": str(it.get("rarity")).upper() == "UNIQUE"})
    return {"slots": out, "loaded": True}


@app.get("/api/instill/rank")
def instill_rank(damage: float = 1, survive: float = 1, max_divine: float | None = None, limit: int = 30):
    from soe.items import instill
    from soe.prices import default_prices
    if not session.base:
        return JSONResponse({"error": t("Load your build first.", "Najpierw wczytaj build.")}, status_code=400)
    return locked(instill.rank, session, _goals(damage, survive), limit, default_prices(), max_divine)


@app.get("/api/instill/lookup")
def instill_lookup(emotions: str):
    """Notables three emotions give, e.g. emotions=Paranoia,Greed,Isolation."""
    from soe.items import instill
    from soe.prices import default_prices
    tv = session.kb.meta().get("tree_version") or "0_5"
    em = [e.strip() for e in emotions.split(",") if e.strip()]
    rows = instill.lookup(tv, em)
    p = default_prices()
    return {"emotions": instill.ORDER, "items": [{**r, "cost": instill.cost(p, r["recipe"])} for r in rows]}


def _item_text(payload: dict) -> str:
    from soe.prices import pricecheck as pc
    text = payload.get("text") or (pc.HISTORY[0]["raw"] if pc.HISTORY and payload.get("last") else "")
    if not text:
        raise ValueError(t("Paste an item (Ctrl+C in game) or price-check one first.",
                           "Wklej item (Ctrl+C w grze) albo najpierw go wyceń."))
    return text


@app.post("/api/well/bones")
def well_bones(payload: dict = Body(...)):
    from soe.items import wellofsouls
    try:
        text = _item_text(payload)
        return {"bones": wellofsouls.bones_for(session.kb, text), "text": text}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/well/analyse")
def well_analyse(payload: dict = Body(...)):
    """What a bone can reveal on an item, how often, and what each option is worth to the loaded build."""
    from soe.items import wellofsouls
    try:
        return wellofsouls.analyse(session.kb, _item_text(payload), payload["bone"], payload.get("side") or None,
                                   session if session.base else None)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/launch/check")
def launch_check(save: bool = False):
    """Big-patch readiness: data sources, the code's assumptions about the game, changes since the last snapshot."""
    from soe.pipeline import launch
    return locked(launch.run, False, session.pob, save)


@app.get("/api/notes")
def notes_list():
    from soe import notes
    return {"pages": notes.pages()}


@app.get("/api/notes/{pid}")
def notes_get(pid: str):
    from soe import notes
    p = notes.get(pid)
    return p or JSONResponse({"error": "no such page"}, status_code=404)


@app.post("/api/notes")
def notes_save(payload: dict = Body(...)):
    from soe import notes
    try:
        return notes.save(payload)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/notes/{pid}/delete")
def notes_delete(pid: str):
    from soe import notes
    notes.delete(pid)
    return {"pages": notes.pages()}


@app.get("/api/guides")
def guides_list():
    from soe import guides
    from soe.i18n import lang
    return {"guides": guides.listing(lang())}


@app.get("/api/guides/{gid}")
def guides_get(gid: str):
    from soe import guides
    from soe.i18n import lang
    text = guides.get(gid, lang())
    return {"id": gid, "markdown": text} if text else JSONResponse({"error": "no such guide"}, status_code=404)


_started = False


@app.on_event("startup")
def _startup():
    """Runs when the server starts, whether from `soe web` or from the desktop app."""
    global _started
    if _started:
        return
    _started = True
    _restore_last()  # the player's build from the last session
    from soe.pipeline.autoupdate import updater

    updater.on_new_engine = _reload_engine
    updater.maybe_start()  # new PoB / poe2db / prices in the background, the app works meanwhile
    if os.environ.get("SOE_AUTOUPDATE") != "0":
        from soe.web import ui_icons
        ui_icons.warm()  # the icons of the tabs and overlays, once, in the background


@app.get("/api/ui_icons")
def ui_icon_map():
    from soe.web import ui_icons
    return {"groups": ui_icons.GROUPS, "tabs": ui_icons.TABS}


def main(host: str = "127.0.0.1", port: int = 8770, open_browser: bool = False):
    import threading
    import time
    import webbrowser

    import uvicorn

    url = f"http://{host}:{port}"
    if _already_running(url):  # second click on the launcher: just show the app
        print(f"Slop of Exile Toolkit is already running: {url}")
        if open_browser:
            webbrowser.open(url)
        return

    if open_browser:
        def opener():
            for _ in range(120):
                if _already_running(url):
                    webbrowser.open(url)
                    return
                time.sleep(0.5)
        threading.Thread(target=opener, daemon=True).start()

    print(f"Slop of Exile Toolkit: {url}  (close this window to stop it)")
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    import sys

    main(open_browser="--open" in sys.argv)
