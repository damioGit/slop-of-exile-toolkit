"""The player's atlas tree plans (data/user/atlas.json) and the short code to share one.

A plan is {tree id: [node numbers]}. Numbers the current data does not know are dropped when a plan is opened, and
so is everything that is not connected to the tree's start: a patch can move nodes.
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import uuid
import zlib
from collections import defaultdict
from pathlib import Path

from soe.i18n import t

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "SOEATLAS1-"
MAX_PLANS = 100
MAX_CODE = 20_000
_lock = threading.RLock()


def file() -> Path:
    return Path(os.environ.get("SOE_ATLAS_FILE") or ROOT / "data" / "user" / "atlas.json")


def _read() -> list[dict]:
    try:
        plans = json.loads(file().read_text(encoding="utf-8"))["plans"]
        return [p for p in plans if isinstance(p, dict) and p.get("id")] if isinstance(plans, list) else []
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _write(plans: list[dict]) -> None:
    f = file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"plans": plans}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def connected(tree: dict, picked: set[int]) -> set[int]:
    near = defaultdict(set)
    for a, b, *_ in tree["edges"]:
        near[a].add(b)
        near[b].add(a)
    seen, todo = set(), [tree["root"]]
    while todo:
        for h in near[todo.pop()]:
            if h in picked and h not in seen and h != tree["root"]:
                seen.add(h)
                todo.append(h)
    return seen


def clean(picks, trees: list[dict]) -> tuple[dict[str, list[int]], int]:
    """(the plan as the current trees allow it, how many nodes were dropped)"""
    if not isinstance(picks, dict):
        raise ValueError(t("This is not an atlas plan.", "To nie jest plan Atlasu."))
    known = {x["id"]: x for x in trees}
    out, dropped = {}, 0
    for tid, hashes in picks.items():
        if not isinstance(hashes, list) or len(hashes) > 5000 or \
                not all(isinstance(h, int) and not isinstance(h, bool) for h in hashes):
            raise ValueError(t("This is not an atlas plan.", "To nie jest plan Atlasu."))
        want = set(hashes)
        keep = connected(known[tid], want) if tid in known else set()
        dropped += len(want - keep)
        if keep:
            out[tid] = sorted(keep)
    return out, dropped


def encode(picks: dict) -> str:
    raw = json.dumps(picks, separators=(",", ":"), sort_keys=True).encode()
    return PREFIX + base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")


def decode(code: str, trees: list[dict]) -> dict:
    bad = ValueError(t("This is not an atlas plan code.", "To nie jest kod planu Atlasu."))
    code = re.sub(r"\s+", "", code or "")
    if not code.startswith(PREFIX) or len(code) > MAX_CODE:
        raise bad
    body = code[len(PREFIX):]
    try:
        z = zlib.decompressobj()
        raw = z.decompress(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)), 500_000)
        if z.unconsumed_tail:
            raise bad
        picks = json.loads(raw)
    except (ValueError, zlib.error):
        raise bad from None
    picks, dropped = clean(picks, trees)
    return {"picks": picks, "dropped": dropped}


def plans(trees: list[dict]) -> list[dict]:
    out = []
    with _lock:
        saved = _read()
    for p in saved:
        try:
            picks, dropped = clean(p.get("picks"), trees)
        except ValueError:
            continue
        out.append({"id": p["id"], "name": str(p.get("name") or "?"), "picks": picks, "dropped": dropped})
    return out


def save(plan: dict, trees: list[dict]) -> list[dict]:
    picks, _ = clean(plan.get("picks"), trees)
    name = re.sub(r"\s+", " ", str(plan.get("name") or "")).strip()[:60] or t("My atlas", "Mój Atlas")
    rec = {"id": str(plan.get("id") or uuid.uuid4().hex[:8])[:40], "name": name, "picks": picks, "updated": time.time()}
    with _lock:
        ps = _read()
        at = next((i for i, p in enumerate(ps) if p["id"] == rec["id"]), None)
        if at is not None:
            ps[at] = rec
        elif len(ps) >= MAX_PLANS:
            raise ValueError(t("Too many plans: delete one first.", "Za dużo planów: najpierw któryś usuń."))
        else:
            ps.append(rec)
        _write(ps)
    return plans(trees)


def delete(pid: str, trees: list[dict]) -> list[dict]:
    with _lock:
        _write([p for p in _read() if p["id"] != pid])
    return plans(trees)
