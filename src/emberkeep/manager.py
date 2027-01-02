"""The actions shared by the commands and the menu."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import Failure, builds, desktop, phone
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


def hint(package, **names):
    """Names are for package managers that call it something else."""
    for manager, command in INSTALL_HINTS.items():
        if shutil.which(manager):
            return f" Try: {command.format(names.get(manager, package))}"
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
        self.phone_text, self.phone_color = "", MUTED

    @property
    def installed(self):
        return builds.installed_version(self.storage)

    def refresh(self):
        try:
            self.latest = self.patcher.latest()[1]
        except Failure as error:
            self.latest = None
            say(f"Couldn't look up the latest build: {error}", WARN, "●")
        self.check_phone()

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

    def android_choice(self, options):
        """The APK settings saved by the menu, or sensible ones."""
        choice = {"arch": "arm64_v8a", "density": "xxhdpi", "language": "en", "package": options["package"], "key": "shared"}
        choice.update({k: v for k, v in self.config["android"].items() if k in choice and isinstance(v, str)})
        if choice["key"] == "shared" and not builds.shared_key(self.patcher):
            choice["key"] = "local"
        return choice

    def find_phones(self):
        return phone.connected(hint("android-tools", apt="adb"))

    def check_phone(self):
        """Describe the phone app for the menu and the status command."""
        self.phone_text = ""
        if not self.config["phone"]:
            return
        try:
            ready, _ = self.find_phones()
            if not ready:
                self.phone_text, self.phone_color = "not connected", MUTED
                return
            package = self.android_choice(self.patcher.options())["package"]
            installed = [(each, each.version(package)) for each in ready]
            target, version = next((pair for pair in installed if pair[1]), installed[0])
            if version is None:
                text, color = f"not installed on {target.name}", MUTED
            else:
                latest = self.patcher.latest_android()
                current = version >= latest
                state = "up to date" if current else f"{phone.version_text(latest)} available"
                text, color = f"{phone.version_text(version)} on {target.name}, {state}", GOOD if current else WARN
            self.phone_text, self.phone_color = text, color
        except Failure as error:
            self.phone_text, self.phone_color = f"couldn't check: {error}", WARN

    def update_phone(self, device=None, pick=None, assume=False, force=False):
        """Install Phoenix on a phone, or update it there. pick chooses between several."""
        self.prepare(assume)
        ready, problem = self.find_phones()
        if device:
            ready = [each for each in ready if each.serial == device]
            problem = f"{device} isn't connected, or isn't ready. Run: adb devices"
        if not ready:
            raise Failure(problem)
        ready = phone.unique(ready)
        if len(ready) > 1 and not pick:
            names = "".join(f"\n    {each.serial}  {each.name}" for each in ready)
            raise Failure(f"More than one phone is connected. Add --device and one of these:{names}")
        target = ready[0] if len(ready) == 1 else pick(ready)
        if not target or not self.put_on_phone(target, self.patcher.options(), assume, force):
            return
        if self.config["phone"] is None:
            self.config["phone"] = True
            save_config(self.config)
            say("From now on, updating Phoenix here also updates it on your phone when it's connected.")
            say(paint("You can turn this off in Settings.", MUTED))

    def update_known_phones(self):
        """Follow a desktop update on every connected phone that already has Phoenix."""
        if not self.config["phone"]:
            return
        try:
            ready, _ = self.find_phones()
            if not ready:
                say(paint("Your phone isn't connected, so the app there wasn't checked.", MUTED))
                return
            options = self.patcher.options()
            for target in phone.unique(ready):
                if target.version(self.android_choice(options)["package"]) is not None:
                    self.put_on_phone(target, options)
        except Failure as error:
            say(f"Phone not updated: {error}", WARN, "!")

    def put_on_phone(self, target, options, assume=False, force=False):
        """Bring one phone up to date. False if the person decided against it."""
        choice = self.android_choice(options)
        latest, current = self.patcher.latest_android(), target.version(choice["package"])
        if current is None and not confirm(f"Install Discord Phoenix on {target.name}?", assume=assume):
            return False
        if current is not None and current >= latest and not force:
            say(f"{target.name} already has the latest build ({phone.version_text(current)})", GOOD, "✓")
            return True
        architectures = target.architectures(options["androidArch"])
        if choice["arch"] not in architectures:
            choice["arch"] = architectures[0]
        for name, value in target.display(options["languages"]).items():
            if name not in self.config["android"]:
                choice[name] = value
        apk = None if force else builds.saved_apk(self.storage, self.patcher, choice, latest)
        target.install(apk or builds.build_android(self.storage, self.patcher, choice))
        installed = target.version(choice["package"])
        if installed is None:
            raise Failure(f"adb reported success, but the app isn't on {target.name}.")
        say(f"Discord Phoenix {phone.version_text(installed)} is on {target.name}", GOOD, "✓")
        return True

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
