"""The emberkeep command."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys

from . import Failure, __version__, builds, desktop, paths, selfupdate, tui
from .manager import Manager, describe_storage, requirements
from .paths import Storage
from .ui import BAD, GOOD, INTERACTIVE, MUTED, WARN, paint, say

ISSUES = "https://github.com/TheCodeHeist/emberkeep/issues"


def install(args):
    storage = Storage.current()
    if args.dir:
        wanted = Storage.check(args.dir)
        if storage.patcher.exists() and wanted != storage.root:
            raise Failure(f"Emberkeep already uses {storage.root}. Use: emberkeep move {args.dir}")
        Storage(wanted).remember()
    Manager().update(assume=args.yes, autostart=args.autostart)


def update(args):
    manager = Manager()
    manager.update(assume=args.yes, force=args.force)
    manager.update_known_phones()


def phone(args):
    Manager().update_phone(args.device, assume=args.yes, force=args.force)


def status(_):
    manager = Manager()
    if manager.patcher.exists:
        manager.refresh()
    installed = manager.installed
    newer = selfupdate.available()
    commit = selfupdate.installed_commit()
    name = f"{__version__} ({commit[:7]})" if commit else __version__
    say(f"Emberkeep  {name}" + (f", {newer.amount}: emberkeep self-update" if newer else ""), WARN if newer else None, "●" if newer else " ")
    say(f"Installed  {installed or 'not installed'}")
    if manager.latest:
        newest = manager.latest == installed
        say(f"Latest     {manager.latest}", GOOD if newest else WARN, "✓" if newest else "●")
    if manager.storage.previous.exists():
        say(f"Previous   {builds.build_info(manager.storage.previous).get('version', 'unknown version')}")
    if manager.phone_text:
        say(f"Phone      {manager.phone_text}", manager.phone_color, "●")


def show_paths(_):
    storage = Storage.current()
    describe_storage(storage)
    for label, path in (
        ("Program", paths.PROGRAM), ("Command", paths.COMMAND), ("Settings", paths.CONFIG_DIR),
        ("Menu entries", paths.APPLICATIONS / "emberkeep*.desktop"), ("Icon", paths.ICON),
        ("Autostart", paths.AUTOSTART_ENTRY if desktop.autostarts() else "off"),
    ):
        say(f"{label:<16} {path}")


def icon(args):
    if not args.default and not args.file:
        raise Failure("Give a PNG or SVG file, or use --default.")
    desktop.set_icon(None if args.default else args.file, Storage.current())
    say("Icon updated", GOOD, "✓")


def autostart(args):
    if args.state:
        Manager().set_autostart(args.state == "on")
    else:
        say(f"Autostart is {'on' if desktop.autostarts() else 'off'}")


def uninstall(args):
    script = paths.PROGRAM / "uninstall.sh"
    if not script.is_file():
        raise Failure("uninstall.sh is missing from the install. Run the one from the repo instead.")
    paths.lock()  # Refuse to start while an update is running.
    options = ["--yes"] * args.yes + ["--purge"] * args.purge
    sys.stdout.flush()
    os.execvp("sh", ["sh", str(script), *options])


def doctor(_):
    say(f"Node.js  {requirements()}", GOOD, "✓")
    say("git", GOOD, "✓")


def menu(_):
    if not INTERACTIVE:
        raise Failure("Run this in a terminal, or see: emberkeep --help")
    tui.run(Manager())


def parser():
    main = argparse.ArgumentParser(
        prog="emberkeep",
        description="Install and update Discord Phoenix. Run without a command to open the menu.",
        epilog=f"Unofficial, and not affiliated with Discord or Vendicated. Problems: {ISSUES}",
    )
    main.add_argument("--version", action="version", version=f"emberkeep {__version__}")
    main.set_defaults(run=menu, locks=True)
    commands = main.add_subparsers(title="commands", metavar="")

    def add(name, run, text, *, yes=False, locks=True):
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(run=run, locks=locks)
        if yes:
            command.add_argument("-y", "--yes", action="store_true", help="agree to every question")
        return command

    command = add("install", install, "download the patcher, then build and install Phoenix", yes=True)
    command.add_argument("--dir", metavar="FOLDER", help="where to keep the patcher and builds")
    command.add_argument(
        "--autostart", action=argparse.BooleanOptionalAction, help="open Phoenix at login, or don't, without asking"
    )
    add("update", update, "update the patcher and Phoenix", yes=True).add_argument(
        "--force", action="store_true", help="rebuild even if it's up to date"
    )
    command = add("phone", phone, "install or update Phoenix on a connected Android phone", yes=True)
    command.add_argument("--device", metavar="SERIAL", help="which phone, if more than one is connected")
    command.add_argument("--force", action="store_true", help="rebuild and reinstall even if it's up to date")
    add("launch", lambda _: Manager().launch(), "open Discord Phoenix", locks=False)
    add("status", status, "show the installed and latest versions", locks=False)
    add("rollback", lambda args: Manager().rollback(args.yes), "go back to the previous build", yes=True)
    add("paths", show_paths, "show where everything is stored", locks=False)
    add("move", lambda args: Manager().move(args.folder, args.yes), "move the stored files", yes=True).add_argument("folder")
    command = add("autostart", autostart, "open Phoenix when you log in")
    command.add_argument("state", nargs="?", choices=["on", "off"])
    command = add("icon", icon, "use your own icon for Phoenix in the app menu")
    command.add_argument("file", nargs="?")
    command.add_argument("--default", action="store_true", help="go back to the flame")
    add("self-update", lambda args: selfupdate.update(args.yes), "update Emberkeep itself", yes=True)
    add("doctor", doctor, "check that everything needed is installed", locks=False)
    add("uninstall", uninstall, "remove Phoenix and Emberkeep", yes=True, locks=False).add_argument(
        "--purge", action="store_true", help="also delete saved ZIPs and APKs"
    )
    return main


def main(argv=None):
    args = parser().parse_args(argv)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit(1))
    try:
        held = paths.lock() if args.locks else None
        args.run(args)
        if args.run is update:
            selfupdate.mention()
        del held
    except Failure as error:
        print("  " + paint("✗", BAD) + f" {error}", file=sys.stderr)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\n  " + paint("Cancelled", MUTED), file=sys.stderr)
        sys.exit(130)
    except (OSError, subprocess.SubprocessError) as error:
        print("  " + paint("✗", BAD) + f" Something went wrong: {error}", file=sys.stderr)
        sys.exit(1)
