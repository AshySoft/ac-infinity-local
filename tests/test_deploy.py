from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "deploy" / "install.sh"
SOURCE = Path(__file__).parent.parent / "custom_components" / "ac_infinity_local"


def shim(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


class Machine:
    def __init__(self, home: Path, source: Path) -> None:
        self.home = home
        self.source = source
        self.config = home / "apps" / "home-assistant" / "config"
        self.calls = home / "calls.log"
        self.config.mkdir(parents=True)
        (self.config / "configuration.yaml").write_text("homeassistant:\n")
        (self.config / "home-assistant.log").write_text("log\n")
        bin_dir = home / "bin"
        shim(bin_dir / "sudo", '[ "$1" = -n ] && shift\nexec "$@"\n')
        shim(
            bin_dir / "systemctl",
            f'echo "systemctl $*" >> {self.calls}\n[ "$1" = is-active ] && exit 3\nexit 0\n',
        )
        shim(bin_dir / "date", '[ "$1" = "+%M" ] && echo 30 || exec /usr/bin/date "$@"\n')
        self.bin = bin_dir
        self.set_check(ok=True)

    def set_check(self, *, ok: bool) -> None:
        hass = self.home / "apps" / "home-assistant" / "venv" / "bin" / "hass"
        shim(hass, 'echo "Failed config"; exit 1\n' if not ok else "echo ok\n")

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin"}
        return subprocess.run(
            ["bash", str(SCRIPT), str(self.source), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls_made(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def installed(self) -> Path:
        return self.config / "custom_components" / "ac_infinity_local"


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    source = tmp_path / "source"
    shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns("__pycache__"))
    return Machine(tmp_path / "home", source)


@pytest.mark.skipif(not shutil.which("rsync"), reason="rsync is not installed")
class TestInstall:
    def test_the_rehearsal_changes_nothing_and_stops_nothing(self, machine: Machine) -> None:
        done = machine.run("rehearse")
        assert done.returncode == 0, done.stdout + done.stderr
        assert "check_config ok" in done.stdout
        assert not machine.installed().exists()
        assert machine.calls_made() == []

    def test_the_install_stops_copies_checks_and_starts_home_assistant(
        self, machine: Machine
    ) -> None:
        done = machine.run()
        assert done.returncode == 0, done.stdout + done.stderr
        assert (machine.installed() / "manifest.json").exists()
        assert (machine.installed() / "hub.py").read_text() == (
            machine.source / "hub.py"
        ).read_text()
        calls = [call for call in machine.calls_made() if "home-assistant" in call]
        assert calls == [
            "systemctl stop home-assistant.service",
            "systemctl start home-assistant.service",
        ]
        assert "ok=1" in done.stdout

    def test_a_second_install_replaces_the_first_and_drops_removed_files(
        self, machine: Machine
    ) -> None:
        machine.run()
        (machine.installed() / "stale.py").write_text("old\n")
        done = machine.run()
        assert done.returncode == 0
        assert not (machine.installed() / "stale.py").exists()

    def test_a_failed_check_puts_the_previous_state_back_and_still_starts(
        self, machine: Machine
    ) -> None:
        machine.run()
        (machine.installed() / "marker.txt").write_text("previous\n")
        machine.set_check(ok=False)
        (machine.source / "hub.py").write_text("broken\n")
        done = machine.run()
        assert done.returncode == 1
        assert "RESTORING" in done.stdout
        assert (machine.installed() / "marker.txt").read_text() == "previous\n"
        assert (machine.installed() / "hub.py").read_text() != "broken\n"
        assert machine.calls_made()[-1] == "systemctl start home-assistant.service"

    def test_a_failed_first_install_leaves_no_trace(self, machine: Machine) -> None:
        machine.set_check(ok=False)
        done = machine.run()
        assert done.returncode == 1
        assert not machine.installed().exists()
        assert (machine.config / "configuration.yaml").read_text() == "homeassistant:\n"

    def test_no_copy_is_left_behind(self, machine: Machine) -> None:
        machine.run()
        machine.run("rehearse")
        scratch = machine.home / "temp" / "opencode"
        assert list(scratch.iterdir()) == []
