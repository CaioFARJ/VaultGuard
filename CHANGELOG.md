# Changelog

## 1.0.0

First standalone Linux release.

- Create full ZIP snapshots with an inventory and SHA-256 digests.
- Restore into a fresh directory on another machine without a local profile.
- Verify each upload by reading the entire stored object back.
- Support optional OpenPGP encryption, local disks and named rclone remotes.
- Track verified copies per profile and retain 30 by default.
- Install and inspect a persistent daily systemd user timer.
- Include an offline demo, automated tests and reproducible recovery experiments.

This release uses snapshot format 1. Generic ZIPs from other tools require their own recovery procedures.
