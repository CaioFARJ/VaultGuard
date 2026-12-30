"""Round-trip, fail-closed and publication tests for local archives."""

import json
import stat
import zipfile

import pytest

from vaultguard import archive
from vaultguard.errors import VaultError


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "source"
    (root / ".obsidian").mkdir(parents=True)
    (root / ".obsidian" / "app.json").write_text("{}")
    (root / "Reading" / "Empty").mkdir(parents=True)
    (root / "Reading" / "Énergie.md").write_text("Δ", encoding="utf-8")
    (root / "attachment.bin").write_bytes(bytes(range(256)))
    return root


@pytest.mark.parametrize("level", [0, 1, 6, 9])
def test_round_trip(vault, tmp_path, level):
    output = tmp_path / "snapshot.zip"
    target = tmp_path / "recovered"
    assert archive.pack(vault, output, level) == 3
    assert archive.check(output) == 3
    with zipfile.ZipFile(output) as z:
        kind = zipfile.ZIP_DEFLATED if level else zipfile.ZIP_STORED
        assert z.getinfo("vault/attachment.bin").compress_type == kind
        assert str(vault).encode() not in z.read("manifest.json")
    assert archive.unpack(output, target) == 3
    for original in vault.rglob("*"):
        copy = target / original.relative_to(vault)
        if original.is_dir():
            assert copy.is_dir()
        else:
            assert copy.read_bytes() == original.read_bytes()
        assert not (copy.stat().st_mode & 0o077)


def test_exclusions(vault, tmp_path):
    for name in [".git", ".trash", ".stfolder", ".stversions"]:
        (vault / name).mkdir()
        (vault / name / "old.md").write_text("old")
    for name in [".stignore", ".syncthing.note.tmp", "~syncthing~note.tmp"]:
        (vault / name).touch()
    assert archive.pack(vault, tmp_path / "snapshot.zip") == 3


@pytest.mark.parametrize(
    "name", ["client_secret_example.json", ".env", "rclone.conf", "key.pem"]
)
def test_refuse_credentials(vault, tmp_path, name):
    (vault / "Reading" / name).touch()
    with pytest.raises(VaultError):
        archive.pack(vault, tmp_path / "snapshot.zip")


def test_require_non_empty_vault(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    with pytest.raises(VaultError):
        archive.pack(vault, tmp_path / "snapshot.zip")
    (vault / ".obsidian").mkdir()
    (vault / ".obsidian" / "config.json").touch()
    with pytest.raises(VaultError):
        archive.pack(vault, tmp_path / "snapshot.zip")


def test_reject_links_and_nested_output(vault, tmp_path):
    with pytest.raises(VaultError):
        archive.pack(vault, vault / "snapshot.zip")
    (vault / "Reading" / "other").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(VaultError):
        archive.pack(vault, tmp_path / "snapshot.zip")


def test_abort_on_source_change(vault, tmp_path, monkeypatch):
    output = tmp_path / "snapshot.zip"
    scan = archive._inventory
    calls = 0

    def edit_on_second_pass(source):
        nonlocal calls
        calls += 1
        if calls == 2:
            (source / "new.md").touch()
        return scan(source)

    monkeypatch.setattr(archive, "_inventory", edit_on_second_pass)
    with pytest.raises(VaultError):
        archive.pack(vault, output)
    assert not output.exists()


def test_no_clobber(vault, tmp_path):
    output = tmp_path / "snapshot.zip"
    archive.pack(vault, output)
    with pytest.raises(VaultError):
        archive.pack(vault, output)
    target = tmp_path / "recovered"
    target.mkdir()
    with pytest.raises(VaultError):
        archive.unpack(output, target)
    assert not list(target.iterdir())
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(VaultError):
        archive.unpack(output, link)


def test_concurrent_creator_wins(vault, tmp_path, monkeypatch):
    output = tmp_path / "snapshot.zip"
    archive.pack(vault, output)
    target = tmp_path / "recovered"
    publish = archive._publish

    def race(staged, destination):
        destination.mkdir()
        publish(staged, destination)

    monkeypatch.setattr(archive, "_publish", race)
    with pytest.raises(VaultError):
        archive.unpack(output, target)
    assert not list(target.iterdir())


@pytest.mark.parametrize(
    "extra", ["vault/../../escape", "/absolute", "vault/a\\b", "vault/new.md"]
)
def test_forbid_unexpected_members(vault, tmp_path, extra):
    output = tmp_path / "snapshot.zip"
    archive.pack(vault, output)
    with zipfile.ZipFile(output, "a") as z:
        z.writestr(extra, "test")
    with pytest.raises(VaultError):
        archive.unpack(output, tmp_path / "recovered")
    assert not (tmp_path / "escape").exists()
    assert not (tmp_path / "recovered").exists()


@pytest.mark.parametrize(
    "damage", ["symlink", "digest", "malformed", "over_limit", "truncated"]
)
def test_corruption_never_published(vault, tmp_path, damage, monkeypatch):
    source = tmp_path / "source.zip"
    damaged = tmp_path / "damaged.zip"
    archive.pack(vault, source)
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(damaged, "w") as z:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename == "vault/attachment.bin":
                if damage == "symlink":
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                if damage == "digest":
                    data = data[::-1]  # New CRC, old manifest.
            if damage == "malformed" and entry.filename == "manifest.json":
                data = json.dumps(["invalid"]).encode()
            z.writestr(entry, data)
    if damage == "over_limit":
        monkeypatch.setattr(archive, "MAX_BYTES", 64)
    if damage == "truncated":
        damaged.write_bytes(damaged.read_bytes()[:100])
    with pytest.raises(VaultError):
        archive.check(damaged)
    with pytest.raises(VaultError):
        archive.unpack(damaged, tmp_path / "recovered")
    assert not (tmp_path / "recovered").exists()


@pytest.mark.parametrize(
    "directory", ["../escapes", "/absolute", "C:/drive", "dot/../dot", "bad\\path"]
)
def test_manifest_directories_stay_within_staging(vault, tmp_path, directory):
    source = tmp_path / "source.zip"
    damaged = tmp_path / "damaged.zip"
    archive.pack(vault, source)
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(damaged, "w") as z:
        for name in original.namelist():
            data = original.read(name)
            if name == "manifest.json":
                manifest = json.loads(data)
                manifest["directories"].append(directory)
                data = json.dumps(manifest).encode()
            z.writestr(name, data)
    with pytest.raises(VaultError):
        archive.unpack(damaged, tmp_path / "recovered")
    assert not (tmp_path / "recovered").exists()


def test_refuse_duplicate_members(vault, tmp_path):
    output = tmp_path / "snapshot.zip"
    archive.pack(vault, output)
    with (
        zipfile.ZipFile(output, "a") as z,
        pytest.warns(UserWarning, match="Duplicate name"),
    ):
        z.writestr("vault/attachment.bin", b"")
    with pytest.raises(VaultError):
        archive.check(output)


def test_refuse_redirected_destination(vault, tmp_path):
    output = tmp_path / "snapshot.zip"
    archive.pack(vault, output)
    parent = tmp_path / "aliased"
    parent.symlink_to(vault, target_is_directory=True)
    with pytest.raises(VaultError):
        archive.unpack(output, parent / "recovered")
    assert not (vault / "recovered").exists()
