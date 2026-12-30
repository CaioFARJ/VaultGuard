# VaultGuard

**Back up an Obsidian vault on Linux and restore it on a clean machine.**

VaultGuard packs notes, attachments and settings into a snapshot. It reads the complete stored copy back and compares its SHA-256 digest before retiring an older backup. A restore writes to a new directory and checks each file before making the directory visible.

[Try the demo](#try-the-demo) · [Recover a vault](docs/recovery.md) · [Design and limits](docs/design.md) · [Reproduce the experiments](docs/experiments.md)

| Storage | Protection | Automation |
| --- | --- | --- |
| Local disk, Google Drive, S3 or SFTP via rclone | Per-file SHA-256 manifest and optional GnuPG encryption | Persistent daily systemd user timer and configurable retention |

## Try the demo

Use Python 3.10 or newer on Linux. From a checkout of this repository, install the command in a virtual environment. The local demo needs no cloud account or third-party Python runtime packages.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
vaultguard --version
```

Run the following block in Bash. It creates two linked notes, opens a separate test profile, and compares the restored files with the originals. The subshell leaves your usual profile unchanged.

```bash
(
  set -eu
  lab=$(mktemp -d)
  export XDG_CONFIG_HOME="$lab/config" XDG_STATE_HOME="$lab/state"
  vaultguard demo --to "$lab/notes"
  vaultguard init --vault "$lab/notes" --dest "$lab/copies"
  vaultguard backup
  vaultguard verify
  vaultguard restore --to "$lab/recovered"
  diff -r "$lab/notes" "$lab/recovered"
  echo "Exact match. Inspect the demo in $lab"
)
```

## Back up a real vault

Choose a dedicated directory on a separate mounted disk or a [configured rclone remote](docs/storage.md). Replace both example paths. The default profile keeps 30 verified snapshots and uses compression level 6.

```sh
vaultguard init --vault "$HOME/Notes" --dest /mnt/backups/notes --keep 30
vaultguard backup
vaultguard doctor
vaultguard list
```

**Encryption is optional and off by default.** Vaults can contain sensitive plugin settings. For encrypted backups, include `--recipient` and a verified full OpenPGP fingerprint when initializing the profile. [Read the key and recovery guide](docs/recovery.md#encrypted-backups) before the first upload.

For Google Drive, use a remote such as `drive:VaultGuard/Notes` as the destination. The full read-back consumes download bandwidth on every run. Keep the remote configuration and keys outside the vault.

## Practice recovery before scheduling

Run this on a second Linux computer with the backup disk mounted. For a remote, configure rclone on the recovery machine first. Neither the original vault nor its local history is required.

```sh
vaultguard verify --dest /mnt/backups/notes
vaultguard restore --dest /mnt/backups/notes --to "$HOME/RecoveredNotes"
```

The target must be new. Inspect the restored notes and attachments before opening the directory in Obsidian. To recover a specific version, pass `--snapshot` and its exact filename from `vaultguard list`.

On the original machine, enable [daily backups](docs/scheduling.md) after a successful restore.

```sh
vaultguard schedule enable --at 22:00
vaultguard schedule status
```

## What the experiments found

| Experiment | Result |
| --- | --- |
| Round trips with 100, 1,000 and 10,000 synthetic notes at three compression levels | 27 of 27 restores matched the source tree byte for byte |
| Single-bit damage to a note, attachment or manifest | All 12 damaged archives were rejected, with no partial restore |
| Simulated interruptions during read-back through a local rclone remote | All five prior snapshots remained recoverable. Every retry succeeded |

For 10,000 notes, level 9 saved just 1,236 bytes over level 6 in this dataset. The [report and raw CSV files](docs/experiments.md) explain why the measurements depend on the vault's contents. These are offline measurements. No live cloud service was benchmarked.

## Project guide

- [Command reference and troubleshooting](docs/commands.md)
- [Snapshot format, retention and trust boundaries](docs/design.md)
- [Storage and OAuth setup](docs/storage.md)
- [Contributing and testing](CONTRIBUTING.md)
- [Version history](CHANGELOG.md) · [MIT license](LICENSE)

VaultGuard is an independent project. It uses the vault directory directly and requires no Obsidian plugin.
