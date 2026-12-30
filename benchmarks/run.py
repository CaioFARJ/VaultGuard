"""Print one CSV row per offline snapshot, restore or corruption trial."""

import csv
import json
import random
import shutil
import struct
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from vaultguard.archive import pack, unpack
from vaultguard.errors import VaultError

SIZES = (100, 1_000, 10_000)
LEVELS = (0, 6, 9)
FIELDS = (
    "experiment",
    "notes",
    "level",
    "trial",
    "files",
    "payload_bytes",
    "zip_bytes",
    "pack_seconds",
    "restore_seconds",
    "exact_match",
    "damaged_byte",
    "rejected",
    "residue",
)


def populate(root, count):
    (root / ".obsidian").mkdir(parents=True)
    (root / ".obsidian" / "app.json").write_text(json.dumps({"spellcheck": True}))
    (root / "Empty").mkdir()
    (root / "sample.bin").write_bytes(random.Random(42).randbytes(128 * 1024))
    for i in range(count):
        folder = root / f"Topic-{i % 10}"
        folder.mkdir(exist_ok=True)
        body = (
            f"# Reading {i}\n\n"
            f"Related to [[Note-{(i + 1) % count}]].\n\n"
            + "Record the claim, supporting evidence and an open question.\n"
            * 16
        )
        (folder / f"Note-{i}.md").write_text(body, encoding="utf-8")


def inventory(root):
    return {p.relative_to(root): p.is_dir() for p in root.rglob("*")}


def is_exact(source, restored, paths):
    return paths == inventory(restored) and all(
        (source / path).read_bytes() == (restored / path).read_bytes()
        for path, directory in paths.items()
        if not directory
    )


def round_trip(work, count, writer):
    source, snapshot, restored = (
        work / "source",
        work / "snapshot.zip",
        work / "restored",
    )
    populate(source, count)
    paths = inventory(source)
    payload = sum((source / p).stat().st_size for p, d in paths.items() if not d)
    for trial in range(1, 4):
        # Rotate the first level so each level runs first, second and third.
        for index in range(len(LEVELS)):
            level = LEVELS[(index + trial - 1) % len(LEVELS)]
            start = time.perf_counter()
            n_files = pack(source, snapshot, level)
            middle = time.perf_counter()
            n_restored = unpack(snapshot, restored)
            stop = time.perf_counter()
            exact = n_restored == n_files == count + 2 and is_exact(
                source, restored, paths
            )
            writer.writerow(
                {
                    "experiment": "roundtrip",
                    "notes": count,
                    "level": level,
                    "trial": trial,
                    "files": n_files,
                    "payload_bytes": payload,
                    "zip_bytes": snapshot.stat().st_size,
                    "pack_seconds": f"{middle - start:.6f}",
                    "restore_seconds": f"{stop - middle:.6f}",
                    "exact_match": exact,
                }
            )
            if not exact:
                raise RuntimeError("Round trip changed the vault")
            if count == SIZES[0] and level == 0 and trial == 1:
                corrupt(work, snapshot, writer)
            shutil.rmtree(restored)
            snapshot.unlink()
    shutil.rmtree(source)


def corrupt(work, snapshot, writer):
    """Flip one bit at a known payload offset in each of 12 independent copies."""
    original = snapshot.read_bytes()
    with zipfile.ZipFile(snapshot) as z:
        names = sorted(n for n in z.namelist() if n.endswith(".md"))
        members = [
            z.getinfo(n) for n in names[::10] + ["vault/sample.bin", "manifest.json"]
        ]
    for trial, member in enumerate(members, 1):
        # Local ZIP file headers store the name and extra field sizes at byte 26.
        base = member.header_offset
        name_size, extra_size = struct.unpack_from("<HH", original, base + 26)
        offset = base + 30 + name_size + extra_size + member.file_size // 2
        data = bytearray(original)
        data[offset] ^= 1
        damaged = work / "damaged.zip"
        damaged.write_bytes(data)
        with tempfile.TemporaryDirectory(dir=work) as staging:
            rejected = False
            try:
                unpack(damaged, Path(staging) / "restored")
            except VaultError:
                rejected = True
            residue = any(Path(staging).iterdir())
            writer.writerow(
                {
                    "experiment": "corruption",
                    "notes": SIZES[0],
                    "level": 0,
                    "trial": trial,
                    "damaged_byte": offset,
                    "rejected": rejected,
                    "residue": residue,
                }
            )
            if not rejected or residue:
                raise RuntimeError("Corrupt snapshot accepted or output left behind")


def main():
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    with tempfile.TemporaryDirectory() as workspace:
        for count in SIZES:
            round_trip(Path(workspace), count, writer)


if __name__ == "__main__":
    main()
