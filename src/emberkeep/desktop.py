"""Application menu entries and icons."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import Failure, paths

LAUNCHER = "DiscordDevelopment"


def quote(path):
    """Quote a path for an Exec line, following the Desktop Entry spec."""
    text = str(path).replace("\\", "\\\\")
    for char in '"`$':
        text = text.replace(char, "\\" + char)
    # Exec values are unescaped twice: once as a string, once as an argument.
    return '"' + text.replace("\\", "\\\\").replace("%", "%%") + '"'


def entry(name, comment, command, icon, categories, extra=""):
    icon = str(icon).replace("\\", "\\\\")
    return (
        f"[Desktop Entry]\nType=Application\nName={name}\nComment={comment}\n"
        f"Exec={command}\nIcon={icon}\nCategories={categories}\n{extra}"
    )


def refresh():
    for command in (["update-desktop-database", "-q", str(paths.APPLICATIONS)], ["kbuildsycoca6"]):
        if shutil.which(command[0]):
            subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def phoenix_entry(storage, extra=""):
    custom = next(iter(sorted(paths.CONFIG_DIR.glob(paths.CUSTOM_ICON.name + ".*"))), None)
    return entry(
        "Discord Phoenix", "Unofficial patched build, managed by Emberkeep",
        quote(storage.app / LAUNCHER), custom or "emberkeep", "Network;InstantMessaging;", "Terminal=false\n" + extra,
    )


def set_autostart(storage, enabled):
    """Open Phoenix at login, using the standard freedesktop autostart folder."""
    if not enabled:
        paths.AUTOSTART_ENTRY.unlink(missing_ok=True)
        return
    if not (storage.app / LAUNCHER).exists():
        raise Failure("Discord Phoenix isn't installed yet. Run: emberkeep install")
    paths.AUTOSTART_ENTRY.parent.mkdir(parents=True, exist_ok=True)
    paths.AUTOSTART_ENTRY.write_text(phoenix_entry(storage))


def autostarts():
    return paths.AUTOSTART_ENTRY.exists()


def install_entries(storage):
    """Write the menu entries, and refresh the autostart one if it's turned on."""
    paths.APPLICATIONS.mkdir(parents=True, exist_ok=True)
    paths.ICON.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).parent / "data" / "emberkeep.svg", paths.ICON)
    paths.MANAGER_ENTRY.write_text(
        entry("Emberkeep", "Install and update Discord Phoenix", quote(paths.COMMAND), "emberkeep", "Utility;", "Terminal=true\n")
    )
    if (storage.app / LAUNCHER).exists():
        paths.PHOENIX_ENTRY.write_text(phoenix_entry(storage))
        if autostarts():
            set_autostart(storage, True)
    else:
        paths.PHOENIX_ENTRY.unlink(missing_ok=True)
    refresh()


def set_icon(source, storage):
    """Use the person's own image for the Phoenix entry, or None for the default."""
    if source is not None:
        source = Path(source).expanduser()
        if source.suffix.lower() not in (".png", ".svg"):
            raise Failure("The icon needs to be a PNG or SVG file.")
        if not source.is_file():
            raise Failure(f"There's no file at {source}")
        data = source.read_bytes()
    for old in paths.CONFIG_DIR.glob(paths.CUSTOM_ICON.name + ".*"):
        old.unlink()
    if source is not None:
        paths.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        paths.CUSTOM_ICON.with_suffix(source.suffix.lower()).write_bytes(data)
    install_entries(storage)
