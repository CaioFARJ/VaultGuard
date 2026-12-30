"""A single-writer backup transaction and a profile-independent recovery path."""

import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import archive
from .errors import VaultError
from .storage import SNAPSHOT, LocalStore, make_store


def _location(variable, fallback):
    base = Path(os.getenv(variable) or Path.home() / fallback)
    if not base.is_absolute():
        raise VaultError(f"{variable} must be absolute.")
    return base / "vaultguard"


def config_dir():
    return _location("XDG_CONFIG_HOME", ".config")


def state_dir():
    return _location("XDG_STATE_HOME", ".local/state")


def _private(directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.is_symlink() or directory.stat().st_uid != os.getuid():
        raise VaultError("Use a private, user-owned configuration and state directory.")
    directory.chmod(0o700)


@contextmanager
def lock():
    directory = state_dir()
    _private(directory)
    fd = os.open(directory / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+"):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise VaultError("Another VaultGuard operation is in progress.") from None
        yield


def _write_json(path, value, replace=True):
    _private(path.parent)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        temporary = Path(staging) / "new"
        with temporary.open("x", encoding="utf-8") as stream:
            temporary.chmod(0o600)
            json.dump(value, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            temporary.replace(path)
        else:
            try:
                os.link(temporary, path)
            except FileExistsError:
                raise VaultError(
                    "Profile exists. Use init --replace to change it."
                ) from None


def _read_json(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4 * 1024**2:
        raise VaultError("Missing or invalid local data. Run init for a new profile.")
    try:
        return json.loads(path.read_bytes())
    except (ValueError, RecursionError) as exc:
        raise VaultError("Invalid JSON in the local profile or history.") from exc


@dataclass(frozen=True)
class Profile:
    vault: str
    dest: str
    keep: int = 30
    level: int = 6
    recipient: str | None = None

    def validate(self):
        if not isinstance(self.vault, str) or not isinstance(self.dest, str):
            raise VaultError("Missing source or storage destination.")
        source = Path(self.vault)
        if (
            not source.is_absolute()
            or source.resolve() != source
            or not (source / ".obsidian").is_dir()
            or (source / ".obsidian").is_symlink()
        ):
            raise VaultError(
                "Select an existing Linux vault with a real .obsidian directory."
            )
        if type(self.keep) is not int or not 1 <= self.keep <= 10000:
            raise VaultError("Keep between 1 and 10000 verified snapshots.")
        if type(self.level) is not int or not 0 <= self.level <= 9:
            raise VaultError("Choose compression from 0 to 9.")
        if self.recipient is not None and (
            not isinstance(self.recipient, str)
            or not re.fullmatch("[0-9a-fA-F]{40}", self.recipient)
        ):
            raise VaultError("Supply a full 40-digit OpenPGP v4 fingerprint.")
        store = make_store(self.dest)
        paths = [state_dir(), config_dir()]
        if isinstance(store, LocalStore):
            paths.append(store.root)
        if any(
            p.resolve().is_relative_to(source) or source.is_relative_to(p.resolve())
            for p in paths
        ):
            raise VaultError(
                "Keep the vault, local destination and profile directories separate."
            )

    def save(self, replace=False, allow_plaintext=False):
        self.validate()
        path = config_dir() / "config.json"
        if (
            replace
            and self.recipient is None
            and not allow_plaintext
            and path.exists()
            and Profile.load().recipient is not None
        ):
            raise VaultError(
                "Profile uses encryption. Repeat --recipient or explicitly use --allow-plaintext."
            )
        _write_json(path, asdict(self), replace)

    @classmethod
    def load(cls):
        try:
            return cls(**_read_json(config_dir() / "config.json"))
        except TypeError as exc:
            raise VaultError(
                "Invalid profile. Check the configuration fields."
            ) from exc

    @property
    def history(self):
        # A changed source or destination must not inherit another pair's delete rights.
        identity = json.dumps([self.vault, self.dest]).encode()
        return state_dir() / (hashlib.sha256(identity).hexdigest() + ".json")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024**2):
            digest.update(block)
    return digest.hexdigest()


def _gpg(*args):
    try:
        subprocess.run(
            [
                "gpg",
                "--no-options",
                "--batch",
                "--no-tty",
                "--no-auto-key-retrieve",
                *args,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=3600,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VaultError(
            "GnuPG failed. Check the key, its validity and the local agent."
        ) from exc


def doctor(profile):
    profile.validate()
    if profile.recipient:
        _gpg("--list-keys", profile.recipient)
    make_store(profile.dest).probe()


def _history(path):
    if not os.path.lexists(path):
        return []
    names = _read_json(path)
    if (
        not isinstance(names, list)
        or not all(isinstance(n, str) and SNAPSHOT.fullmatch(n) for n in names)
        or sorted(set(names)) != names
    ):
        raise VaultError("Invalid retention history. No snapshots removed.")
    return names


def _verify_copy(store, name, output):
    store.get(name, output)
    if sha256(output) != name.split("-")[2].split(".")[0]:
        raise VaultError("Snapshot SHA-256 mismatch. Check storage and retry.")


def backup(profile):
    """Rotate only snapshots this profile successfully wrote and read back."""
    profile.validate()
    store = make_store(profile.dest)
    history = _history(profile.history)
    with tempfile.TemporaryDirectory(dir=state_dir()) as folder:
        work = Path(folder)
        plain = work / "snapshot.zip"
        count = archive.pack(Path(profile.vault), plain, profile.level)
        payload = plain
        if profile.recipient:
            payload = work / "encrypted.gpg"
            # Only the public key is needed by the scheduled writer.
            _gpg(
                "--trust-model",
                "always",
                "--recipient",
                profile.recipient,
                "--compress-algo",
                "none",
                "--output",
                str(payload),
                "--encrypt",
                str(plain),
            )
        now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        name = f"vg-{now}-{sha256(payload)}.zip" + (".gpg" if profile.recipient else "")
        if history and now <= history[-1].split("-")[1]:
            raise VaultError("Clock moved backwards. Check UTC time before retrying.")
        store.put(payload, name)
        _verify_copy(store, name, work / "readback")
    online = set(store.names())
    if name not in online:
        raise VaultError("Snapshot missing after upload. Retention stopped.")
    history = [n for n in history if n in online] + [name]
    _write_json(profile.history, history)
    for old in history[: -profile.keep]:
        store.delete(old)
    if len(history) > profile.keep:
        _write_json(profile.history, history[-profile.keep :])
    return name, count


def recover(dest, snapshot="latest", target=None):
    """Use just the destination and, when encrypted, a private key."""
    store = make_store(dest)
    if snapshot == "latest":
        names = store.names()
        if not names:
            raise VaultError("No VaultGuard snapshots found.")
        snapshot = names[-1]
    if not SNAPSHOT.fullmatch(snapshot):
        raise VaultError("Select an exact snapshot name from list.")
    if (
        target is not None
        and isinstance(store, LocalStore)
        and target.resolve().is_relative_to(store.root.resolve())
    ):
        raise VaultError("Restore outside the backup directory.")
    with tempfile.TemporaryDirectory(dir=state_dir()) as folder:
        payload = Path(folder) / "download"
        _verify_copy(store, snapshot, payload)
        plain = payload
        if snapshot.endswith(".gpg"):
            plain = Path(folder) / "plain.zip"
            _gpg(
                "--max-output",
                str(18 * 1024**3),
                "--output",
                str(plain),
                "--decrypt",
                str(payload),
            )
        count = (
            archive.check(plain) if target is None else archive.unpack(plain, target)
        )
    return snapshot, count
