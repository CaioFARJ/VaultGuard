"""Version 1 snapshot format and safe restore for Linux vaults."""

import ctypes
import hashlib
import json
import os
import stat
import tempfile
import zipfile
import zlib
from contextlib import nullcontext
from pathlib import Path

from .errors import VaultError

MAX_ENTRIES = 100_000
MAX_BYTES = 16 * 1024**3
MAX_MANIFEST = 16 * 1024**2
EXCLUDE = {".trash", ".stfolder", ".stversions", ".stignore", ".git"}
CREDENTIALS = {
    ".env",
    "credentials.json",
    "obsidian-oauth.json",
    "rclone.conf",
    "drive.conf",
    "id_ed25519",
    "id_rsa",
    ".netrc",
}


def _ignored(name):
    return name in EXCLUDE or (
        name.startswith((".syncthing.", "~syncthing~")) and name.endswith(".tmp")
    )


def _validate(path):
    # Reject lone surrogates before the Linux filesystem codec sees them.
    path.encode("utf-8")
    parts = path.split("/")
    if (
        len(parts) > 128
        or parts[0].endswith(":")
        or "\\" in path
        or any(ord(c) < 32 for c in path)
        or any(p in {"", ".", ".."} or _ignored(p) for p in parts)
    ):
        raise VaultError("Unsupported or unsafe vault path.")
    name = parts[-1].lower()
    if (
        name in CREDENTIALS
        or name.startswith(("client_secret_", ".env."))
        or name.endswith((".pem", ".p12", ".pfx", ".key"))
    ):
        raise VaultError("Move credentials or key files out of the vault.")


def _signature(info):
    return (
        info.st_mode,
        info.st_dev,
        info.st_ino,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_size,
    )


def _inventory(source):
    """Inspect a tree through directory descriptors without following links."""

    def fail(exc):
        raise exc

    entries = {}
    total = 0
    for folder, dirs, files, fd in os.fwalk(source, onerror=fail):
        dirs[:] = [d for d in dirs if not _ignored(d)]
        prefix = Path(folder).relative_to(source)
        for name in dirs + files:
            if _ignored(name):
                continue
            path = str(prefix / name)
            _validate(path)
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
            elif not stat.S_ISDIR(info.st_mode):
                raise VaultError("Vault contains a link or a special file.")
            entries[path] = _signature(info)
            if len(entries) > MAX_ENTRIES or total > MAX_BYTES:
                raise VaultError("Vault exceeds the snapshot size or entry limit.")
    if ".obsidian" not in entries or not stat.S_ISDIR(entries[".obsidian"][0]):
        raise VaultError("Select a vault with an .obsidian directory.")
    if not any(
        stat.S_ISREG(s[0]) and not p.startswith(".obsidian/")
        for p, s in entries.items()
    ):
        raise VaultError("Vault has no files outside its settings directory.")
    return entries


