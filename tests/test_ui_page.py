"""The review screen's own code, tested in Node (tests/ui/page.test.js); skipped where Node isn't installed."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node isn't installed")
def test_the_review_screens_code():
    here = Path(__file__).parent / "ui"
    r = subprocess.run(["node", "--test", "--test-force-exit", "page.test.js"], cwd=here, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-2000:]
