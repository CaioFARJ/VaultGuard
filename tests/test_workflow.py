"""Recovery, interruption, retention and privacy at the CLI boundary."""

import json
import shutil
import subprocess

import pytest

from vaultguard import cli, engine
from vaultguard.storage import LocalStore


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    source = tmp_path / "test notes"
    (source / ".obsidian").mkdir(parents=True)
    (source / "note.md").write_text("original")
    return source, tmp_path / "storage"


def run(*args):
    return cli.main([str(x) for x in args])


def setup(vault, *options):
    return run("init", "--vault", vault[0], "--dest", vault[1], *options)


def test_restore_on_fresh_machine(vault, tmp_path, monkeypatch, capsys):
    source, dest = vault
    assert setup(vault) == 0
    assert run("backup") == 0
    assert run("doctor") == 0
    name = LocalStore(dest).names()[0]
    assert run("list") == 0
    output = capsys.readouterr().out
    assert name in output and str(source) not in output
    shutil.rmtree(source)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "other"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "other-state"))
    assert run("verify", "--dest", dest, "--snapshot", name) == 0
    restored = tmp_path / "recovered"
    assert run("restore", "--dest", dest, "--to", restored) == 0
    assert (restored / "note.md").read_text() == "original"
    assert run("restore", "--dest", dest, "--to", restored) == 1
    assert (
        run(
            "restore",
            "--dest",
            dest,
            "--snapshot",
            "../other",
            "--to",
            tmp_path / "bad",
        )
        == 1
    )


def test_retention_only_owns_verified_names(vault):
    source, dest = vault
    assert setup(vault, "--keep", 2) == 0
    dest.mkdir()
    foreign = dest / ("vg-20200101T010203123456Z-" + "0" * 64 + ".zip")
    foreign.write_bytes(b"other writer")
    for i in range(3):
        (source / "note.md").write_text(str(i))
        assert run("backup") == 0
    assert len(LocalStore(dest).names()) == 3
    assert foreign.read_bytes() == b"other writer"
    assert run("restore", "--to", source.parent / "saved") == 0
    assert (source.parent / "saved/note.md").read_text() == "2"


def test_failed_readback_never_prunes(vault, monkeypatch):
    assert setup(vault, "--keep", 1) == 0
    assert run("backup") == 0
    original = LocalStore(vault[1]).names()[0]
    with monkeypatch.context() as m:
        m.setattr(
            LocalStore, "get", lambda self, name, output: output.write_bytes(b"broken")
        )
        assert run("backup") == 1
    assert original in LocalStore(vault[1]).names()
    assert run("verify", "--snapshot", original) == 0


def test_corruption_stops_restore(vault, tmp_path):
    assert setup(vault) == run("backup") == 0
    path = vault[1] / LocalStore(vault[1]).names()[0]
    path.write_bytes(b"bad")
    assert run("verify") == 1
    assert run("restore", "--to", tmp_path / "output") == 1
    assert not (tmp_path / "output").exists()


def test_configuration_and_lock(vault, tmp_path):
    assert setup(vault) == 0
    assert setup(vault) == 1
    assert setup(vault, "--replace", "--keep", "0") == 1
    assert setup((vault[0], vault[0] / "copies"), "--replace") == 1
    config = tmp_path / "config/vaultguard/config.json"
    assert config.stat().st_mode & 0o777 == 0o600
    with engine.lock():
        assert run("backup") == 1
    assert run("backup") == 0
    config.write_text("{")
    assert run("backup") == 1


def test_no_output_on_broken_state(vault, tmp_path):
    assert setup(vault) == run("backup") == 0
    path = next((tmp_path / "state/vaultguard").glob("*.json"))
    path.write_text(json.dumps([3]))
    assert run("backup") == 1
    assert len(LocalStore(vault[1]).names()) == 1


