# Contributing to VaultGuard

Use Linux and Python 3.10 or newer. For complete integration coverage install rclone, GnuPG with a working agent, and systemd tooling. No cloud credentials are needed.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
ruff check .
python -m pytest -q
```

The tests use temporary directories, a local rclone backend, a disposable OpenPGP key and simulated service management. The unit syntax test uses `systemd-analyze verify`. An isolated environment that forbids GnuPG agent sockets cannot run the encryption test. The Linux CI matrix exercises the installed command and recovery with an empty profile on Python 3.10, 3.12 and 3.14.

Include a regression test for bug fixes. For archive changes, explain compatibility with format 1 and exercise a restore from an earlier snapshot. Preserve the rule that a failed read-back must never authorize removal of an older copy. Include reproducible measurements for performance claims using the [experiment guide](docs/experiments.md).

Use only synthetic vaults in examples and tests. Never attach live notes, plugin data, private paths, cloud configuration, OAuth JSON, key material or unredacted logs to issues or pull requests. Use a private reporting channel for suspected security issues.
