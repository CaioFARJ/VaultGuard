# Choosing a storage destination

Give each vault a separate directory or remote prefix and a single writer. A second computer can read it for recovery. Keep the destination outside the vault and outside directories synchronized back into it.

| Destination | Example | Prerequisite |
| --- | --- | --- |
| Local Linux directory | `/mnt/backups/notes` | A mounted filesystem with hard links |
| Google Drive | `drive:VaultGuard/Notes` | An rclone Drive remote named `drive` |
| S3 or compatible storage | `objects:example-bucket/notes` | An existing bucket and a named S3 remote |
| SFTP | `sshstore:backups/notes` | An SFTP remote and a writable folder under the login directory |

Choose a different disk or provider for recovery from a failed computer. If a removable disk is missing, its mount point may still be writable on the system disk. Check the mount before each scheduled run.

## Local files

Use an absolute path with no symbolic links or parent references. A backup can create the destination directory. A read-only check may report it as missing before the first backup. VaultGuard stages each copy in a private subdirectory, flushes it and publishes it with a hard link. A name collision stops the operation. New snapshot files have mode `0600`. Existing directory permissions are left alone. Use a directory whose parent is also under your control.

## Configure a remote

Install [rclone](https://rclone.org/install/) separately. Run the following as the same user that will run scheduled backups.

```sh
rclone config
rclone listremotes
```

In the interactive setup, create a named remote using the appropriate backend. Enter credentials only in the provider or rclone setup flow. Keep the rclone configuration, OAuth credentials and any keys outside the vault and source repository. Use a simple remote name such as `drive` and a dedicated subdirectory. Inline backend configurations and remote roots are rejected.

The destination must support listing, reading and writing. Retention also needs permission to delete expired snapshots. Test access to an existing folder with a command such as `rclone lsd drive:VaultGuard/Notes`. An empty listing with exit status zero is fine. The first backup runs `rclone mkdir` for the configured destination.

### Google Drive

For a personal [Drive remote](https://rclone.org/drive/), configure the OAuth client you control, select `drive.file` for app-specific access and complete authorization in the browser. Let the same remote create the backup folder. A client with this scope may not see existing folders or files created by a different app.

For another computer, preserve access to the original account and OAuth client. Test a restore there before relying on the backup. If the remote appears empty, check the account, app and permissions first. A new OAuth client may not have access to the old snapshots. When necessary, download the complete snapshot from the Drive website into a private local directory and use that directory as the recovery source. Preserve its filename exactly. You also need the matching private key for an encrypted backup.

### S3 and SFTP

For [S3](https://rclone.org/s3/), use a dedicated prefix inside an existing bucket. Scope credentials to that prefix and the required listing permissions. Verify the endpoint and region for compatible providers. For [SFTP](https://rclone.org/sftp/), verify the server host key, configure a known hosts file in rclone and use a dedicated account. A path starting with a slash after the colon is absolute on the server.

## What a failed transfer means

VaultGuard uses `rclone copyto --immutable` and checks listings for duplicate snapshot names. Remote writes are subject to the provider's consistency and concurrency behavior. Never point two independent backup schedules at the same folder. A failed transfer can leave an incomplete object. Keep the last verified snapshot, inspect failed copies separately and retry with a fresh backup. On Drive, deletion requests use the trash. Other backends may delete immediately.

Scheduled jobs cannot respond to interactive login or password prompts. Check the service user's rclone configuration and noninteractive access if a manual run succeeds but a scheduled one fails. VaultGuard reports the failed operation and exit status while suppressing raw rclone diagnostics. Redact private information before sharing any logs.
