from __future__ import annotations

import shutil
import stat
import subprocess
from pathlib import Path

import pytest

NETWORK = Path(__file__).parent.parent / "network"
UNSHARE = ["unshare", "--user", "--map-root-user", "--mount"]
SESSION = """
set -e
mount -t tmpfs tmpfs /etc
mkdir -p /etc/systemd/system
PATH={shims}:$PATH bash {network}/install.sh > /dev/null
passphrase=$(grep '^wpa_passphrase=' /etc/ac-infinity-local/hostapd.conf)
PATH={shims}:$PATH bash {network}/install.sh > /dev/null
after=$(grep '^wpa_passphrase=' /etc/ac-infinity-local/hostapd.conf)
if [ "$after" = "$passphrase" ]; then echo "again same"; fi
echo "passphrase $passphrase"
stat -c 'mode %a %n' /etc/ac-infinity-local /etc/ac-infinity-local/* /etc/systemd/system/*
"""


def available() -> bool:
    if not all(shutil.which(tool) for tool in ("unshare", "bash", "openssl", "install", "stat")):
        return False
    return subprocess.run([*UNSHARE, "true"], capture_output=True).returncode == 0


@pytest.fixture
def session(tmp_path: Path) -> dict[str, list[str]]:
    shims = tmp_path / "bin"
    shims.mkdir()
    calls = tmp_path / "calls.log"
    for tool in ("pacman", "systemctl"):
        shim = shims / tool
        shim.write_text(f'#!/bin/sh\necho {tool} "$@" >> {calls}\n')
        shim.chmod(shim.stat().st_mode | stat.S_IEXEC)
    script = SESSION.format(shims=shims, network=NETWORK)
    done = subprocess.run(
        [*UNSHARE, "bash", "-c", script], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return {"output": done.stdout.splitlines(), "calls": calls.read_text().splitlines()}


@pytest.mark.skipif(not available(), reason="user and mount namespaces are not available")
class TestInstall:
    def test_the_packages_are_installed_and_systemd_reloaded(
        self, session: dict[str, list[str]]
    ) -> None:
        assert session["calls"].count("pacman -S --needed --noconfirm hostapd dnsmasq") == 2
        assert session["calls"].count("systemctl daemon-reload") == 2

    def test_the_configuration_is_private_to_root(self, session: dict[str, list[str]]) -> None:
        parsed = [line.split(" ", 2) for line in session["output"] if line.startswith("mode")]
        modes = {path: mode for _, mode, path in parsed}
        assert modes["/etc/ac-infinity-local"] == "700"
        assert modes["/etc/ac-infinity-local/hostapd.conf"] == "600"

    def test_the_passphrase_is_made_once_and_kept_on_a_second_install(
        self, session: dict[str, list[str]]
    ) -> None:
        assert "again same" in session["output"]
        line = next(line for line in session["output"] if line.startswith("passphrase"))
        passphrase = line.split("=", 1)[1]
        assert len(passphrase) == 32
        assert int(passphrase, 16) >= 0

    def test_the_four_units_and_the_three_configuration_files_are_installed(
        self, session: dict[str, list[str]]
    ) -> None:
        installed = [line.split()[-1] for line in session["output"] if line.startswith("mode")]
        units = sorted(path for path in installed if path.endswith(".service"))
        assert units == [
            "/etc/systemd/system/ac-infinity-local-ap.service",
            "/etc/systemd/system/ac-infinity-local-dhcp.service",
            "/etc/systemd/system/ac-infinity-local-driver.service",
            "/etc/systemd/system/ac-infinity-local-firewall.service",
        ]
        assert "/etc/ac-infinity-local/ac-infinity-local.nft" in installed
        assert "/etc/ac-infinity-local/dnsmasq.conf" in installed
        assert "/etc/ac-infinity-local/hostapd.conf" in installed