def _open_file(source, path, expected):
    """Pin each ancestor to prevent a directory swap from redirecting a read."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(source, flags)
    try:
        *folders, name = path.split("/")
        for folder in folders:
            child = os.open(folder, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)
    if _signature(os.fstat(fd)) != expected:
        os.close(fd)
        raise VaultError("Vault changed during backup. Retry when edits have settled.")
    return os.fdopen(fd, "rb")


def _copy(reader, writer, size):
    digest = hashlib.sha256()
    while chunk := reader.read(1024 * 1024):
        size -= len(chunk)
        if size < 0:
            raise VaultError("File grew during backup or exceeds its declared size.")
        digest.update(chunk)
        if writer is not None:
            writer.write(chunk)
    if size:
        raise VaultError("Incomplete file in vault or snapshot.")
    return digest.hexdigest()


def _write(source, output, level, entries):
    method = zipfile.ZIP_DEFLATED if level else zipfile.ZIP_STORED
    hashes = {}
    dirs = []
    with zipfile.ZipFile(output, "w", method, compresslevel=level) as z:
        for path, signature in sorted(entries.items()):
            if stat.S_ISDIR(signature[0]):
                dirs.append(path)
                continue
            size = signature[-1]
            with (
                _open_file(source, path, signature) as reader,
                z.open("vault/" + path, "w", force_zip64=size >= 2**30) as writer,
            ):
                hashes[path] = _copy(reader, writer, size)
        manifest = {"format": 1, "files": hashes, "directories": dirs}
        data = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode()
        if len(data) > MAX_MANIFEST:
            raise VaultError("Snapshot manifest exceeds the size limit.")
        z.writestr("manifest.json", data)
    if entries != _inventory(source):
        raise VaultError("Vault changed during backup. Retry when edits have settled.")


def pack(source: Path, output: Path, level: int = 6) -> int:
    """Create a verified ZIP at a fresh path outside the source. Return file count."""
    if not 0 <= level <= 9:
        raise VaultError("Compression level must be between 0 and 9.")
    try:
        if source.is_symlink() or output.resolve().is_relative_to(source.resolve()):
            raise VaultError(
                "Use a real vault directory and a separate archive location."
            )
        entries = _inventory(source)
        stream = _create(output)
        try:
            with stream:
                _write(source, stream, level, entries)
            return check(output)
        except BaseException:
            output.unlink(missing_ok=True)
            raise
    except (OSError, ValueError, zipfile.LargeZipFile) as exc:
        raise VaultError(
            "Cannot create snapshot. Check paths, permissions and free space."
        ) from exc


def _unique_keys(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise VaultError("Duplicate manifest keys.")
    return values


def _index(z):
    seen = set()
    total = 0
    if len(z.infolist()) > MAX_ENTRIES + 1:
        raise VaultError("Too many archive members.")
    for item in z.infolist():
        name = item.filename
        if (
            item.orig_filename != name
            or name in seen
            or item.flag_bits & 1
            or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
        ):
            raise VaultError("Duplicate or unsupported archive member.")
        seen.add(name)
        if name == "manifest.json":
            if item.file_size > MAX_MANIFEST:
                raise VaultError("Manifest too large.")
        else:
            total += item.file_size
            if total > MAX_BYTES:
                raise VaultError("Uncompressed snapshot exceeds the size limit.")
    manifest = json.loads(
        z.read("manifest.json").decode("utf-8"), object_pairs_hook=_unique_keys
    )
    if not isinstance(manifest, dict) or manifest.get("format") != 1:
        raise VaultError("Unsupported snapshot format.")
    files, dirs = manifest["files"], manifest["directories"]
    if (
        not isinstance(files, dict)
        or not isinstance(dirs, list)
        or len(files) + len(dirs) > MAX_ENTRIES
        or not all(isinstance(d, str) for d in dirs)
        or ".obsidian" not in dirs
        or not any(not f.startswith(".obsidian/") for f in files)
        or set(dirs).intersection(files)
        or len(set(dirs)) != len(dirs)
        or seen != {"manifest.json"} | {"vault/" + f for f in files}
    ):
        raise VaultError("Invalid or incomplete snapshot inventory.")
    directories = set(dirs)
    for path in [*files, *dirs]:
        _validate(path)
        if "/" in path and path.rsplit("/", 1)[0] not in directories:
            raise VaultError("Missing parent directory in snapshot.")
    return files, sorted(dirs)


def _create(path):
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    return os.fdopen(os.open(path, flags, 0o600), "wb")


def _read(archive, stage=None):
    if archive.is_symlink() or not archive.is_file():
        raise VaultError("Expected a regular snapshot file.")
    try:
        with zipfile.ZipFile(archive) as z:
            files, dirs = _index(z)
            if stage:
                for directory in dirs:
                    (stage / directory).mkdir(mode=0o700)
            for path, expected in files.items():
                item = z.getinfo("vault/" + path)
                output = _create(stage / path) if stage else nullcontext()
                with output as writer, z.open(item) as reader:
                    if _copy(reader, writer, item.file_size) != expected:
                        raise VaultError("Snapshot failed SHA-256 verification.")
            return len(files)
    except (
        OSError,
        ValueError,
        KeyError,
        EOFError,
        RecursionError,
        NotImplementedError,
        zipfile.BadZipFile,
        zlib.error,
    ) as exc:
        raise VaultError(
            "Cannot read or restore this snapshot. Check integrity and free space."
        ) from exc


def check(archive: Path) -> int:
    """Validate the inventory and every payload digest without restoring files."""
    return _read(archive)


def _publish(staged, destination):
    # os.rename can silently replace an empty directory created during verification.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise VaultError("Atomic restore requires Linux renameat2 support.")
    at_fdcwd, no_replace = -100, 1
    if rename(
        at_fdcwd, os.fsencode(staged), at_fdcwd, os.fsencode(destination), no_replace
    ):
        raise VaultError(
            "Cannot publish restore. Choose a new path on a supported filesystem."
        )


def unpack(archive: Path, target: Path) -> int:
    """Restore verified files into a new directory under an existing parent."""
    if target.exists() or target.is_symlink():
        raise VaultError("Restore destination exists. Choose a new directory.")
    try:
        if target.parent.resolve() != target.parent.absolute():
            raise VaultError(
                "Avoid symbolic links and parent references in the destination."
            )
        with tempfile.TemporaryDirectory(
            dir=target.parent, prefix=".vaultguard-"
        ) as tmp:
            staged = Path(tmp) / "vault"
            staged.mkdir(mode=0o700)
            count = _read(archive, staged)
            _publish(staged, target)
            return count
    except OSError as exc:
        raise VaultError(
            "Check that the restore parent exists and is writable."
        ) from exc
