"""Exercise scheduling without touching a real user manager."""

import os
import shutil
import subprocess

import pytest

from vaultguard import scheduler
from vaultguard.errors import VaultError


@pytest.fixture
def manager(tmp_path, monkeypatch):
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    calls = []

    def control(*args):
        calls.append(args)
        return ""

    monkeypatch.setattr(scheduler, "_ctl", control)
    return config / "systemd/user", calls


def test_daily_timer_and_update(manager, monkeypatch):
    directory, calls = manager
    monkeypatch.setattr(scheduler.sys, "executable", "/opt/Notes Tools/bin/python")
    scheduler.enable("22:00")
    service = (directory / "vaultguard-backup.service").read_text()
    timer = directory / "vaultguard-backup.timer"
    assert 'ExecStart="/opt/Notes Tools/bin/python" -m vaultguard backup' in service
    assert "Restart=on-failure" in service and "StartLimitBurst=3" in service
    assert "Persistent=true" in timer.read_text()
    assert "OnCalendar=*-*-* 22:00:00" in timer.read_text()
    assert timer.stat().st_mode & 0o777 == 0o600
    scheduler.enable("04:15")
    assert "04:15:00" in timer.read_text()
    assert ("daemon-reload",) in calls
    assert ("restart", timer.name) in calls
    scheduler.disable()
    assert ("disable", "--now", timer.name) in calls
    assert timer.exists()


@pytest.mark.parametrize(
    "value", ["9:30", "24:00", "07:60", "11:00\nUnit=other", "09:01\n"]
)
def test_time_validation(manager, value):
    with pytest.raises(VaultError):
        scheduler.enable(value)
    assert not manager[0].exists()


@pytest.mark.parametrize(
    "executable", ["python", "/tmp/%u", "/tmp/$HOME", '/tmp/x"\nExecStart=bad']
)
def test_unsafe_interpreter_rejected(manager, monkeypatch, executable):
    monkeypatch.setattr(scheduler.sys, "executable", executable)
    with pytest.raises(VaultError):
        scheduler.enable("22:00")
    assert not manager[0].exists()


@pytest.mark.parametrize("kind", ["regular", "symlink", "hardlink"])
def test_foreign_timer_left_alone(manager, tmp_path, kind):
    directory, calls = manager
    directory.mkdir(parents=True)
    timer = directory / "vaultguard-backup.timer"
    foreign = tmp_path / "other"
    foreign.write_text("user configuration")
    if kind == "symlink":
        timer.symlink_to(foreign)
    elif kind == "hardlink":
        timer.hardlink_to(foreign)
    else:
        timer.write_text("user configuration")
    with pytest.raises(VaultError):
        scheduler.enable("22:00")
    with pytest.raises(VaultError):
        scheduler.disable()
    assert timer.read_text() == "user configuration"
    assert not (directory / "vaultguard-backup.service").exists()
    assert all(call[0] == "show" for call in calls)


def test_missing_manager(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    assert "unavailable" in scheduler.status()
    with pytest.raises(VaultError):
        scheduler.enable("22:00")
    assert not list(tmp_path.iterdir())


def test_foreign_loaded_unit(manager, monkeypatch):
    monkeypatch.setattr(
        scheduler, "_ctl", lambda *args: "/etc/systemd/user/unrelated.service"
    )
    with pytest.raises(VaultError):
        scheduler.enable("22:00")
    assert not manager[0].exists()


def test_status_from_systemd(monkeypatch):
    def fake_run(command, **kwargs):
        assert command[:2] == ["systemctl", "--user"]
        return subprocess.CompletedProcess(
            command, 0, "UnitFileState=enabled\nActiveState=active\n"
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert "active" in scheduler.status()


@pytest.mark.skipif(
    not shutil.which("systemd-analyze"), reason="systemd tools not installed"
)
def test_unit_syntax(manager, tmp_path):
    scheduler.enable("22:00")
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    result = subprocess.run(
        [
            "systemd-analyze",
            "--user",
            "--man=no",
            "verify",
            *sorted(manager[0].iterdir()),
        ],
        env={**os.environ, "XDG_RUNTIME_DIR": str(runtime)},
        capture_output=True,
        check=False,
        text=True,
    )
    assert result.returncode == 0, result.stderr
