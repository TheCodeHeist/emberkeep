"""The actions shared by the commands and the menu."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import Failure, builds, desktop
from .paths import HOST_ARCH, Storage, load_config, save_config
from .patcher import Patcher, find_node
from .ui import GOOD, MUTED, WARN, confirm, paint, say

NOTICE = """\
Emberkeep is unofficial. It isn't affiliated with Discord or Vendicated.
It downloads and runs Vendicated's DiscordPhoenixPatcher, which modifies Discord.
That breaks Discord's terms, so there is some risk to your account."""

INSTALL_HINTS = {
    "dnf": "sudo dnf install {}",
    "apt": "sudo apt install {}",
    "pacman": "sudo pacman -S {}",
    "zypper": "sudo zypper install {}",
}


def hint(package):
    for manager, command in INSTALL_HINTS.items():
        if shutil.which(manager):
            return f" Try: {command.format(package)}"
    return ""


def requirements():
    """Return the Node.js path, or explain everything that's missing."""
    problems = []
    if HOST_ARCH is None:
        problems.append("This PC's processor isn't supported. Phoenix needs x86-64 or ARM64.")
    if not shutil.which("git"):
        problems.append("git is missing." + hint("git"))
    node = find_node()
    if not node:
        found = " Yours is too old." if shutil.which("node") else ""
        problems.append(f"Node.js 24 or newer is needed.{found}{hint('nodejs')}")
    if problems:
        raise Failure("\n    ".join(problems))
    return node


class Manager:
    def __init__(self):
        self.storage = Storage.current()
        self.config = load_config()
        self.patcher = Patcher(self.storage.patcher, requirements())
        self.latest = None

    @property
    def installed(self):
        return builds.installed_version(self.storage)

    def refresh(self):
        try:
            self.latest = self.patcher.latest()[1]
        except Failure as error:
            self.latest = None
            say(f"Couldn't look up the latest build: {error}", WARN, "●")

    def prepare(self, assume=False):
        """Make sure there's a patcher to work with, downloading it the first time."""
        if self.patcher.exists:
            self.patcher.sync(self.config["review_updates"], assume)
            return
        print("\n  " + NOTICE.replace("\n", "\n  "))
        if not confirm("Continue?", assume=assume):
            raise Failure("Nothing was installed.")
        self.storage.create()
        self.storage.remember()
        self.patcher.clone()
        self.patcher.sync_text, self.patcher.sync_color = "just downloaded", GOOD

    def update(self, assume=False, force=False, autostart=None):
        """Install Phoenix, or update it if there's a newer build."""
        self.prepare(assume)
        filename, self.latest = self.patcher.latest()
        if self.installed == self.latest and not force:
            self.integrate(assume, autostart)
            say(f"You already have the latest build ({self.latest})", GOOD, "✓")
            return
        print()
        finish = "both" if self.config["keep_zip"] else "install"
        if builds.build_desktop(
            self.storage, self.patcher, "linux", HOST_ARCH, self.config["experiments"], finish, assume
        ):
            self.integrate(assume, autostart)

    def integrate(self, assume=False, autostart=None):
        """Add the menu entries, then set up autostart, asking the first time only."""
        desktop.install_entries(self.storage)
        say("Discord Phoenix is in your app menu", GOOD, "✓")
        if autostart is None:
            if self.config["autostart_asked"]:
                return
            autostart = confirm("Open Discord Phoenix when you log in?", assume=assume)
        self.set_autostart(autostart)

    def set_autostart(self, enabled):
        desktop.set_autostart(self.storage, enabled)
        self.config["autostart_asked"] = True
        save_config(self.config)
        say(f"Autostart is {'on' if enabled else 'off'}", GOOD, "✓")

    def launch(self):
        launcher = self.storage.app / desktop.LAUNCHER
        if not launcher.exists():
            raise Failure("Discord Phoenix isn't installed yet. Run: emberkeep install")
        if builds.running_processes(self.storage):
            say("Discord Phoenix is already running", GOOD, "●")
            return
        subprocess.Popen(
            [str(launcher)], cwd=self.storage.app, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        say("Discord Phoenix is starting", GOOD, "✓")

    def rollback(self, assume=False):
        if not self.storage.previous.exists():
            raise Failure("There's no previous build to go back to.")
        say(f"Installed now:  {self.installed or 'nothing'}")
        say(f"Previous build: {builds.build_info(self.storage.previous).get('version', 'unknown version')}")
        if not confirm("Swap them?", assume=assume) or not builds.ask_to_close(self.storage, assume):
            return
        builds.rollback(self.storage)
        desktop.install_entries(self.storage)
        say("Done. Roll back again to undo this.", GOOD, "✓")

    def move(self, destination, assume=False):
        if not self.storage.root.exists():
            raise Failure("Nothing is stored yet. Use: emberkeep install --dir FOLDER")
        target = Storage.check(destination)
        say(f"From {self.storage.root}")
        say(f"To   {target}")
        if not confirm("Move everything?", assume=assume) or not builds.ask_to_close(self.storage, assume):
            return
        self.storage = builds.relocate(self.storage, target)
        self.patcher.path = self.storage.patcher
        desktop.install_entries(self.storage)
        say("Moved", GOOD, "✓")


def folder_size(path: Path):
    if not path.exists():
        return 0
    return sum(item.lstat().st_size for item in path.rglob("*") if item.is_file() and not item.is_symlink())


def describe_storage(storage):
    from .ui import size

    rows = [
        ("Patcher", storage.patcher), ("Installed build", storage.app),
        ("Previous build", storage.previous), ("ZIPs and APKs", storage.exports),
    ]
    for label, path in rows:
        used = size(folder_size(path)) if path.exists() else "none yet"
        say(f"{label:<16} {path}  {paint(used, MUTED)}")
