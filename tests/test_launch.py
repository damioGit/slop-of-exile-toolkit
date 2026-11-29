from soe.pipeline import launch as L


def test_changes_between_snapshots():
    old = {"fingerprints": {"pob": {"pob_version": "v0.23.1", "counts": {"uniques": 300}, "built_at": "a"},
                            "campaign": {"acts": [1, 2, 3, 4]}}}
    new = {"fingerprints": {"pob": {"pob_version": "v1.0.0", "counts": {"uniques": 350}, "built_at": "b"},
                            "campaign": {"acts": [1, 2, 3, 4]}}}
    ch = L.changes(old, new)
    assert any(c.startswith("pob.pob_version") for c in ch) and any("uniques" in c for c in ch)
    assert not any("built_at" in c for c in ch)  # noise is left out
    assert L.changes(None, new) == ["first snapshot: nothing to compare with"]
    assert L.changes(new, new) == ["no changes"]


def test_check_runs_every_source_and_check(kb_path, monkeypatch):
    from soe.kb.query import KB

    # keep the network out: trade stats and poe.ninja are covered by their own tests
    monkeypatch.setitem(L.SOURCES, "trade", lambda ctx: {"stats": 0})
    monkeypatch.setitem(L.SOURCES, "ninja", lambda ctx: {"league": "Test League"})
    monkeypatch.setattr(L, "CHECKS", [c for c in L.CHECKS if c not in (L.chk_ninja, L.chk_stat_lines, L.chk_campaign)])
    res = L.check(kb=KB(kb_path), prices=None)
    fp = res["fingerprints"]
    assert fp["pob"]["counts"]["uniques"] > 0 and fp["instill"]["recipes"] > 500 and fp["campaign"]["steps"] > 300
    assert all(p["level"] in ("error", "warn") and p["source"] for p in res["problems"])
    assert not [p for p in res["problems"] if p["source"] == "instill" and p["level"] == "error"]
    md = L.report_md(res, ["no changes"])
    assert md.startswith("# Launch check") and "Changes since the last snapshot" in md
