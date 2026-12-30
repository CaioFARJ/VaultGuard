"""VaultGuard command line. No prompts or terminal output containing credentials."""

import argparse
import os
import sys
from pathlib import Path

from . import __version__, engine, scheduler
from .errors import VaultError
from .storage import make_store


def parser():
    root = argparse.ArgumentParser(
        prog="vaultguard", description="Back up and recover an Obsidian vault on Linux."
    )
    root.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = root.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="create a small synthetic vault")
    demo.add_argument("--to", type=Path, required=True, help="new directory")
    init = commands.add_parser("init", help="save a private local backup profile")
    init.add_argument(
        "--vault", type=Path, required=True, help="vault containing .obsidian"
    )
    init.add_argument(
        "--dest", required=True, help="absolute directory or remote:folder"
    )
    init.add_argument(
        "--keep", type=int, default=30, help="verified snapshots to keep (default 30)"
    )
    init.add_argument(
        "--level", type=int, default=6, help="compression 0 through 9 (default 6)"
    )
    init.add_argument("--recipient", help="full OpenPGP v4 fingerprint for encryption")
    init.add_argument(
        "--replace", action="store_true", help="replace the whole existing profile"
    )
    init.add_argument(
        "--allow-plaintext",
        action="store_true",
        help="confirm removal of encryption when replacing an encrypted profile",
    )
    commands.add_parser(
        "backup", help="write, read back, verify and rotate one snapshot"
    )
    commands.add_parser("doctor", help="check the vault, destination and scheduler")
    for cmd, description in (
        ("list", "show snapshots from oldest to newest"),
        ("verify", "check a stored snapshot"),
        ("restore", "restore to a new directory"),
    ):
        sub = commands.add_parser(cmd, help=description)
        sub.add_argument(
            "--dest", help="override destination, including on a fresh machine"
        )
        if cmd != "list":
            sub.add_argument(
                "--snapshot",
                default="latest",
                help="exact snapshot filename (default latest)",
            )
        if cmd == "restore":
            sub.add_argument(
                "--to",
                required=True,
                type=Path,
                help="new directory under an existing parent",
            )
    timer = commands.add_parser("schedule", help="manage a daily systemd user timer")
    options = timer.add_subparsers(dest="action", required=True)
    options.add_parser("enable", help="start or update the timer").add_argument(
        "--at", default="22:00", help="local time HH:MM (default 22:00)"
    )
    options.add_parser("disable", help="stop the timer")
    options.add_parser("status", help="inspect the timer")
    return root


def demo(path):
    if os.path.lexists(path):
        raise VaultError("Choose a new directory for the demo.")
    path.mkdir(mode=0o700)
    (path / ".obsidian").mkdir()
    (path / ".obsidian/app.json").write_text("{}\n")
    (path / "Reading").mkdir()
    (path / "Start.md").write_text("# Lab notebook\n\nOpen [[Reading/Trial]].\n")
    (path / "Reading/Trial.md").write_text("# Trial\n\n- [ ] Restore this note.\n")
    print("Created a demo vault with two linked notes.")


def dispatch(args):
    if args.command == "init":
        profile = engine.Profile(
            str(args.vault.expanduser().absolute()),
            args.dest,
            args.keep,
            args.level,
            args.recipient,
        )
        profile.save(args.replace, args.allow_plaintext)
        print("Profile saved. Run vaultguard backup.")
        if not profile.recipient:
            print("Encryption is off. Settings and plugin data are included.")
    elif args.command == "backup":
        name, count = engine.backup(engine.Profile.load())
        print(f"Read-back verified for {count} files.\n{name}")
    elif args.command == "doctor":
        print(scheduler.status())
        engine.doctor(engine.Profile.load())
        print("Profile, vault directory and storage listing OK.")
    elif args.command == "schedule":
        if args.action == "enable":
            engine.doctor(engine.Profile.load())
            scheduler.enable(args.at)
            print(f"Daily timer enabled at {args.at} local time.")
        elif args.action == "disable":
            scheduler.disable()
            print("Daily timer disabled.")
        else:
            print(scheduler.status())
    else:
        dest = args.dest if args.dest is not None else engine.Profile.load().dest
        if args.command == "list":
            for name in make_store(dest).names():
                print(name)
        else:
            name, count = engine.recover(dest, args.snapshot, getattr(args, "to", None))
            verb = "Restored" if args.command == "restore" else "Verified"
            print(f"{verb} {count} files from {name}")


def main(argv=None):
    args = parser().parse_args(argv)
    previous = os.umask(0o077)
    try:
        if args.command == "demo":
            demo(args.to)
        else:
            with engine.lock():
                dispatch(args)
        return 0
    except VaultError as exc:
        print(f"VaultGuard: {exc}", file=sys.stderr)
    except (OSError, ValueError, RuntimeError):
        print("VaultGuard: check paths, permissions and free space.", file=sys.stderr)
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 130
    finally:
        os.umask(previous)
    return 1
