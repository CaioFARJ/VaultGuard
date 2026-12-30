# How a snapshot becomes eligible for retention

A successful upload alone says little about recoverability. VaultGuard checks three properties separately. The inventory must stay stable during packing, the stored payload must match the local payload, and a restore must match the archive manifest.

```mermaid
flowchart TD
    A["Lock local profile"] --> B["Inventory vault and pack ZIP"]
    B --> C{"Inventory stable and ZIP verified?"}
    C -->|No| F["Stop before rotation"]
    C -->|Yes| D["Encrypt if configured"]
    D --> E["Store and read back all bytes"]
    E --> G{"SHA-256 matches and object listed?"}
    G -->|No| F
    G -->|Yes| H["Record verified name locally"]
    H --> I["Remove expired entries owned by this profile"]
```

## Components

| Module | Responsibility |
| --- | --- |
| [CLI](../src/vaultguard/cli.py) | Commands, exit codes, demo and private file creation mask |
| [Engine](../src/vaultguard/engine.py) | Local lock, profile, retention ledger, SHA-256 read-back and GnuPG |
| [Archive](../src/vaultguard/archive.py) | Inventory, ZIP writer, manifest validation and atomic publication |
| [Storage](../src/vaultguard/storage.py) | Local hard links and rclone operations |
| [Scheduler](../src/vaultguard/scheduler.py) | User-owned systemd units and timer status |

## Format 1

Each object is named `vg-<UTC timestamp>-<SHA-256>.zip` with an extra `.gpg` suffix when encrypted. The UTC timestamp uses `YYYYMMDDTHHMMSSffffffZ`. The digest covers the complete stored object, including the encryption layer if present. Keep the original filename.

Each ZIP stores regular files under `vault/`. A UTF-8 `manifest.json` at the root records the integer format version, a map of relative file paths to SHA-256 digests and a list of directories. This preserves empty directories. Absolute source paths, ownership and original timestamps are unnecessary for recovery. A fresh restore uses private file and directory modes. File content itself may contain paths or other identifiers.

The writer inventories the vault before and after streaming files. It compares inode, device, type, mode, size, and modification and change timestamps. This can detect common concurrent edits. It cannot freeze the filesystem. Close active editors and let sync settle if a backup repeatedly fails.

## Scope and limits

- The root must contain a real `.obsidian` directory and at least one regular file outside it.
- Settings, plugins and attachments are included. The inventory skips `.git`, `.trash`, `.stfolder`, `.stversions`, `.stignore` and recognized Syncthing temporary files at all depths.
- Links, devices, unsafe paths and common credential filenames stop the backup. Filename checks cannot identify secrets inside notes or plugin data.
- The limits are 100,000 files and directories, 16 GiB of uncompressed file data, 16 MiB of manifest data and 128 path components. Backslashes, control characters and non-UTF-8 paths are unsupported.
- Leave space for the ZIP, an optional encrypted copy, a full read-back and the restored files. Each backup is independent. There is no incremental transfer or deduplication.

## Retention

The ledger under `$XDG_STATE_HOME/vaultguard` (normally `~/.local/state/vaultguard`) is keyed by the source and destination. VaultGuard retires only names it recorded after successful read-back. A lost ledger prevents automatic deletion of previously created snapshots. Other writers' files and failed transfers are outside the ledger. A failed deletion can leave extra copies until the next successful backup.

A lock coordinates processes using the same state directory. Use one writer per backup prefix. A different computer or profile does not share that lock. Keep time synchronized. VaultGuard stops rotation if its clock goes backwards relative to the last recorded snapshot.

## Trust boundaries

A matching digest detects accidental damage. A party able to replace a file and change its filename could provide a different valid snapshot. For stronger provenance, keep the verified name separately on trusted storage. Encryption protects contents from storage readers, but leaves object size and time visible. Anyone with the public key can produce an encrypted object. No sender signature or rollback protection is provided.

Recover from trusted sources only. The reader checks the index, paths, file types, sizes, ZIP checksums and manifest hashes. It stages extraction under the destination parent and publishes with Linux `renameat2(RENAME_NOREPLACE)`. A failed integrity check leaves the intended destination untouched. A forced kill or power loss can leave temporary files. Treat plugin code as executable when opening a restored vault.
