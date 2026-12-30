"""Measure recovery after deterministic transfer failures without a network."""

import csv
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from vaultguard import engine
from vaultguard.errors import VaultError
from vaultguard.storage import RcloneStore


def trial(root, percent):
    source = root / "notes"
    (source / ".obsidian").mkdir(parents=True)
    note = source / "Draft.md"
    note.write_text("first copy")
    dest = f"offline:{root}/store"
    profile = engine.Profile(str(source), dest, keep=1)
    store = RcloneStore(dest)
    original, _ = engine.backup(profile)
    note.write_text("revised copy")
    command = RcloneStore._run
    interrupted = False

    def disconnect(action, *args):
        nonlocal interrupted
        if action == "copyto" and args[0].startswith("offline:"):
            data = Path(args[0].removeprefix("offline:")).read_bytes()
            Path(args[1]).write_bytes(data[: len(data) * percent // 100])
            interrupted = True
            raise VaultError("Simulated read-back interruption.")
        return command(action, *args)

    with patch.object(RcloneStore, "_run", staticmethod(disconnect)):
        try:
            engine.backup(profile)
        except VaultError:
            if not interrupted:
                raise
        else:
            raise RuntimeError("Transfer interruption went undetected.")
    before = root / "prior"
    engine.recover(dest, original, before)
    if (before / "Draft.md").read_text() != "first copy":
        raise RuntimeError("Lost the prior verified snapshot.")

    start = perf_counter()
    new, _ = engine.backup(profile)
    after = root / "new"
    engine.recover(dest, new, after)
    duration = perf_counter() - start
    if (after / "Draft.md").read_text() != "revised copy" or original in store.names():
        raise RuntimeError("Retry or retention failed.")
    return percent, True, True, len(store.names()) - 1, f"{duration:.4f}"


def main():
    rows = csv.writer(sys.stdout, lineterminator="\n")
    rows.writerow(
        [
            "cut_percent",
            "prior_recovered",
            "retry_recovered",
            "untracked_objects",
            "retry_and_restore_seconds",
        ]
    )
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("RCLONE_")}
    with (
        TemporaryDirectory() as directory,
        patch.dict(os.environ, clean_env, clear=True),
    ):
        root = Path(directory)
        config = root / "temporary.conf"
        config.write_text("[offline]\ntype = local\n")
        os.environ["RCLONE_CONFIG"] = str(config)
        os.environ["XDG_STATE_HOME"] = str(root / "state")
        os.environ["XDG_CONFIG_HOME"] = str(root / "config")
        with engine.lock():
            for percent in (0, 25, 50, 75, 99):
                rows.writerow(trial(root / str(percent), percent))


if __name__ == "__main__":
    main()
