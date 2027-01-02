"""Finding phones with adb, and putting Phoenix on them."""

from __future__ import annotations

import re
import shlex
import shutil
from pathlib import Path

from . import Failure
from .ui import spin

NOT_READY = {
    "unauthorized": "Your phone hasn't allowed this PC yet. Unlock it and accept the USB debugging question.",
    "authorizing": "Your phone hasn't allowed this PC yet. Unlock it and accept the USB debugging question.",
    "no permissions": "This PC isn't allowed to use your phone over USB. Unplug it, plug it in again and choose file transfer.",
}
NOT_FOUND = (
    "No phone found. Turn on USB debugging in your phone's Developer options, then plug it in."
    " To use Wi-Fi instead, see the README."
)
INSTALL_ERRORS = {
    "INSTALL_FAILED_UPDATE_INCOMPATIBLE": (
        "The app on your phone was signed with a different key. Choose the other signing key under Android APK in the menu,"
        " or uninstall the app from your phone first, which signs you out of it."
    ),
    "INSTALL_FAILED_USER_RESTRICTED": (
        "Your phone refused the install. Unlock it and accept the question it shows."
        " Xiaomi, Redmi and POCO phones also need “Install via USB” turned on in Developer options."
    ),
    "INSTALL_FAILED_VERIFICATION_FAILURE": "Your phone's own app check, such as Play Protect, blocked the install.",
    "INSTALL_FAILED_INSUFFICIENT_STORAGE": "Your phone doesn't have enough free space.",
    "INSTALL_FAILED_VERSION_DOWNGRADE": "Your phone already has a newer version, and Android doesn't allow going back.",
    "INSTALL_FAILED_OLDER_SDK": "Your phone's Android version is too old for this build.",
    "INSTALL_FAILED_NO_MATCHING_ABIS": "This build is for a different processor. Change the architecture under Android APK in the menu.",
}


def version_text(code):
    """Discord numbers its Android builds like 361204, for alpha 4 of version 361."""
    return f"{code // 1000}.{code % 100}" if code >= 100000 else str(code)


def find_adb():
    return shutil.which("adb") or shutil.which("adb", path=str(Path.home() / "Android/Sdk/platform-tools"))


class Phone:
    def __init__(self, adb, serial, name):
        self.adb, self.serial, self.name = adb, serial, name

    def run(self, *args, label="Checking your phone…", timeout=30):
        return spin(label, [self.adb, "-s", self.serial, *args], timeout=timeout)

    def ask(self, *args):
        status, out, err = self.run("shell", *args)
        if status:
            raise Failure(f"Lost contact with {self.name}: {(err or out or 'unknown error').splitlines()[-1]}")
        return out

    def version(self, package):
        """The installed build number, or None if the app isn't there."""
        match = re.search(r"\bversionCode=(\d+)", self.ask("dumpsys", "package", shlex.quote(package)))
        return int(match.group(1)) if match else None

    def architectures(self, supported):
        """What its processor can run, best first, in the patcher's spelling."""
        names = self.ask("getprop", "ro.product.cpu.abilist").strip().replace("-", "_").split(",")
        names = [name for name in names if name in supported]
        if not names:
            raise Failure(f"Phoenix doesn't support the processor in {self.name}.")
        return names

    def display(self, languages):
        """The closest screen density and language the patcher offers."""
        densities = re.findall(r"\d+", self.ask("wm", "density"))
        locale = self.ask("getprop", "persist.sys.locale") or self.ask("getprop", "ro.product.locale")
        language = re.split(r"[-_]", locale.strip())[0]
        return {
            "density": "hdpi" if densities and int(densities[-1]) < 320 else "xxhdpi",
            "language": language if language in languages else "en",
        }

    def install(self, apk):
        """Update the app in place, which keeps its data and login."""
        status, out, err = self.run(
            "install", "-r", str(apk), label="Installing. Keep your phone unlocked and accept if it asks…", timeout=900
        )
        text = f"{out}\n{err}"
        # Older versions of adb exit with 0 even when the install fails.
        if not status and "Success" in text:
            return
        for code, reason in INSTALL_ERRORS.items():
            if code in text:
                raise Failure(reason)
        raise Failure("Your phone didn't install it: " + (text.strip().splitlines() or ["unknown error"])[-1])


def unique(phones):
    """Drop repeats, because a phone on both USB and Wi-Fi is listed twice."""
    if len(phones) < 2:
        return phones
    seen = {}
    for phone in phones:
        seen.setdefault(phone.ask("getprop", "ro.serialno") or phone.serial, phone)
    return list(seen.values())


def connected(hint=""):
    """Returns the phones ready to use, and why there are none if the list is empty."""
    adb = find_adb()
    if not adb:
        raise Failure("adb is needed to reach your phone." + hint)
    status, out, err = spin("Looking for your phone…", [adb, "devices", "-l"], timeout=30)
    if status:
        raise Failure("adb didn't start: " + (err.splitlines() or ["unknown error"])[-1])
    ready, problem = [], NOT_FOUND
    for line in out.splitlines():
        match = re.match(r"(\S.*?)\s+(device|unauthorized|authorizing|offline|no permissions)(?:\s+(.*))?$", line)
        if not match:
            continue
        serial, state, details = match.groups()
        if state == "device":
            model = re.search(r"\bmodel:(\S+)", details or "")
            ready.append(Phone(adb, serial, model.group(1).replace("_", " ") if model else serial))
        else:
            problem = NOT_READY.get(state, "Your phone isn't responding. Unplug it and plug it in again.")
    return ready, problem
