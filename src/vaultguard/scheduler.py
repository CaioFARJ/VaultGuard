"""Install and inspect a persistent daily systemd user timer."""

import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from .errors import VaultError

_SERVICE = "vaultguard-backup.service"
_TIMER = "vaultguard-backup.timer"
_MARK = "# Managed by VaultGuard. Local edits may be replaced.\n"


def _ctl(*args: str) -> str:
    try:
        result = subprocess.run(
            ["systemctl", "--user", *args],
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VaultError("The systemd user manager is unavailable.") from exc
    if result.returncode:
        if (
            args[0] == "show"
            and result.returncode == 4
            and (not result.stdout.strip() or "LoadState=not-found" in result.stdout)
        ):
            return ""  # An absent unit is expected on the first run.
        raise VaultError(
            f"systemctl --user {args[0]} failed. Check your user session and timer status."
        )
    return result.stdout.strip()


def _unit_dir() -> Path:
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not config.is_absolute():
        raise VaultError("Use an absolute XDG_CONFIG_HOME.")
    return config / "systemd" / "user"


def _check_unit(path: Path) -> bool:
    """Reject foreign units before updating either half of the pair."""
    existing = _ctl("show", path.name, "--property=FragmentPath", "--value")
    if existing and Path(existing) != path:
        raise VaultError(f"A different installation owns {path.name}.")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not (info.st_mode & 0o022)
    ):
        with path.open("rb") as handle:
            if handle.read(len(_MARK)) == _MARK.encode():
                return True
    raise VaultError(f"Refusing to change an unmanaged unit named {path.name}.")


def _write(path: Path, body: str, exists: bool) -> None:
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        temp = Path(stream.name)
        try:
            stream.write(_MARK + body)
            stream.flush()
            if exists:
                temp.replace(path)
            else:
                path.hardlink_to(temp)  # Never replace a newly appeared file.
        finally:
            temp.unlink(missing_ok=True)


def enable(at: str) -> None:
    """Install or update the daily schedule for the current interpreter."""
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
        raise VaultError("Use a 24-hour time in HH:MM format.")
    python = sys.executable
    if (
        not python
        or not os.path.isabs(python)
        or not python.isprintable()
        or any(c in python for c in '"\\%$')
    ):
        raise VaultError(
            "Use a Python installation path without systemd special characters."
        )

    directory = _unit_dir()
    service, timer = directory / _SERVICE, directory / _TIMER
    has_service, has_timer = _check_unit(service), _check_unit(timer)
    directory.mkdir(parents=True, exist_ok=True)
    _write(
        service,
        f"""[Unit]
Description=Back up the configured vault
StartLimitIntervalSec=12h
StartLimitBurst=3

[Service]
Type=oneshot
UMask=0077
ExecStart="{python}" -m vaultguard backup
TimeoutStartSec=3h
Restart=on-failure
RestartSec=15min
""",
        has_service,
    )
    _write(
        timer,
        f"""[Unit]
Description=Daily VaultGuard backup

[Timer]
OnCalendar=*-*-* {at}:00
AccuracySec=1min
Persistent=true

[Install]
WantedBy=timers.target
""",
        has_timer,
    )
    _ctl("daemon-reload")
    _ctl("enable", _TIMER)
    _ctl("restart", _TIMER)
    _ctl("is-enabled", "--quiet", _TIMER)
    _ctl("is-active", "--quiet", _TIMER)


def disable() -> None:
    """Stop the timer. An active backup is allowed to finish."""
    if _check_unit(_unit_dir() / _TIMER):
        _ctl("disable", "--now", _TIMER)


def status() -> str:
    """Return a read-only summary, including on systems without a user bus."""
    try:
        result = _ctl(
            "show",
            _TIMER,
            "--property=LoadState,UnitFileState,ActiveState,NextElapseUSecRealtime",
        )
    except VaultError:
        return "Schedule unavailable. Check the systemd user manager."
    if not result or "LoadState=not-found" in result:
        return "No VaultGuard timer installed."
    return result
