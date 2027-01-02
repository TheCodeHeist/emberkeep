"""The full-screen menu."""

from __future__ import annotations

import subprocess
import time

from . import Failure, builds, desktop, selfupdate
from .paths import HOST_ARCH, save_config
from .ui import BAD, GOOD, MUTED, PALE, RED, WARN, banner, confirm, full_screen, page, paint, pause, read_key, say, show


def choose(header, items, index=0):
    """items: (value, label, note). Returns a value, or None for Esc/q."""
    while True:
        lines = header() + [""]
        for i, (_, label, note) in enumerate(items):
            active = i == index
            pointer = paint("❯", RED, bold=True) if active else " "
            number = paint(str(i + 1), MUTED)
            lines.append(f"  {pointer} {number}  " + paint(f"{label:<30}", PALE if active else MUTED, active) + paint(note, MUTED))
        lines += ["", "  " + paint("↑↓ move   Enter select   q quit", MUTED)]
        show(banner(len(lines)) + lines)
        key = read_key()
        if key in ("up", "k"):
            index = (index - 1) % len(items)
        elif key in ("down", "j"):
            index = (index + 1) % len(items)
        elif key == "enter":
            return items[index][0]
        elif key.isdigit() and 0 < int(key) <= len(items):
            return items[int(key) - 1][0]
        elif key in ("q", "esc"):
            return None


def form(title, fields, values, button, note):
    """fields: () -> [(key, label, choices)], where choices None means free text."""
    index = 0
    while True:
        current = fields()
        for key, _, choices in current:
            if choices is not None and values.get(key) not in choices:
                values[key] = next(iter(choices))
        index = min(index, len(current))
        lines = ["  " + paint(title, PALE, bold=True), ""]
        for i, (key, label, choices) in enumerate(current):
            active = i == index
            pointer = paint("❯", RED, bold=True) if active else " "
            text = values[key] + ("▏" if active else "") if choices is None else choices[values[key]]
            if active and choices is not None:
                text = paint("‹ ", RED) + paint(text, PALE, bold=True) + paint(" ›", RED)
            else:
                text = "  " + paint(text, PALE)
            lines.append(f"  {pointer} " + paint(f"{label:<18}", PALE if active else MUTED) + text)
        active = index == len(current)
        lines += ["", "  " + (paint(f"❯ {button}", RED, bold=True) if active else paint(f"  {button}", MUTED)), ""]
        lines += ["  " + paint(line, MUTED) for line in note(values)]
        lines += ["", "  " + paint("↑↓ move   ←→ change   Enter next/build   Esc back", MUTED)]
        show(banner(len(lines)) + lines)

        key = read_key()
        name, _, choices = current[index] if not active else (None, None, {})
        if key == "esc":
            return False
        if key == "up":
            index = (index - 1) % (len(current) + 1)
        elif key == "down":
            index = (index + 1) % (len(current) + 1)
        elif key == "enter":
            if active:
                return True
            index += 1
        elif name and choices is None:
            if key == "backspace":
                values[name] = values[name][:-1]
            elif len(key) == 1 and key.isprintable():
                values[name] += key
        elif name and key in ("left", "right", " "):
            keys = list(choices)
            values[name] = keys[(keys.index(values[name]) + (-1 if key == "left" else 1)) % len(keys)]