def test_synthetic_demo(tmp_path, vault):
    source = tmp_path / "Demo"
    assert run("demo", "--to", source) == 0
    assert run("demo", "--to", source) == 1
    assert setup((source, tmp_path / "out")) == run("backup") == 0
    assert run("verify") == 0


def test_doctor_and_missing_config(vault):
    assert run("backup") == 1
    assert run("doctor") == 1
    assert run("schedule", "enable") == 1
    assert setup(vault, "--recipient", "bad") == 1
    assert setup(vault) == 0
    assert run("doctor") == 1


@pytest.mark.skipif(not shutil.which("gpg"), reason="GnuPG is optional")
def test_encrypted_round_trip(vault, tmp_path, monkeypatch):
    home = tmp_path / "keys"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("GNUPGHOME", str(home))

    def gpg(*args):
        return subprocess.check_output(
            ["gpg", "--batch", *args], stderr=subprocess.DEVNULL
        )

    try:
        gpg(
            "--pinentry-mode",
            "loopback",
            "--passphrase",
            "",
            "--quick-generate-key",
            "Temporary Test Key",
            "rsa2048",
            "encr",
            "1d",
        )
        fingerprint = next(
            row.split(":")[9]
            for row in gpg("--with-colons", "--list-keys").decode().splitlines()
            if row.startswith("fpr:")
        )
        assert setup(vault, "--recipient", fingerprint) == 0
        assert run("backup") == 0
        name = LocalStore(vault[1]).names()[0]
        assert name.endswith(".zip.gpg")
        assert not (vault[1] / name).read_bytes().startswith(b"PK")
        assert run("verify") == 0
        assert run("restore", "--to", tmp_path / "plain") == 0
        assert (tmp_path / "plain/note.md").read_text() == "original"
        with monkeypatch.context() as m:
            m.setenv("GNUPGHOME", str(tmp_path / "missing-keys"))
            assert run("restore", "--to", tmp_path / "unreadable") == 1
            assert not (tmp_path / "unreadable").exists()
    finally:
        if shutil.which("gpgconf"):
            subprocess.run(["gpgconf", "--kill", "gpg-agent"], check=False)


def test_prevent_silent_encryption_downgrade(vault):
    assert setup(vault, "--recipient", "1" * 40) == 0
    assert setup(vault, "--replace") == 1
    assert engine.Profile.load().recipient == "1" * 40
    assert setup(vault, "--replace", "--allow-plaintext") == 0
    assert engine.Profile.load().recipient is None


def test_non_string_destination(vault, tmp_path, capsys):
    assert setup(vault) == 0
    config = tmp_path / "config/vaultguard/config.json"
    config.write_text(json.dumps({"vault": "vault", "dest": 123}))
    assert run("list") == 1
    assert "destination" in capsys.readouterr().err


def test_schedule_requires_readable_destination(vault, monkeypatch):
    calls = []
    monkeypatch.setattr(cli.scheduler, "enable", calls.append)
    assert setup(vault) == 0
    assert run("schedule", "enable") == 1
    assert not calls
    assert run("backup") == 0
    assert run("schedule", "enable", "--at", "08:10") == 0
    assert calls == ["08:10"]


def test_failed_upload_leaves_last_copy_usable(vault, monkeypatch, tmp_path):
    from vaultguard.errors import VaultError

    def interrupt(*args):
        raise VaultError("Simulated network interruption.")

    assert setup(vault, "--keep", 1) == 0
    assert run("backup") == 0
    (vault[0] / "note.md").write_text("new content")
    with monkeypatch.context() as m:
        m.setattr(LocalStore, "put", interrupt)
        assert run("backup") == 1
    assert run("restore", "--to", tmp_path / "older") == 0
    assert (tmp_path / "older/note.md").read_text() == "original"
    assert run("backup") == 0
    assert len(LocalStore(vault[1]).names()) == 1
    assert run("restore", "--to", tmp_path / "newer") == 0
    assert (tmp_path / "newer/note.md").read_text() == "new content"
