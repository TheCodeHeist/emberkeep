"""Building Phoenix and swapping builds in and out of place."""

from __future__ import annotations

import json
import os
import shutil
import signal
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

from . import Failure
from .desktop import LAUNCHER
from .paths import HOST_ARCH, WORK_PREFIX, Storage
from .phone import version_text
from .ui import GOOD, MUTED, PALE, WARN, bar, confirm, paint, say, size

BUILD_INFO = ".phoenix-build.json"
SPACE_NEEDED = 3 * 1024**3


def build_info(folder):
    try:
        info = json.loads((folder / BUILD_INFO).read_text())
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def installed_version(storage):
    if not (storage.app / LAUNCHER).exists():
        return None
    return build_info(storage.app).get("version", "unknown")


def running_processes(storage):
    prefix = f"{os.path.realpath(storage.app)}/"
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if os.readlink(entry / "exe").startswith(prefix):
                    found.append(int(entry.name))
            except OSError:
                pass
    return found


def ask_to_close(storage, assume=False):
    """True if Phoenix isn't running, or the person agrees to it being closed."""
    question = "Discord Phoenix is open and will be closed. Continue?"
    return not running_processes(storage) or confirm(question, assume=assume)


def close_app(storage):
    if not running_processes(storage):
        return
    say("Closing Discord Phoenix…")
    for sig, wait in ((signal.SIGTERM, 8), (signal.SIGKILL, 3)):
        for pid in running_processes(storage):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + wait
        while running_processes(storage):
            if time.monotonic() > deadline:
                break
            time.sleep(0.2)
        else:
            return
    raise Failure("Discord Phoenix wouldn't close. Quit it and try again.")


def extract(archive, destination):
    """Unpack with permissions, which zipfile.extractall would drop."""
    with zipfile.ZipFile(archive) as bundle:
        entries = [entry for entry in bundle.infolist() if not entry.is_dir()]
        total, done = sum(entry.file_size for entry in entries) or 1, 0
        for entry in entries:
            parts = Path(entry.filename).parts
            if entry.filename.startswith("/") or ".." in parts:
                raise Failure(f"Unsafe path in the ZIP: {entry.filename}")
            path = destination.joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(entry) as source, open(path, "wb") as output:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
                    done += len(chunk)
                    bar(done, total, "Unpacking the ZIP")
            path.chmod((entry.external_attr >> 16) & 0o777 or 0o644)
    print()


@contextmanager
def uninterrupted():
    """Hold off Ctrl+C and window closing while folders are being swapped."""
    signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    before = {sig: signal.signal(sig, signal.SIG_IGN) for sig in signals}
    try:
        yield
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)


def move_all(steps):
    """Do several renames, undoing the finished ones if any of them fails."""
    done = []
    with uninterrupted():
        try:
            for source, destination in steps:
                if source.exists():
                    source.rename(destination)
                    done.append((source, destination))
        except OSError:
            for source, destination in reversed(done):
                destination.rename(source)
            raise


def install_archive(storage, archive, version, experiments, work):
    """Swap a new build in, keeping the one it replaces."""
    staging = work / "app"
    extract(archive, staging)
    hosts = (staging / "bin" / name for name in ("discord-phoenix", "DiscordDevelopment"))
    if not os.access(staging / LAUNCHER, os.X_OK) or not any(os.access(host, os.X_OK) for host in hosts):
        raise Failure("The new build is missing its launcher, so your current install was left alone.")
    info = {"version": version, "experiments": experiments, "built": time.strftime("%Y-%m-%d %H:%M")}
    (staging / BUILD_INFO).write_text(json.dumps(info, indent=2) + "\n")
    close_app(storage)
    replaced = [(storage.previous, work / "older"), (storage.app, storage.previous)] if storage.app.exists() else []
    move_all([*replaced, (staging, storage.app)])


def rollback(storage):
    """Trade places between the current and previous builds."""
    close_app(storage)
    with workspace(storage, space=0) as work:
        move_all([(storage.app, work / "app"), (storage.previous, storage.app), (work / "app", storage.previous)])


@contextmanager
def workspace(storage, space=SPACE_NEEDED):
    """A scratch folder inside storage, so the final swap is a plain rename."""
    storage.create()
    free = shutil.disk_usage(storage.root).free
    if free < space:
        raise Failure(f"A build needs about {size(space)} free in {storage.root}, but only {size(free)} is left.")
    path = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=storage.root))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def export(storage, path, name):
    storage.exports.mkdir(exist_ok=True)
    return Path(shutil.move(path, storage.exports / name))


