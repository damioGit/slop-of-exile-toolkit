"""Every page's script must parse: one syntax error leaves the whole page blank."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "soe" / "web" / "static"
PAGES = sorted(STATIC.glob("*.html"))


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("page", PAGES, ids=[p.name for p in PAGES])
def test_page_script_parses(tmp_path, page):
    html = page.read_text(encoding="utf-8")
    blocks = re.findall(r"<script>(.*?)</script>", html, re.S)  # inline scripts only (no src=)
    assert blocks, "no inline script"
    for i, js in enumerate(blocks):
        f = tmp_path / f"page{i}.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, f"script {i}: " + r.stderr[-800:]