class App:
    def __init__(self, manager):
        self.manager = manager
        self.options = manager.patcher.options()
        self.newer = selfupdate.available()
        self.updated = False

    @property
    def config(self):
        return self.manager.config

    def header(self):
        installed, latest = self.manager.installed, self.manager.latest
        if latest is None:
            status = paint("couldn't check for a newer build", WARN)
        elif installed == latest:
            status = paint("up to date", GOOD)
        else:
            status = paint(f"{latest} available", WARN)
        patcher = self.manager.patcher
        rows = [
            ("Patcher", paint(patcher.sync_text, patcher.sync_color)),
            ("Phoenix", paint(installed or "not installed", PALE) + "  " + status),
        ]
        if self.manager.phone_text:
            rows.append(("Phone", paint(self.manager.phone_text, self.manager.phone_color)))
        return ["  " + paint(f"{label:<11}", MUTED) + value for label, value in rows]

    def update(self):
        page("Update Discord Phoenix" if self.manager.installed else "Install Discord Phoenix")
        force = False
        if self.manager.latest and self.manager.installed == self.manager.latest:
            force = confirm("You already have the latest build. Rebuild it anyway?", default=False)
            if not force:
                return False
            print()
        self.manager.update(force=force)
        self.manager.update_known_phones()
        self.manager.check_phone()
        return True

    def phone(self):
        def pick(phones):
            items = [(each, each.name, each.serial) for each in phones]
            chosen = choose(lambda: ["  " + paint("Which phone?", PALE, bold=True)], items)
            page("Phone app")
            return chosen

        page("Phone app")
        self.manager.update_phone(pick=pick)
        self.manager.check_phone()
        return True

    def desktop(self):
        values = {
            "system": "linux",
            "arch": HOST_ARCH,
            "experiments": "on" if self.config["experiments"] else "off",
            "finish": "both" if self.config["keep_zip"] else "install",
        }

        def fields():
            finish = {"zip": "Save the ZIP"}
            if (values["system"], values["arch"]) == ("linux", HOST_ARCH):
                finish = {"install": "Install it", "both": "Install it and keep the ZIP", "zip": "Only save the ZIP"}
            return [
                ("system", "Operating system", self.options["platforms"]),
                ("arch", "Architecture", self.options["desktopArch"]),
                ("experiments", "Experiments", {"on": "Enabled", "off": "Disabled"}),
                ("finish", "When finished", finish),
            ]

        def note(current):
            storage = self.manager.storage
            if current["finish"] == "zip":
                return [f"The ZIP goes in {storage.exports}"]
            return [f"The new build goes in {storage.app}"]

        if not form("Custom desktop build", fields, values, "Build", note):
            return False
        experiments = values["experiments"] == "on"
        if values["finish"] != "zip":
            self.config.update(experiments=experiments, keep_zip=values["finish"] == "both")
            save_config(self.config)
        page("Custom desktop build")
        storage = self.manager.storage
        builds.build_desktop(storage, self.manager.patcher, values["system"], values["arch"], experiments, values["finish"])
        if values["finish"] != "zip":
            self.manager.integrate()
        return True

    def android(self):
        keys = {"shared": "Shared key (same as the website)"} if builds.shared_key(self.manager.patcher) else {}
        keys["local"] = "Local key (only on this PC)"
        values = self.manager.android_choice(self.options)

        def fields():
            return [
                ("arch", "Architecture", self.options["androidArch"]),
                ("density", "Screen density", self.options["densities"]),
                ("language", "Language", self.options["languages"]),
                ("package", "Package name", None),
                ("key", "Signing key", keys),
            ]

        def note(current):
            line = {
                "shared": "Anyone can sign with the shared key, so it's less secure.",
                "local": "Keep this key: without it, you can't update the app in place.",
            }[current["key"]]
            where = f"The APK goes in {self.manager.storage.exports}"
            return [line, "Changing key means uninstalling the app on your phone first.", where]

        if not form("Android APK", fields, values, "Build", note):
            return False
        self.config["android"] = dict(values)
        save_config(self.config)
        page("Android APK")
        builds.build_android(self.manager.storage, self.manager.patcher, values)
        return True

    def launch(self):
        page("Launch Discord Phoenix")
        self.manager.launch()
        time.sleep(1.5)
        return False

    def rollback(self):
        page("Roll back")
        self.manager.rollback()
        return True

    def settings(self):
        values = {key: "on" if self.config[key] else "off" for key in ("experiments", "keep_zip", "review_updates", "phone")}
        values["autostart"] = "on" if desktop.autostarts() else "off"
        installed = self.manager.installed

        def fields():
            autostart = [("autostart", "Open at login", {"on": "Yes", "off": "No"})] if installed else []
            phone = [("phone", "Phone app", {"on": "Update it with this PC", "off": "Only when I choose it"})]
            return autostart + [
                ("experiments", "Experiments", {"on": "Enabled", "off": "Disabled"}),
                ("keep_zip", "ZIP after install", {"on": "Keep it", "off": "Delete it"}),
                ("review_updates", "Patcher updates", {"on": "Ask me first", "off": "Apply automatically"}),
            ] + phone * (self.config["phone"] is not None)

        def note(_):
            return [f"Files are stored in {self.manager.storage.root}", "To move them, run: emberkeep move FOLDER"]

        if form("Settings", fields, values, "Save", note):
            autostart = values.pop("autostart") == "on"
            if self.config["phone"] is None:
                del values["phone"]
            self.config.update({key: value == "on" for key, value in values.items()})
            save_config(self.config)
            self.manager.check_phone()
            if autostart != desktop.autostarts():
                self.manager.set_autostart(autostart)
        return False

    def check(self):
        page("Check for updates")
        self.manager.prepare()
        self.options = self.manager.patcher.options()
        self.manager.refresh()
        self.newer = selfupdate.available()
        time.sleep(0.8)
        return False

    def update_self(self):
        page("Update Emberkeep")
        self.updated = selfupdate.update()
        return False

    def menu_items(self):
        installed, latest = self.manager.installed, self.manager.latest
        note = "already up to date" if latest and installed == latest else f"get {latest}" if latest else ""
        items = [
            (self.update, "Update Discord Phoenix" if installed else "Install Discord Phoenix", note),
            (self.desktop, "Custom desktop build…", "choose OS, architecture, Experiments"),
            (self.android, "Android APK…", "choose device, package, signing key"),
            (self.phone, "Update phone app" if self.config["phone"] is not None else "Install on my phone", "over USB or Wi-Fi"),
        ]
        if installed:
            items.append((self.launch, "Launch Discord Phoenix", ""))
        if self.manager.storage.previous.exists():
            version = builds.build_info(self.manager.storage.previous).get("version", "")
            items.append((self.rollback, "Roll back", f"to {version}" if version else ""))
        items.append((self.check, "Check for updates", ""))
        items.append((self.settings, "Settings…", ""))
        if self.newer:
            items.append((self.update_self, "Update Emberkeep", self.newer.amount))
        return items + [(None, "Quit", "")]

    def run(self):
        action = None
        while True:
            items = self.menu_items()
            index = next((i for i, item in enumerate(items) if action and item[0] == action), 0)
            action = choose(self.header, items, index)
            if action is None:
                return
            try:
                wait = action()
            except Failure as error:
                print()
                say(str(error), BAD, "✗")
                wait = True
            except (OSError, subprocess.SubprocessError) as error:
                print()
                say(f"Something went wrong: {error}", BAD, "✗")
                wait = True
            except KeyboardInterrupt:
                print("\n")
                say("Cancelled", WARN, "✗")
                wait = True
            if self.updated:
                return
            if wait:
                pause()


def run(manager):
    with full_screen():
        page("Starting up")
        manager.prepare()
        app = App(manager)
        manager.refresh()
        time.sleep(0.6)
        app.run()
    if app.updated:
        selfupdate.restart()
