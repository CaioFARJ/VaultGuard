# Command reference

Use `vaultguard --help` or `vaultguard COMMAND --help` for syntax. The equivalent module entry point is `python -m vaultguard`.

| Command | Effect |
| --- | --- |
| `demo --to DIR` | Create two synthetic notes and settings under a fresh directory. |
| `init --vault DIR --dest DEST` | Save one private profile. Use an absolute local destination or a named rclone folder. |
| `backup` | Pack a full snapshot, upload, read it back, compare the digest and apply retention. |
| `list [--dest DEST]` | Print matching names from oldest to newest. |
| `verify [--dest DEST] [--snapshot NAME]` | Read a copy, check its SHA-256 digest, decrypt if needed and validate all files. |
| `restore --to DIR [--dest DEST] [--snapshot NAME]` | Validate and recover into a new directory. |
| `doctor` | Report timer status and check profile, vault directory, optional public key and storage listing. |
| `schedule enable [--at HH:MM]` | Install or change a persistent daily systemd user timer. Default time is 22:00 local. |
| `schedule status` | Show availability and state of the user timer. |
| `schedule disable` | Stop future timer activations and keep all snapshots. |

## Profile options

- `--keep N` accepts 1 to 10,000 and defaults to 30. Copies are counted by verified backup, irrespective of calendar day.
- `--level N` accepts 0 for stored ZIP members or 1 through 9 for DEFLATE. The default is 6.
- `--recipient FINGERPRINT` enables GnuPG encryption. See [encrypted backups](recovery.md#encrypted-backups).
- `--replace` replaces the **entire** profile, including retention and compression options. Repeat all settings you want to preserve. Removing encryption from an encrypted profile also requires `--allow-plaintext`. Existing timers use the new profile on their next run.

The profile lives in `$XDG_CONFIG_HOME/vaultguard/config.json`, normally `~/.config/vaultguard/config.json`. The CLI keeps the configuration local. Use the same XDG environment when enabling a timer as the systemd user manager uses. The [storage guide](storage.md) covers provider setup.

For `list`, `verify` and `restore`, specifying `--dest` bypasses the saved profile entirely. The default snapshot is the lexicographically latest matching filename. If that copy is damaged, the command stops and lets you choose an earlier name explicitly.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing local data | Run `init` on the backup machine or pass `--dest` for recovery. |
| Directory absent during diagnostics | Run the first backup to create the storage folder. Check the disk mount first. |
| Vault changed | Wait for editors and sync to settle, then retry. |
| Another operation is running | Wait for the current job. The lock file can remain after the lock is released. |
| rclone failed | Check the configured remote, network, permissions, quota and noninteractive authentication. |
| GnuPG failed | Confirm key validity and capabilities. Recovery needs the matching private key. |
| SHA-256 mismatch | Preserve existing copies. Compare the name with your records and [recover an earlier snapshot](recovery.md). |
| Timer unavailable | Use a running user manager or run backups manually. The timer is optional. |

A completed command exits with 0. Operational errors return 1, invalid command-line syntax returns 2 and a handled keyboard interrupt returns 130. Timer status is informational. A successful diagnostic cannot guarantee write access or prove a restore.
