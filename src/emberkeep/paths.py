"""Every location Emberkeep reads or writes. uninstall.sh mirrors this file."""

from __future__ import annotations

import fcntl
import json
import os
import platform
from pathlib import Path

from . import Failure


def _xdg(variable, fallback):
    value = os.environ.get(variable, "")
    return Path(value) if os.path.isabs(value) else Path.home() / fallback


DATA_HOME = _xdg("XDG_DATA_HOME", ".local/share")
CONFIG_HOME = _xdg("XDG_CONFIG_HOME", ".config")
CONFIG_DIR = CONFIG_HOME / "emberkeep"
CONFIG_FILE = CONFIG_DIR / "config.json"
LOCATION_FILE = CONFIG_DIR / "location"
CUSTOM_ICON = CONFIG_DIR / "phoenix-icon"

PROGRAM = DATA_HOME / "emberkeep" / "program"
INSTALLED_COMMIT = PROGRAM / "commit"
DEFAULT_STORAGE = DATA_HOME / "emberkeep" / "storage"
COMMAND = Path.home() / ".local" / "bin" / "emberkeep"
APPLICATIONS = DATA_HOME / "applications"
MANAGER_ENTRY = APPLICATIONS / "emberkeep.desktop"
PHOENIX_ENTRY = APPLICATIONS / "emberkeep-phoenix.desktop"
AUTOSTART_ENTRY = CONFIG_HOME / "autostart" / "emberkeep-phoenix.desktop"
ICON = DATA_HOME / "icons" / "hicolor" / "scalable" / "apps" / "emberkeep.svg"

# Proves a storage folder is ours before anything in it is deleted.
STORAGE_MARKER = ".emberkeep"
WORK_PREFIX = ".work-"
HOST_ARCH = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())


class Storage:
    """The movable folder holding the patcher, the builds and anything exported."""

    def __init__(self, root):
        self.root = Path(root)
        self.patcher = self.root / "patcher"
        self.app = self.root / "app"
        self.previous = self.root / "previous"
        self.exports = self.root / "exports"

    @classmethod
    def current(cls):
        try:
            saved = LOCATION_FILE.read_text().strip()
        except FileNotFoundError:
            saved = ""
        return cls(saved or DEFAULT_STORAGE)

    @staticmethod
    def check(path):
        """Validate a folder someone chose for storage."""
        path = Path(path).expanduser()
        path = Path(os.path.abspath(path))
        if "\n" in str(path):
            raise Failure("The storage path can't contain a line break.")
        if path == PROGRAM or PROGRAM in path.parents or path in PROGRAM.parents:
            raise Failure(f"{path} is used by Emberkeep itself. Choose another folder.")
        if path.exists():
            if not path.is_dir():
                raise Failure(f"{path} is not a folder.")
            if any(path.iterdir()) and not (path / STORAGE_MARKER).exists():
                raise Failure(f"{path} already has files in it. Choose an empty or new folder.")
        return path

    def create(self):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / STORAGE_MARKER).touch()

    def remember(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        LOCATION_FILE.write_text(f"{self.root}\n")


DEFAULTS = {"experiments": True, "keep_zip": False, "review_updates": True, "autostart_asked": False, "android": {}, "phone": None}


def load_config():
    try:
        saved = json.loads(CONFIG_FILE.read_text())
    except (OSError, ValueError):
        saved = {}
    return {**DEFAULTS, **(saved if isinstance(saved, dict) else {})}


def save_config(config):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config, indent=2) + "\n")


def lock():
    """Stop two copies working at once. Hold on to the result to keep the lock."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    handle = open(CONFIG_DIR / "lock", "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise Failure("Emberkeep is already running in another window.") from None
    return handle
