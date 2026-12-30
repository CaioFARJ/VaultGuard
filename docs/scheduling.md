# Daily backups with systemd

Use a Linux account with a running systemd user manager. Install VaultGuard in a stable location, configure the vault, and run one manual backup before enabling the timer. Never use `sudo` for these commands.

```sh
vaultguard backup
vaultguard schedule enable --at 22:00
vaultguard schedule status
```

The time uses the computer's local 24-hour clock. Repeat the enable command with a different time to change it. A healthy timer reports `UnitFileState=enabled` and `ActiveState=active`. Check the next run and the result of the last backup separately.

```sh
systemctl --user list-timers --all vaultguard-backup.timer
journalctl --user -u vaultguard-backup.service -n 30 --no-pager
```

## What happens when the computer is off?

The timer does not wake the machine. With `Persistent=true`, systemd can catch up once when the timer becomes active again, even if it missed several days. On many desktops the user manager runs only after login. The timer allows one minute of scheduling accuracy.

The service has a three-hour timeout. On failure it retries after 15 minutes. The start limit allows three starts within 12 hours, including manual starts of the service. Inspect the journal if backups stop. After fixing the issue, reset the counter and start a test run.

```sh
systemctl --user reset-failed vaultguard-backup.service
systemctl --user start vaultguard-backup.service
```

## Where the service runs

VaultGuard installs `vaultguard-backup.service` and `vaultguard-backup.timer` under `$XDG_CONFIG_HOME/systemd/user`, normally `~/.config/systemd/user`. The CLI refuses to overwrite unmanaged units. Use the same configuration directory as the user manager. Changes made directly to the generated files may be replaced.

The service runs the exact Python interpreter used to enable scheduling, including its virtual environment. Keep that environment installed. After moving or reinstalling it, run the enable command again. The service uses the default VaultGuard profile and a private file creation mask.

Interactive shell settings may be absent in the user manager. Keep any required tools on its executable search path. For remote storage, configure rclone for unattended access under this account. Test the service directly to catch differences between the terminal and the timer. Do not paste credentials into service definitions or share unredacted logs.

## Stop scheduling

```sh
vaultguard schedule disable
```

This stops and disables the timer. It leaves the two unit files, any backup already in progress, and all stored snapshots in place. An already queued service retry can still run. To cancel the service too, run `systemctl --user stop vaultguard-backup.service`.
