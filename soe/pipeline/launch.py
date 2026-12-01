"""1.0 swap framework: every data source the toolkit uses, its fingerprint, and checks of what the code assumes.

When a big patch lands (1.0: new tree, uniques, mods, bases, acts, crafting) the toolkit's data comes from many
places. This module lists them in one registry, so one command can refresh them, compare them with the last run
and say what broke:

    soe launch            check only (fast): fingerprints, assumptions, report vs the last snapshot
    soe launch --refresh  first refresh everything: Path of Building (soe update), knowledge base, poe2db pages,
                          crafting rules, trade stats, poe.ninja league and prices, regex mod lines

Each source gives a fingerprint (counts and a hash, so a change shows up) and each check gives problems:
"error" (a feature is broken or wrong) or "warn" (worth a look). A snapshot of the fingerprints is saved in
data/launch/, and the report (markdown) says what changed since the previous one.

Adding a feature that relies on game data? Add its source and its check here.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "launch"


def _h(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _p(level: str, source: str, text: str, fix: str = "") -> dict:
    return {"level": level, "source": source, "text": text, "fix": fix}


# ---- sources: fingerprints --------------------------------------------------------------------------------
def src_pob(ctx) -> dict:
    kb = ctx["kb"]
    meta = kb.meta()
    counts = {t: kb._rows(f"SELECT COUNT(*) n FROM {t}")[0]["n"] for t in ("gems", "uniques", "nodes", "mods", "bases")}
    names = {t: _h(sorted(r["name"] for r in kb._rows(f"SELECT name FROM {t}"))) for t in ("gems", "uniques", "bases")}
    return {"pob_version": meta.get("pob_version"), "tree_version": meta.get("tree_version"),
            "built_at": meta.get("built_at"), "counts": counts, "names": names}


def src_poe2db(ctx) -> dict:
    from soe.kb import poe2db
    st = poe2db.status()
    return {k: st.get(k) for k in ("pages", "fetched", "missing", "stale") if k in st}


def src_regex(ctx) -> dict:
    from soe.regex import data
    out = {}
    for c in data.CONTEXTS:
        lines = data.lines(c, ctx["kb"])
        out[c] = {"lines": len(lines), "hash": _h(lines)}
    return out


def src_trade(ctx) -> dict:
    from soe.prices import trade
    try:
        ids = trade.stat_ids()
    except Exception as e:
        return {"error": str(e)}
    return {"stats": len(ids), "hash": _h(sorted(ids))}


def src_ninja(ctx) -> dict:
    from soe.prices import default_prices
    p = default_prices()
    st = p.status()
    return {"league": st.get("league"), "items": st.get("items"), "stale": st.get("stale_types"),
            "errors": st.get("errors")}


def src_campaign(ctx) -> dict:
    from soe.game import campaign
    r = campaign.route()
    return {"steps": len(r.steps), "zones": len(r.zone_name), "acts": [a["number"] for a in r.acts]}


def src_instill(ctx) -> dict:
    from soe.items import instill
    tv = ctx["kb"].meta().get("tree_version") or "0_5"
    rec = instill.recipes(tv)
    return {"tree_version": tv, "recipes": len(rec), "emotions": sorted({e for r in rec.values() for e in r["recipe"]})}


def src_craft_rules(ctx) -> dict:
    from soe.kb import craft_rules
    rep = craft_rules.report()
    return {"checked": rep.get("checked_items"), "changes": len(rep.get("changes") or [])}


def src_sheets(ctx) -> dict:
    from soe.kb import sheets
    out = {}
    for name in sheets.NAMES:
        d = sheets.load(name)
        out[name] = {k: [len(v), _h(v)] for k, v in d.items() if isinstance(v, list)} if d else None
    return out


def chk_sheets(ctx) -> list[dict]:
    from soe.kb import sheets
    out = []
    for name in sheets.NAMES:
        d = sheets.load(name)
        if d is None:
            out.append(_p("warn", "sheets", f"no {name} sheet", "open the Cheat sheets tab, or check soe/kb/sheets.py"))
            continue
        empty = [k for k, v in d.items() if isinstance(v, list) and not v]
        if empty:
            out.append(_p("warn", "sheets", f"{name}: nothing read for {', '.join(empty)}",
                          "poe2db changed its page: fix the parser in soe/kb/sheets.py and raise its FORMAT"))
    return out


def src_trees(ctx) -> dict:
    from soe.kb import gametrees as G
    try:
        return {"passives": len(G.passive_ids()), "ascendancies": sorted(G.ascendancies()),
                "trees": {x["id"]: _h(sorted((n["h"], n["name"], n["stats"]) for n in x["nodes"])) for x in G.atlas_trees()}}
    except G.NoData as e:
        return {"missing": str(e)}  # fetched when first used


SOURCES = {"sheets": src_sheets, "trees": src_trees, "pob": src_pob, "poe2db": src_poe2db, "regex": src_regex, "trade": src_trade, "ninja": src_ninja,
           "campaign": src_campaign, "instill": src_instill, "craft_rules": src_craft_rules}


# ---- checks: what the code assumes about the game -----------------------------------------------------------
def chk_instill(ctx) -> list[dict]:
    from soe.items import instill
    out = []
    tv = ctx["kb"].meta().get("tree_version") or "0_5"
    rec = instill.recipes(tv)
    if not rec:
        out.append(_p("error", "instill", f"no instill recipes in tree {tv}",
                      "PoB's tree.json lost the 'recipe' field or moved: fix soe/items/instill.recipes"))
    emotions = {e for r in rec.values() for e in r["recipe"]}
    new = sorted(emotions - set(instill.PREFIX))
    if new:
        out.append(_p("error", "instill", f"new emotions without an item name: {', '.join(new)}",
                      "add them to instill.PREFIX (poe2db 'Liquid Emotions' page)"))
    prices = ctx.get("prices")
    if prices:
        missing = [instill.item_name(e) for e in sorted(emotions) if not prices.price(instill.item_name(e))]
        if len(missing) > len(emotions) // 2:
            out.append(_p("warn", "instill", f"{len(missing)} of {len(emotions)} emotions have no poe.ninja price "
                          f"(names changed?): {', '.join(missing[:6])}", "compare with poe.ninja's Delirium list"))
    return out


def chk_regex(ctx) -> list[dict]:
    from soe.regex import catalog, data
    out = []
    for c in data.CONTEXTS:
        lines = data.lines(c, ctx["kb"])
        if not lines:
            out.append(_p("error", "regex", f"no mod lines for {c}", "poe2db page or table id changed: soe/regex/data.py"))
            continue
        have = {e["id"] for e in catalog.entries(c, ctx["kb"])}
        lost = [x[0] for x in catalog.CATALOG.get(c, []) if x[0] not in have]
        if lost:
            out.append(_p("warn", "regex", f"{c}: ready-made entries match no mod now: {', '.join(lost)}",
                          "the mod wording changed: update the regex in soe/regex/catalog.py"))
    return out


def chk_item_classes(ctx) -> list[dict]:
    from soe.items.parse import CLASS_SLOTS, WEAPON_CLASSES
    from soe.prices import trade
    kb = ctx["kb"]
    out = []
    types = {r["type"] for r in kb._rows("SELECT DISTINCT type FROM bases WHERE hidden = 0")}
    skip = {"Jewel", "Flask", "Charm", "Fishing Rod", "Transcendent Limb"}
    no_trade = sorted(t for t in types - skip if t not in trade.CATEGORY)
    if no_trade:
        out.append(_p("warn", "trade", f"base types without a trade category: {', '.join(no_trade)}",
                      "add them to soe/prices/trade.CATEGORY (trade2 /data/filters)"))
    known = {k.rstrip("s") for k in CLASS_SLOTS} | {w.rstrip("s") for w in WEAPON_CLASSES}
    unknown = sorted(t for t in types - skip if t.lower().rstrip("s") not in known and
                     t.lower() + "s" not in CLASS_SLOTS and t.lower() not in ("staff", "quarterstaff", "focus"))
    if unknown:
        out.append(_p("warn", "price check", f"item types the overlay may not put in a slot: {', '.join(unknown)}",
                      "check soe/items/parse.CLASS_SLOTS / WEAPON_CLASSES against a copied item's 'Item Class'"))
    return out


def chk_stat_lines(ctx) -> list[dict]:
    pob = ctx.get("pob")
    if pob is None:
        return []
    from soe.optimize.stat_weights import STATS
    from soe.prices import trade
    out = []
    bad = [line for _, line in STATS if not pob.mod_supported(line)]
    if bad:
        out.append(_p("error", "stat weights", f"PoB no longer understands: {'; '.join(bad[:8])}",
                      "update the wording in soe/optimize/stat_weights.STATS"))
    try:
        ids = trade.stat_ids()
        no_trade = [line for _, line in STATS if trade._norm(line) not in ids]
        if len(no_trade) > len(STATS) // 3:
            out.append(_p("warn", "quick upgrade", f"{len(no_trade)} stat lines unknown to the trade site",
                          "trade stat wording changed: Quick Upgrade searches fewer stats"))
    except Exception:
        pass
    return out


def chk_campaign(ctx) -> list[dict]:
    from soe.game import campaign, logwatch
    r = campaign.route()
    path = logwatch.find_log()
    if not path:
        return []
    seen = set()
    try:
        with open(path, "rb") as f:
            f.seek(max(0, path.stat().st_size - 3_000_000))
            text = f.read().decode("utf-8", "replace")
        seen = {m.lower() for m in re.findall(r'Generating level \d+ area "([^"]+)"', text)}
    except OSError:
        return []
    camp = {z for z in seen if re.match(r"^(g\d+|p\d+|c_g\d+)_", z)}
    unknown = sorted(z for z in camp if z not in r.zone_name and z not in r.first_index)
    return [_p("warn", "campaign", f"campaign zones in your log that the route does not know: {', '.join(unknown[:12])}",
               "new acts or zones: update soe/game/data (route and zones), then the speedrun acts")] if unknown else []


def chk_crafting(ctx) -> list[dict]:
    from soe.kb import craft_rules
    rep = craft_rules.report()
    ch = rep.get("changes") or []
    return [_p("warn", "crafting", f"{len(ch)} orbs/omens/bones read differently on poe2db than the Forge assumes",
               "Data panel: review and accept the crafting rules")] if ch else []


def chk_ninja(ctx) -> list[dict]:
    p = ctx.get("prices")
    if not p:
        return []
    st = p.status()
    out = []
    blocked = [e for e in st.get("errors") or [] if e.endswith(" 403")]
    if blocked:
        out.append(_p("error", "poe.ninja", f"poe.ninja refuses the app's requests (HTTP 403, a bot check) for "
                      f"{len(blocked)} categories; prices come from the last saved copy",
                      "usually temporary; if it stays, prices need another source (do not try to get past the check)"))
    elif st.get("errors"):
        out.append(_p("warn", "poe.ninja", f"categories that failed: {', '.join(st['errors'][:6])}",
                      "a category was renamed or removed: soe/prices/ninja EXCHANGE_TYPES / UNIQUE_TYPES"))
    if (st.get("items") or 0) < 200:
        out.append(_p("warn", "poe.ninja", f"only {st.get('items')} priced items in {st.get('league')}",
                      "a fresh league has few prices for a few hours; otherwise check the league name"))
    return out


def chk_trees(ctx) -> list[dict]:
    from soe.kb import gametrees as G
    out = []
    try:
        ids = G.passive_ids()
        rows = [int(r["id"]) for r in ctx["kb"]._rows("SELECT id FROM nodes") if str(r["id"]).isdigit()]
        lost = sum(r not in ids for r in rows)
        if lost > len(rows) * 0.02:
            out.append(_p("error", "trees", f"{lost} of {len(rows)} PoB passives have no id in GGG's tree export",
                          "the two are from different patches: .build files lose these passives until both are updated"))
        known = {v[0] for v in G.ATLAS_TREES.values()}
        trees = G.atlas_trees()
        new = [x["id"] for x in trees if x["id"] not in known]
        if new:
            out.append(_p("warn", "trees", f"atlas trees without a name: {', '.join(new)}", "add them to gametrees.ATLAS_TREES"))
        gone = sorted(known - {x["id"] for x in trees})
        if gone:
            out.append(_p("warn", "trees", f"atlas trees not in the data: {', '.join(gone)}",
                          "RePoE's atlas or Genesis file changed or is missing: check gametrees.SOURCES"))
    except G.NoData as e:
        out.append(_p("warn", "trees", f"no saved tree data ({e})", "open the Atlas tab once, or run soe launch --refresh"))
    return out


CHECKS = [chk_sheets, chk_trees, chk_instill, chk_regex, chk_item_classes, chk_stat_lines, chk_campaign, chk_crafting, chk_ninja]


# ---- run ---------------------------------------------------------------------------------------------------
def refresh(log=print) -> list[str]:
    """Pull every source again (the slow part of launch day)."""
    done = []
    from soe.pipeline.update import update
    try:
        r = update()
        done.append(f"Path of Building: {r.get('tag') or r}")
    except Exception as e:
        done.append(f"Path of Building update failed: {e}")
    from soe.kb import craft_rules, poe2db
    from soe.kb.query import KB
    kb = KB()
    try:
        r = poe2db.sync(kb, refresh=True, log=lambda *_: None)
        done.append(f"poe2db: {r['ok']}/{r['pages']} pages")
    except Exception as e:
        done.append(f"poe2db failed: {e}")
    try:
        craft_rules.check(force=True)
        done.append("crafting rules checked")
    except Exception as e:
        done.append(f"crafting rules failed: {e}")
    from soe.prices import trade
    f = trade.CACHE / "_trade_stats.json"
    if f.exists():
        f.unlink()
    trade._STATS = None
    from soe.regex import data
    for c in data.CONTEXTS:
        g = poe2db.DIR / f"_regex_{c}.json"
        if g.exists():
            g.unlink()
    data._mem.clear()
    from soe.kb import gametrees, sheets
    for name in sheets.NAMES:
        (poe2db.DIR / f"_sheet_{name}.json").unlink(missing_ok=True)
        done.append(f"sheet: {name}" if sheets.load(name) else f"sheet: {name} could not be fetched")
    for name in gametrees.SOURCES:
        try:
            gametrees.raw(name, force=True)
            done.append(f"trees: {name}")
        except gametrees.NoData:
            done.append(f"trees: {name} could not be fetched")
    from soe.prices import default_prices
    p = default_prices()
    p._league_at = 0  # find the new league now, not tomorrow
    p.ttl = 0
    p.index  # noqa: B018  (rebuilds with fresh prices)
    p.ttl = 3600
    done.append(f"poe.ninja: {p.league}")
    for d in done:
        log(d)
    return done


def check(pob=None, kb=None, prices=None) -> dict:
    from soe.kb.query import KB
    ctx = {"kb": kb or KB(), "pob": pob, "prices": prices}
    if prices is None:
        try:
            from soe.prices import default_prices
            ctx["prices"] = default_prices()
        except Exception:
            pass
    fp, problems = {}, []
    for name, fn in SOURCES.items():
        try:
            fp[name] = fn(ctx)
        except Exception as e:
            fp[name] = {"error": f"{type(e).__name__}: {e}"}
            problems.append(_p("error", name, f"source failed: {e}"))
    for fn in CHECKS:
        try:
            problems += fn(ctx)
        except Exception as e:
            problems.append(_p("error", fn.__name__, f"check crashed: {type(e).__name__}: {e}"))
    return {"at": time.strftime("%Y-%m-%d %H:%M"), "fingerprints": fp, "problems": problems}


def changes(old: dict | None, new: dict) -> list[str]:
    """What moved between two snapshots, one line per change."""
    if not old:
        return ["first snapshot: nothing to compare with"]
    out = []

    def walk(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                walk(a.get(k), b.get(k), path + [str(k)])
        elif a != b:
            out.append(f"{'.'.join(path)}: {json.dumps(a, default=str)[:80]} -> {json.dumps(b, default=str)[:80]}")
    walk(old.get("fingerprints"), new.get("fingerprints"), [])
    return [c for c in out if not c.startswith(("pob.built_at", "poe2db.fetched", "ninja.items"))] or ["no changes"]


def last_snapshot() -> dict | None:
    snaps = sorted(OUT.glob("snapshot-*.json")) if OUT.exists() else []
    return json.loads(snaps[-1].read_text(encoding="utf-8")) if snaps else None


def report_md(res: dict, diff_lines: list[str], refreshed: list[str] | None = None) -> str:
    errs = [p for p in res["problems"] if p["level"] == "error"]
    warns = [p for p in res["problems"] if p["level"] == "warn"]
    fp = res["fingerprints"]
    lines = [f"# Launch check {res['at']}", "",
             f"- Path of Building {fp.get('pob', {}).get('pob_version')}, tree {fp.get('pob', {}).get('tree_version')}",
             f"- poe.ninja league: {fp.get('ninja', {}).get('league')}",
             f"- {len(errs)} errors, {len(warns)} warnings", ""]
    if refreshed:
        lines += ["## Refreshed", *[f"- {x}" for x in refreshed], ""]
    for title, rows in (("Errors", errs), ("Warnings", warns)):
        if rows:
            lines += [f"## {title}", *[f"- **{p['source']}**: {p['text']}" + (f"  \n  Fix: {p['fix']}" if p["fix"] else "")
                                         for p in rows], ""]
    lines += ["## Changes since the last snapshot", *[f"- {c}" for c in diff_lines[:200]], ""]
    lines += ["Knowledge base changes (gems, uniques, passives, mods, bases) are in the patch report that "
              "`soe update` writes to data/patch-<old>-<new>.md."]
    return "\n".join(lines)


def run(refresh_first: bool = False, pob=None, save: bool = True, log=print) -> dict:
    refreshed = refresh(log) if refresh_first else None
    res = check(pob=pob)
    prev = last_snapshot()
    diff_lines = changes(prev, res)
    md = report_md(res, diff_lines, refreshed)
    if save:
        OUT.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (OUT / f"snapshot-{stamp}.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
        (OUT / f"report-{stamp}.md").write_text(md, encoding="utf-8")
        res["report_file"] = str(OUT / f"report-{stamp}.md")
    res["changes"] = diff_lines
    res["report"] = md
    return res


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(prog="soe launch")
    ap.add_argument("--refresh", action="store_true", help="refresh every data source first (launch day)")
    a = ap.parse_args(argv)
    pob = None
    try:
        from soe.engine.pob import PoB
        pob = PoB()
    except Exception as e:
        print("Path of Building did not start:", e)
    res = run(a.refresh, pob=pob)
    print(res["report"])
    return 1 if any(p["level"] == "error" for p in res["problems"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
