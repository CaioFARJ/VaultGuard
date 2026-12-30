"""Storage contracts, including a real offline rclone round trip."""

import json
import os
import shutil
import stat
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest

from vaultguard.errors import VaultError
from vaultguard.storage import LocalStore, RcloneStore, make_store

NAME = "vg-20261230T120000123456Z-" + "a" * 64 + ".zip"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "/",
        ".",
        "/store/../source",
        "relative",
        "-flag:folder",
        "remote:",
        "remote:/",
        "remote:../other",
        "remote:dir/./files",
        "r:dir/-flag",
        "r:dir//data",
        ":local:/tmp",
        "remote,key=value:dir",
        "r:other:paths",
        "r:dir\nname",
        "r:dir\\file",
    ],
)
def test_invalid_destination(bad):
    with pytest.raises(VaultError):
        make_store(bad)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "../" + NAME,
        "/" + NAME,
        "notes.md",
        NAME + ".part",
        "--dry-run",
        NAME + "\n",
    ],
)
def test_only_snapshot_basenames(tmp_path, bad):
    for store in (LocalStore(tmp_path), RcloneStore("test:dir")):
        with patch("subprocess.run") as run:
            with pytest.raises(VaultError):
                store.get(bad, tmp_path / "out")
            with pytest.raises(VaultError):
                store.delete(bad)
            with pytest.raises(VaultError):
                store.put(tmp_path / "source", bad)
            run.assert_not_called()


def test_local_store(tmp_path):
    root = tmp_path / "backups"
    store = make_store(str(root))
    assert isinstance(store, LocalStore)
    with pytest.raises(VaultError):
        store.probe()
    assert not root.exists()
    assert store.names() == []
    source = tmp_path / "source"
    source.write_bytes(b"snapshot")
    store.put(source, NAME)
    store.put(source, NAME + ".gpg")
    store.probe()
    (root / "foreign").touch()
    assert store.names() == [NAME, NAME + ".gpg"]
    assert stat.S_IMODE((root / NAME).stat().st_mode) == 0o600
    assert root.stat().st_mode & 0o077 == 0
    source.write_bytes(b"replacement")
    with pytest.raises(VaultError):
        store.put(source, NAME)
    with pytest.raises(VaultError):
        store.get(NAME, source)
    assert source.read_bytes() == b"replacement"
    output = tmp_path / "out"
    store.get(NAME, output)
    assert output.read_bytes() == b"snapshot"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    store.delete(NAME)
    assert store.names() == [NAME + ".gpg"]
    assert (root / "foreign").exists()


def test_interrupted_local_transfer_never_publishes_partial_file(tmp_path):
    store = LocalStore(tmp_path / "store")
    source = tmp_path / "source"
    source.touch()
    with (
        patch("shutil.copyfileobj", side_effect=OSError("out of space")),
        pytest.raises(VaultError),
    ):
        store.put(source, NAME)
    assert list(store.root.iterdir()) == []


def test_local_symlinks(tmp_path):
    store = LocalStore(tmp_path / "store")
    source = tmp_path / "source"
    source.touch()
    store.root.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(VaultError):
        store.put(source, NAME)
    store.root.unlink()
    store.root.mkdir()
    (store.root / NAME).symlink_to(source)
    with pytest.raises(VaultError):
        store.names()
    with pytest.raises(VaultError):
        store.get(NAME, tmp_path / "out")
    with pytest.raises(VaultError):
        store.delete(NAME)
    assert source.exists()


@pytest.mark.parametrize(
    "rows",
    [
        [{"Path": NAME, "IsDir": False}] * 2,
        [{"Path": NAME, "IsDir": True}],
        [{"Path": NAME}],
        [{}],
        None,
    ],
)
def test_remote_rejects_ambiguous_or_incomplete_listings(rows):
    store = RcloneStore("drive:Backups")
    with patch.object(store, "_run", return_value=json.dumps(rows).encode()) as run:
        with pytest.raises(VaultError):
            store.delete(NAME)
        run.assert_called_once_with("lsjson", store.destination)


def test_interrupted_remote_download_never_publishes_partial_file(tmp_path):
    store = RcloneStore("drive:Backups")

    def disconnect(action, *args):
        if action == "lsjson":
            return json.dumps([{"Path": NAME, "IsDir": False}]).encode()
        assert action == "copyto"
        Path(args[1]).write_bytes(b"partial")
        raise VaultError("Interrupted transfer")

    with (
        patch.object(store, "_run", side_effect=disconnect),
        pytest.raises(VaultError, match="Interrupted transfer"),
    ):
        store.get(NAME, tmp_path / "output")
    assert list(tmp_path.iterdir()) == []


def test_remote_failure_redacts_details():
    store = RcloneStore("private:folder")
    failure = CompletedProcess(["rclone"], 3, b"private output", b"private error")
    with (
        patch("subprocess.run", return_value=failure),
        pytest.raises(VaultError, match="exit 3") as exc,
    ):
        store.probe()
    assert "private" not in str(exc.value)


@pytest.mark.skipif(not shutil.which("rclone"), reason="rclone is optional")
def test_rclone_offline(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("RCLONE_"):
            monkeypatch.delenv(key)
    config = tmp_path / "test.conf"
    config.write_text("[offline]\ntype = local\n", encoding="utf-8")
    monkeypatch.setenv("RCLONE_CONFIG", str(config))
    folder = tmp_path / "remote folder"
    store = make_store(f"offline:{folder}/")
    source = tmp_path / "vault.zip"
    source.write_bytes(b"snapshot")
    store.put(source, NAME)
    store.probe()
    assert store.names() == [NAME]
    assert (folder / NAME).read_bytes() == b"snapshot"
    source.write_bytes(b"new data")
    with pytest.raises(VaultError):
        store.put(source, NAME)
    output = tmp_path / "download"
    store.get(NAME, output)
    assert output.read_bytes() == b"snapshot"
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    store.delete(NAME)
    assert store.names() == []
    assert not (folder / NAME).exists()
