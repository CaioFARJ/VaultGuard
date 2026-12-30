# Recovery drill

Practice while you still have the source vault. Use a clean Linux account or another computer. Keep a separate offline copy of important notes and any necessary keys.

## Recover without the original profile

1. Install VaultGuard from the source release. Activate its virtual environment.
2. Mount the backup disk or reconnect the original account and rclone remote. For encrypted copies, arrange access to the matching private key.
3. List available snapshots. The newest name sorts last. A listed name alone does not prove a completed upload.
4. Choose a new directory under an existing writable parent. The program refuses to overwrite any existing target.

```sh
vaultguard list --dest /mnt/backups/notes
vaultguard verify --dest /mnt/backups/notes
vaultguard restore --dest /mnt/backups/notes --to "$HOME/RecoveredNotes"
```

If the latest snapshot fails verification, check earlier names against your records and select a known good one. In this example, enter the exact filename when prompted by the shell.

```sh
read -r snapshot
vaultguard verify --dest /mnt/backups/notes --snapshot "$snapshot"
vaultguard restore --dest /mnt/backups/notes --snapshot "$snapshot" --to "$HOME/RecoveredEarlier"
```

Open several Markdown files and attachments. Check internal links and review the contents of `.obsidian/plugins` before trusting community plugins. Keep sync paused until you have decided which copy to use. Leave the original vault untouched during the drill.

## Encrypted backups

Use a trusted local GnuPG installation and a key capable of encryption. Save the private key and its passphrase separately from the backup destination. Losing the private key can make the archive unrecoverable. If you need a new key, run `gpg --full-generate-key` on a trusted machine and choose a key with encryption capability.

```sh
gpg --list-keys --fingerprint
read -r fingerprint
vaultguard init --vault "$HOME/Notes" --dest drive:VaultGuard/Notes --recipient "$fingerprint"
vaultguard backup
```

At the `read` step paste the complete 40-hex-digit OpenPGP v4 fingerprint without spaces. Confirm it independently first. VaultGuard identifies the recipient by the exact fingerprint and uses GnuPG's always-trust mode for the local key selection. Never supply a private key or passphrase on this command line.

The writer needs only the recipient's public key. It checks the plaintext ZIP before encryption and compares the stored ciphertext with the local ciphertext after transfer. Run `verify` and `restore` with the private key to check actual decryption. Unlock the key through your local GnuPG agent if needed. VaultGuard never stores a passphrase.

A private working directory temporarily holds plaintext during packing and recovery. Use encrypted local storage if that matters for your threat model. Changing the recipient does not re-encrypt older snapshots. Use a new destination when rotating keys, verify recovery, and retain old private keys for as long as you need older copies.

## Manual fallback

For a trusted unencrypted ZIP, ordinary ZIP utilities can read the file payloads under `vault/`. Encrypted snapshots require GnuPG decryption first. A manual extraction skips VaultGuard's validation and empty-directory reconstruction. Prefer `vaultguard restore` for routine recovery.
