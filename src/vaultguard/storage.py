"""Single-writer snapshot storage for Linux filesystems and named rclone remotes."""

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .errors import VaultError

SNAPSHOT = re.compile(r"vg-[0-9]{8}T[0-9]{12}Z-[a-f0-9]{64}\.zip(?:\.gpg)?")
_REMOTE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


def _validate(name: str) -> None:
    if not SNAPSHOT.fullmatch(name):
        raise VaultError("Invalid VaultGuard snapshot name.")


def _regular(path: Path) -> None:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise VaultError("Snapshot must be a regular file, not a link or device.")


@contextmanager
def _local_io() -> Iterator[None]:
    """Keep sensitive paths and arguments out of diagnostics."""
    try:
        yield
    except FileExistsError:
        raise VaultError("Refusing to overwrite an existing file.") from None
    except OSError:
        raise VaultError(
            "Local storage error. Check paths, permissions and free space."
        ) from None


@contextmanager
def _publish(output: Path) -> Iterator[Path]:
    """Publish a complete private file only if the destination is still free."""
    with _local_io():
        if os.path.lexists(output):
            raise VaultError("Refusing to overwrite an existing file.")
        with tempfile.TemporaryDirectory(dir=output.absolute().parent) as temporary:
            stage = Path(temporary) / "snapshot"
            yield stage
            _regular(stage)
            stage.chmod(0o600)
            with stage.open("rb") as f:
                os.fsync(f.fileno())
            os.link(stage, output)
            # Persist the directory entry before retention can retire an old copy.
            parent = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)


def _copy(source: Path, output: Path) -> None:
    with _publish(output) as stage:
        _regular(source)
        with (
            open(
                source, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)
            ) as src,
            stage.open("xb") as dst,
        ):
            shutil.copyfileobj(src, dst, 1024 * 1024)


class LocalStore:
    """Publish snapshots without replacing existing directory entries."""

    def __init__(self, root: Path):
        if not root.is_absolute() or root == Path(root.anchor) or ".." in root.parts:
            raise VaultError("Choose a dedicated absolute backup directory.")
        self.root = root
        self._check_path()

    def _check_path(self) -> None:
        with _local_io():
            if any(p.is_symlink() for p in (self.root, *self.root.parents)):
                raise VaultError(
                    "The backup directory must not contain symbolic links."
                )

    def probe(self) -> None:
        self._check_path()
        if not self.root.is_dir():
            raise VaultError(
                "Backup directory is absent. The first backup can create it."
            )
        self.names()

    def names(self) -> list[str]:
        self._check_path()
        with _local_io():
            if not self.root.exists():
                return []
            matches = []
            for path in self.root.iterdir():
                if SNAPSHOT.fullmatch(path.name):
                    _regular(path)
                    matches.append(path.name)
            return sorted(matches)

    def put(self, source: Path, name: str) -> None:
        _validate(name)
        self._check_path()
        with _local_io():
            self.root.mkdir(mode=0o700, exist_ok=True, parents=True)
        _copy(source, self.root / name)

    def get(self, name: str, output: Path) -> None:
        _validate(name)
        self._check_path()
        _copy(self.root / name, output)

    def delete(self, name: str) -> None:
        _validate(name)
        self._check_path()
        with _local_io():
            path = self.root / name
            _regular(path)
            path.unlink()


class RcloneStore:
    """Use one dedicated folder on a configured rclone remote."""

    def __init__(self, destination: str):
        remote, _, folder = destination.partition(":")
        folder = folder.rstrip("/")
        parts = folder.lstrip("/").split("/")
        if (
            not _REMOTE.fullmatch(remote)
            or ":" in folder
            or "\\" in folder
            or not folder.isprintable()
            or folder.startswith("//")
            or any(
                not p.strip() or p.strip() in {".", ".."} or p.startswith("-")
                for p in parts
            )
        ):
            raise VaultError(
                "Use a named rclone remote with a dedicated folder, e.g. drive:Backups."
            )
        self.destination = f"{remote}:{folder}"

    @staticmethod
    def _run(action: str, *args: str) -> bytes:
        command = [
            "rclone",
            action,
            *args,
            "--ask-password=false",
            "--retries",
            "3",
            "--contimeout",
            "30s",
            "--timeout",
            "5m",
        ]
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=18000,
                check=False,
            )
        except FileNotFoundError:
            raise VaultError("Install rclone to use a remote destination.") from None
        except (OSError, subprocess.TimeoutExpired):
            raise VaultError(
                f"Could not complete rclone {action}. Check the connection."
            ) from None
        if result.returncode:
            raise VaultError(
                f"rclone {action} failed (exit {result.returncode}). "
                "Check the remote, network, permissions and quota."
            )
        return result.stdout

    def probe(self) -> None:
        self.names()

    def names(self) -> list[str]:
        data = self._run("lsjson", self.destination)
        try:
            items = json.loads(data)
            if not isinstance(items, list):
                raise TypeError
            names = set()
            for item in items:
                name = item["Path"]
                if SNAPSHOT.fullmatch(name):
                    if name in names or item["IsDir"] is not False:
                        raise VaultError(
                            "Ambiguous snapshot names. Resolve duplicates before retrying."
                        )
                    names.add(name)
        except (ValueError, KeyError, TypeError):
            raise VaultError("Invalid directory listing from rclone.") from None
        return sorted(names)

    def _existing(self, name: str) -> str:
        _validate(name)
        if name not in self.names():
            raise VaultError("Snapshot not found on the remote.")
        return f"{self.destination}/{name}"

    def put(self, source: Path, name: str) -> None:
        _validate(name)
        with _local_io():
            _regular(source)
        self._run("mkdir", self.destination)
        if name in self.names():
            raise VaultError("Refusing to overwrite an existing remote snapshot.")
        self._run(
            "copyto",
            str(source.absolute()),
            f"{self.destination}/{name}",
            "--immutable",
        )
        self._existing(name)

    def get(self, name: str, output: Path) -> None:
        remote = self._existing(name)
        with _publish(output) as stage:
            self._run("copyto", remote, str(stage), "--immutable")

    def delete(self, name: str) -> None:
        self._run("deletefile", self._existing(name), "--drive-use-trash=true")


def make_store(destination: str) -> LocalStore | RcloneStore:
    """Only absolute local paths and configured remote names are valid."""
    if (
        not isinstance(destination, str)
        or not destination
        or not destination.isprintable()
    ):
        raise VaultError("Missing or invalid backup destination.")
    if destination.startswith("/"):
        return LocalStore(Path(destination))
    return RcloneStore(destination)