def build_desktop(storage, patcher, system, arch, experiments, finish, assume=False):
    """finish is "install", "both" (also keep the ZIP) or "zip"."""
    installing = finish != "zip"
    if installing and (system, arch) != ("linux", HOST_ARCH):
        raise Failure("Only a Linux build for this PC's architecture can be installed here.")
    if installing and not ask_to_close(storage, assume):
        return False
    filename, version = patcher.latest(system, arch)
    say(f"Building Phoenix {paint(version, PALE, bold=True)} for {system} {arch}")
    started = time.monotonic()
    saved = None
    with workspace(storage) as work:
        archive = work / filename
        arguments = ["--platform", system, "--architecture", arch, "--output", str(archive)]
        warnings = patcher.build("patchDesktop.ts", arguments + ["--no-experiments"] * (not experiments), work)
        if installing:
            install_archive(storage, archive, version, experiments and not warnings, work)
        if finish != "install":
            saved = export(storage, archive, filename)
    if installing:
        say(f"Discord Phoenix {version} is installed", GOOD, "✓")
        if storage.previous.exists():
            say(paint("The old version is kept in case you need to roll back.", MUTED))
    if saved:
        say(f"Saved {saved} ({size(saved.stat().st_size)})", GOOD, "✓")
    for warning in warnings:
        say(warning, WARN, "!")
    if system == "osx":
        say("Patching breaks Discord's signature, so macOS may refuse to open it.", WARN, "!")
    say(paint(f"Took {time.monotonic() - started:.0f} seconds", MUTED))
    return True


def shared_key(patcher):
    path = patcher.path / "src/web/workers/browser-signing-key.json"
    return path if path.is_file() else None


def apk_record(storage, package):
    """Notes on how a saved APK was built, kept beside it."""
    return storage.exports / f".{package}.json"


def saved_apk(storage, patcher, choice, version):
    """An APK that's already exactly what a new build would give, if there is one."""
    apk = storage.exports / f"{choice['package']}.apk"
    try:
        record = json.loads(apk_record(storage, choice["package"]).read_text())
        wanted = {**choice, "version": version, "patcher": patcher.commit(), "size": apk.stat().st_size}
    except (OSError, ValueError):
        return None
    return apk if record == wanted else None


def build_android(storage, patcher, choice):
    version = patcher.latest_android()
    say(f"Building Phoenix {paint(version_text(version), PALE, bold=True)} for Android")
    record = apk_record(storage, choice["package"])
    with workspace(storage) as work:
        apk = work / "phoenix.apk"
        arguments = ["--architecture", choice["arch"], "--density", choice["density"], "--language", choice["language"]]
        arguments += [f"--package={choice['package']}", "--output", str(apk)]
        if choice["key"] == "shared":
            arguments += ["--key", str(shared_key(patcher))]
        patcher.build("patchAndroid.ts", arguments, work)
        record.unlink(missing_ok=True)
        saved = export(storage, apk, choice["package"] + ".apk")
    details = {**choice, "version": version, "patcher": patcher.commit(), "size": saved.stat().st_size}
    record.write_text(json.dumps(details, indent=2) + "\n")
    say(f"Saved {saved} ({size(saved.stat().st_size)})", GOOD, "✓")
    return saved


def relocate(storage, destination):
    """Move everything in storage to another folder, which may be on another disk."""
    target = Storage(Storage.check(destination))
    if target.root == storage.root:
        raise Failure("It's already there.")
    if storage.root in target.root.parents:
        raise Failure("The new folder can't be inside the current one.")
    if target.root.exists() and any(item.name != ".emberkeep" for item in target.root.iterdir()):
        raise Failure(f"{target.root} already holds another Emberkeep install.")
    used = sum(path.lstat().st_size for path in storage.root.rglob("*") if path.is_file() and not path.is_symlink())
    target.create()
    if target.root.stat().st_dev != storage.root.stat().st_dev and shutil.disk_usage(target.root).free < used * 1.05:
        raise Failure(f"The new folder needs {size(used)} free.")
    close_app(storage)
    parts = [(getattr(storage, name), getattr(target, name)) for name in ("patcher", "app", "previous", "exports")]
    parts = [(old, new) for old, new in parts if old.exists()]
    try:
        for old, new in parts:
            shutil.copytree(old, new, symlinks=True) if target.root.stat().st_dev != old.stat().st_dev else old.rename(new)
    except BaseException:
        for old, new in parts:
            if new.exists():
                shutil.rmtree(new) if old.exists() else new.rename(old)
        raise
    target.remember()
    for old, _ in parts:
        shutil.rmtree(old, ignore_errors=True)
    (storage.root / ".emberkeep").unlink(missing_ok=True)
    try:
        storage.root.rmdir()
    except OSError:
        pass
    return target
