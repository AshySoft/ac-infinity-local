from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CHECK = Path(__file__).parent / "network" / "firewall_check.py"
UNSHARE = ["unshare", "--user", "--map-root-user", "--net"]


def namespaces_available() -> bool:
    if not all(shutil.which(tool) for tool in ("unshare", "nsenter", "nft", "ip")):
        return False
    return subprocess.run([*UNSHARE, "true"], capture_output=True).returncode == 0


@pytest.mark.skipif(
    not namespaces_available(), reason="user and network namespaces are not available"
)
def test_the_firewall_rules_do_what_the_design_says() -> None:
    result = subprocess.run(
        [*UNSHARE, sys.executable, "-I", str(CHECK)], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr
