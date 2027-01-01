"""End-to-end tests in a throwaway home folder, using a fake patcher."""

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

DOWNLOAD = """
import { readFileSync } from "node:fs";
export const platforms = { linux: "Linux", win: "Windows" };
export const architectures = { x64: "x64", arm64: "ARM64" };
export async function getDesktopPackage(platform, arch) {
    const version = readFileSync(process.env.FAKE + "/version", "utf8").trim();
    return { filename: `discord-phoenix-${version}-${platform}-${arch}.zip` };
}
"""
PATCH = """
import { copyFileSync, existsSync } from "node:fs";
if (existsSync(process.env.FAKE + "/fail")) {
    console.error("Discord's desktop manifest returned HTTP 500.");
    process.exit(1);
}
copyFileSync(process.env.FAKE + "/build.zip", process.argv[process.argv.indexOf("--output") + 1]);
"""
SPLITS = """
import { readFileSync } from "node:fs";
export const architectures = { arm64_v8a: "ARM64", x86_64: "x86-64" };
export const densities = { hdpi: "HDPI", xxhdpi: "XXHDPI" };
export const languages = { en: "English", de: "Deutsch" };
export async function latestAlpha() {
    return Number(readFileSync(process.env.FAKE + "/android-version", "utf8"));
}
"""
PATCH_ANDROID = """
import { appendFileSync, writeFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { latestAlpha } from "../src/android/splits.ts";
const names = ["architecture", "density", "language", "package", "output", "key"];
const { values } = parseArgs({ options: Object.fromEntries(names.map(name => [name, { type: "string" }])) });
const apk = JSON.stringify({ ...values, version: await latestAlpha() });
writeFileSync(values.output, apk, { flag: "wx" });
appendFileSync(process.env.FAKE + "/android-builds", apk + "\\n");
"""
# Stands in for adb. phones.json holds each phone's properties and installed apps.
ADB = """#!/usr/bin/env python3
import json, os, sys
store = os.environ["FAKE"] + "/phones.json"
phones = json.load(open(store))
args = sys.argv[1:]
if args == ["devices", "-l"]:
    print("List of devices attached")
    for serial, phone in phones.items():
        print(f"{serial:<22} {phone['state']} product:x model:{phone['model']} device:x transport_id:1")
    sys.exit()
assert args[0] == "-s", args
phone, args = phones[args[1]], args[2:]
if args[0] == "install":
    assert args[1] == "-r", args
    apk = json.load(open(args[2]))
    installed = phone["apps"].get(apk["package"])
    error = phone.get("error")
    if installed and installed.get("key") != apk.get("key"):
        error = "INSTALL_FAILED_UPDATE_INCOMPATIBLE"
    if error:
        sys.exit(f"adb: failed to install {args[2]}: Failure [{error}: details]")
    phone["apps"][apk["package"]] = apk
    json.dump(phones, open(store, "w"))
    print("Performing Streamed Install\\nSuccess")
elif args[1:3] == ["dumpsys", "package"]:
    app = phone["apps"].get(args[3])
    print(f"Packages:\\n    versionCode={app['version']} minSdk=24 targetSdk=35" if app else f"Unable to find package: {args[3]}")
elif args[1] == "getprop":
    print(phone.get(args[2], ""))
elif args[1:] == ["wm", "density"]:
    print(f"Physical density: {phone['density']}")
else:
    sys.exit(f"unexpected: {args}")
"""


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class EndToEnd(unittest.TestCase):
    def setUp(self):
        # A space and quotes in the path catch most quoting mistakes.
        self.root = Path(tempfile.mkdtemp(prefix="ember keep's "))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.home, self.fake = self.root / "home", self.root / "fake"
        self.home.mkdir()
        self.fake.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
        self.env.update(
            HOME=str(self.home), FAKE=str(self.fake), EMBERKEEP_ALLOW_ROOT="1",
            EMBERKEEP_PATCHER_URL=str(self.fake / "upstream"), GIT_CONFIG_GLOBAL="/dev/null",
        )
        upstream = self.fake / "upstream"
        (upstream / "scripts").mkdir(parents=True)
        (upstream / "src/desktop").mkdir(parents=True)
        (upstream / "scripts/patchDesktop.ts").write_text(PATCH)
        (upstream / "src/desktop/download.ts").write_text(DOWNLOAD)
        (upstream / "src/android").mkdir()
        (upstream / "src/web/workers").mkdir(parents=True)
        (upstream / "scripts/patchAndroid.ts").write_text(PATCH_ANDROID)
        (upstream / "src/android/splits.ts").write_text(SPLITS)
        (upstream / "src/android/manifest.ts").write_text('export const defaultPackage = "com.discord.phoenix";')
        (upstream / "src/web/workers/browser-signing-key.json").write_text("{}")
        (self.fake / "android-version").write_text("361204")
        self.git("init", "-q", "-b", "main")
        self.commit("First version")
        self.release("1.0.1")
        self.data = self.home / ".local/share"
        self.storage = self.data / "emberkeep/storage"
        self.autostart = self.home / ".config/autostart/emberkeep-phoenix.desktop"

    def git(self, *args):
        identity = ["-c", "user.name=Tester", "-c", "user.email=t@example.com"]
        subprocess.run(["git", *identity, *args], cwd=self.fake / "upstream", env=self.env, check=True)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def release(self, version, launcher=True):
        (self.fake / "version").write_text(version)
        with zipfile.ZipFile(self.fake / "build.zip", "w") as bundle:
            # A copy of the shell stands in for Discord. Copying `sleep` fails where coreutils is a single
            # program that picks its command by name, as on newer Ubuntu.
            files = {"version.txt": (version, 0o644), "bin/discord-phoenix": (Path(shutil.which("sh")).read_bytes(), 0o755)}
            if launcher:
                files["DiscordDevelopment"] = ('#!/bin/sh\nexec "$(dirname "$0")/bin/discord-phoenix" -c "while :; do sleep 1; done"\n', 0o755)
            for name, (content, mode) in files.items():
                info = zipfile.ZipInfo(name)
                info.external_attr = (0o100000 | mode) << 16
                bundle.writestr(info, content)

    def run_command(self, *command, code=0):
        result = subprocess.run(
            command, env=self.env, cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def install(self, *args, code=0):
        return self.run_command("sh", str(REPO / "install.sh"), "--yes", *args, code=code)

    def ember(self, *args, code=0):
        return self.run_command(str(self.home / ".local/bin/emberkeep"), *args, code=code)

    def version(self, folder="app"):
        return (self.storage / folder / "version.txt").read_text()

    def leftovers(self):
        return [str(path.relative_to(self.home)) for path in self.home.rglob("*") if not path.is_dir()]

    def test_install_and_uninstall_leave_nothing_behind(self):
        self.install()
        self.assertEqual(self.version(), "1.0.1")
        self.assertTrue(os.access(self.storage / "app/DiscordDevelopment", os.X_OK))
        self.assertFalse(list(self.storage.glob(".work-*")))
        self.assertTrue((self.data / "applications/emberkeep.desktop").exists())
        self.assertTrue((self.data / "applications/emberkeep-phoenix.desktop").exists())
        self.assertTrue(self.autostart.exists())
        self.assertIn("1.0.1", self.ember("status"))
        self.ember("uninstall", "--yes")
        self.assertEqual([path for path in self.leftovers() if "mimeinfo" not in path], [])
        self.assertFalse((self.data / "emberkeep").exists())

    def test_update_rollback_and_failed_builds(self):
        self.install()
        self.assertIn("already have the latest", self.ember("update", "--yes"))
        self.commit("Improve patching")
        self.release("1.0.2")
        self.assertIn("Improve patching", self.ember("update", "--yes"))
        self.assertEqual((self.version(), self.version("previous")), ("1.0.2", "1.0.1"))
        self.ember("rollback", "--yes")
        self.assertEqual((self.version(), self.version("previous")), ("1.0.1", "1.0.2"))

        (self.fake / "fail").touch()
        self.assertIn("HTTP 500", self.ember("update", "--yes", code=1))
        (self.fake / "fail").unlink()
        self.release("1.0.3", launcher=False)
        self.assertIn("missing its launcher", self.ember("update", "--yes", code=1))
        self.assertEqual((self.version(), self.version("previous")), ("1.0.1", "1.0.2"))
        self.assertFalse(list(self.storage.glob(".work-*")))

    def test_new_patcher_commits_need_approval(self):
        self.install()
        self.commit("Unreviewed change")
        self.release("1.0.2")
        self.assertIn("add --yes", self.ember("update", code=1))
        head = subprocess.check_output(["git", "log", "-1", "--format=%s"], cwd=self.storage / "patcher", text=True)
        self.assertEqual(head.strip(), "First version")

    def test_autostart_choice_is_remembered(self):
        self.install("--no-autostart")
        self.assertFalse(self.autostart.exists())
        self.release("1.0.2")
        self.ember("update", "--yes")
        self.assertFalse(self.autostart.exists())
        self.ember("autostart", "on")
        self.assertTrue(self.autostart.exists())
        self.ember("autostart", "off")
        self.assertFalse(self.autostart.exists())

    def test_custom_storage_and_move(self):
        self.storage = self.root / "big drive"
        self.install("--dir", str(self.storage))
        self.assertEqual(self.version(), "1.0.1")
        self.assertFalse((self.data / "emberkeep/storage").exists())
        self.storage = self.root / "new 100% $drive"
        self.ember("move", str(self.storage), "--yes")
        self.assertFalse((self.root / "big drive").exists())
        self.assertIn("new 100%% \\\\$drive/app", self.autostart.read_text())
        self.release("1.0.2")
        self.ember("update", "--yes")
        self.assertEqual(self.version(), "1.0.2")
        self.ember("uninstall", "--yes")
        self.assertFalse(self.storage.exists())

    def test_folders_that_are_not_ours_are_protected(self):
        documents = self.root / "documents"
        documents.mkdir()
        (documents / "essay.txt").write_text("mine")
        self.assertIn("already has files", self.install("--dir", str(documents), code=1))
        self.install()
        self.assertIn("already has files", self.ember("move", str(documents), "--yes", code=1))
        (self.home / ".config/emberkeep/location").write_text(f"{documents}\n")
        self.assertIn("Leaving", self.ember("uninstall", "--yes"))
        self.assertEqual((documents / "essay.txt").read_text(), "mine")

    def test_uninstall_keeps_exports_unless_purged(self):
        self.install()
        (self.storage / "exports").mkdir()
        (self.storage / "exports/phone.apk").write_text("apk")
        self.assertIn("still in", self.ember("uninstall", "--yes"))
        self.assertTrue((self.storage / "exports/phone.apk").exists())
        self.assertFalse((self.storage / "app").exists())
        self.install()
        self.ember("uninstall", "--yes", "--purge")
        self.assertFalse(self.storage.exists())

    def test_running_app(self):
        self.install()
        self.ember("launch")
        time.sleep(0.5)
        self.assertIn("is running", self.ember("uninstall", "--yes", code=1))
        self.assertTrue((self.storage / "app").exists())
        self.release("1.0.2")
        self.assertIn("Closing Discord Phoenix", self.ember("update", "--yes"))
        self.assertEqual(self.version(), "1.0.2")

    def test_reinstalling_keeps_builds_and_settings(self):
        self.install()
        settings = self.home / ".config/emberkeep/config.json"
        settings.write_text(json.dumps({"autostart_asked": True, "experiments": False}))
        self.install()
        self.assertFalse(json.loads(settings.read_text())["experiments"])
        self.assertEqual(self.version(), "1.0.1")

    def publish(self, commit, **compare):
        """Put a version of Emberkeep on a stand-in for GitHub. compare maps an installed commit to its answer."""
        site = self.fake / "github"
        if not site.exists():
            site.mkdir()
            server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(site)))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            url = f"http://127.0.0.1:{server.server_port}"
            self.env.update(EMBERKEEP_WEB_URL=url, EMBERKEEP_API_URL=url, no_proxy="127.0.0.1")
        api = site / "repos/TheCodeHeist/emberkeep"
        (api / "compare").mkdir(parents=True, exist_ok=True)
        (api / "commits").mkdir(exist_ok=True)
        (api / "commits/main").write_text(json.dumps({"sha": commit}))
        for installed, answer in compare.items():
            (api / f"compare/{installed.strip('_')}...main").write_text(json.dumps(answer))
        source = self.fake / "source"
        shutil.rmtree(source, ignore_errors=True)
        shutil.copytree(REPO / "src", source / "src", ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("install.sh", "uninstall.sh"):
            shutil.copy(REPO / name, source)
        (source / "src/published").write_text(commit)
        archives = site / "TheCodeHeist/emberkeep/archive"
        archives.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archives / f"{commit}.tar.gz", "w:gz") as bundle:
            bundle.add(source, f"emberkeep-{commit}")
        return source

    def commits(self, *shas, behind=0):
        entries = [{"sha": sha, "commit": {"message": "Better\x1b[2J menu\n\nMore", "author": {"name": "Tester"}}} for sha in shas]
        return {"ahead_by": len(shas), "behind_by": behind, "commits": entries}

    def test_self_update(self):
        old, new, program = "a" * 40, "b" * 40, self.data / "emberkeep/program"
        self.publish(new, **{f"_{old}": self.commits(new), f"_{new}": self.commits()})
        self.env["EMBERKEEP_COMMIT"] = old
        self.install()
        del self.env["EMBERKEEP_COMMIT"]
        self.assertIn("(aaaaaaa), 1 new commit:", self.ember("status"))
        self.assertIn("Emberkeep itself has 1 new commit.", self.ember("update", "--yes"))
        self.assertIn("add --yes", self.ember("self-update", code=1))
        self.assertFalse((program / "published").exists())
        self.assertIn("bbbbbbb  Tester: Better[2J menu", self.ember("self-update", "--yes"))
        self.assertEqual((program / "published").read_text(), new)
        self.assertEqual(self.version(), "1.0.1")
        self.assertIn("already have the latest Emberkeep (bbbbbbb)", self.ember("self-update"))
        self.assertNotIn("itself", self.ember("update", "--yes"))
        self.assertFalse(list((self.data / "emberkeep").glob(".install-*")))

    def test_self_update_problems_change_nothing(self):
        old, new, program = "a" * 40, "b" * 40, self.data / "emberkeep/program"
        source = self.publish(new, **{f"_{old}": self.commits(new, behind=2)})
        self.env["EMBERKEEP_COMMIT"] = old
        self.install()
        del self.env["EMBERKEEP_COMMIT"]
        archive = self.fake / f"github/TheCodeHeist/emberkeep/archive/{new}.tar.gz"
        (source / "src/emberkeep/cli.py").write_text("broken(")
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(source, "emberkeep")
        self.assertIn("wasn't updated", self.ember("self-update", "--yes", code=1))
        archive.unlink()
        self.assertIn("HTTP 404", self.ember("self-update", "--yes", code=1))
        self.assertIn("(aaaaaaa)", self.ember("status"))

        (program / "commit").write_text("c" * 40)
        self.publish(new)
        self.assertNotIn("new commit", self.ember("status"))
        output = self.ember("self-update", "--yes")
        self.assertIn("can't tell which is newer", output)
        self.assertEqual((program / "commit").read_text().strip(), new)

        self.env.update(EMBERKEEP_API_URL="http://127.0.0.1:9")
        self.assertIn("Couldn't reach GitHub", self.ember("self-update", code=1))
        self.assertIn("Installed  1.0.1", self.ember("status"))

    def test_custom_icon(self):
        self.install()
        picture = self.root / "logo.png"
        picture.write_bytes(b"png")
        self.ember("icon", str(picture))
        entry = (self.data / "applications/emberkeep-phoenix.desktop").read_text()
        self.assertIn("phoenix-icon.png", entry)
        self.ember("icon", "--default")
        self.assertIn("Icon=emberkeep\n", (self.data / "applications/emberkeep-phoenix.desktop").read_text())

    def connect(self, serial="USB1", **changes):
        """Plug in a phone, or change one that's already there."""
        adb = self.fake / "bin/adb"
        if not adb.exists():
            adb.parent.mkdir()
            adb.write_text(ADB)
            adb.chmod(0o755)
            self.env["PATH"] = f"{adb.parent}:{self.env['PATH']}"
        phones = self.phones() if (self.fake / "phones.json").exists() else {}
        fresh = {
            "state": "device", "model": "Pixel_7", "apps": {}, "density": 420, "ro.serialno": serial,
            "ro.product.cpu.abilist": "arm64-v8a,armeabi-v7a", "persist.sys.locale": "en-GB",
        }
        phones[serial] = {**phones.get(serial, fresh), **changes}
        (self.fake / "phones.json").write_text(json.dumps(phones))

    def phones(self):
        return json.loads((self.fake / "phones.json").read_text())

    def phone_app(self, serial="USB1"):
        return self.phones()[serial]["apps"].get("com.discord.phoenix")

    def android_builds(self):
        return len((self.fake / "android-builds").read_text().splitlines())

    def test_phone_install_and_update(self):
        self.install("--no-autostart")
        self.assertNotIn("Phone", self.ember("status"))
        self.connect()
        self.assertIn("add --yes", self.ember("phone", code=1))
        self.assertIsNone(self.phone_app())
        self.assertIn("Discord Phoenix 361.4 is on Pixel 7", self.ember("phone", "--yes"))
        app = self.phone_app()
        self.assertEqual((app["version"], app["architecture"], app["density"]), (361204, "arm64_v8a", "xxhdpi"))
        self.assertTrue(app["key"].endswith("browser-signing-key.json"))
        self.assertIn("already has the latest", self.ember("phone"))
        self.assertEqual(self.android_builds(), 1)

        (self.fake / "android-version").write_text("361205")
        self.assertIn("361.4 on Pixel 7, 361.5 available", self.ember("status"))
        self.assertIn("Discord Phoenix 361.5 is on Pixel 7", self.ember("update"))
        self.assertIn("361.5 on Pixel 7, up to date", self.ember("status"))
        self.ember("phone", "--force")
        self.assertEqual(self.android_builds(), 3)

    def test_phone_settings_follow_the_phone(self):
        self.install("--no-autostart")
        self.connect(**{"ro.product.cpu.abilist": "x86_64,arm64-v8a", "persist.sys.locale": "de-DE", "density": 240})
        self.ember("phone", "--yes")
        app = self.phone_app()
        self.assertEqual((app["architecture"], app["density"], app["language"]), ("arm64_v8a", "hdpi", "de"))
        self.connect("USB2", **{"ro.product.cpu.abilist": "x86_64"})
        self.ember("phone", "--yes", "--device", "USB2")
        self.assertEqual(self.phone_app("USB2")["architecture"], "x86_64")
        self.connect("USB3", **{"ro.product.cpu.abilist": "mips"})
        self.assertIn("doesn't support the processor", self.ember("phone", "--yes", "--device", "USB3", code=1))

    def test_failed_phone_installs_reuse_the_apk(self):
        self.install("--no-autostart")
        self.connect(error="INSTALL_FAILED_USER_RESTRICTED")
        self.assertIn("Install via USB", self.ember("phone", "--yes", code=1))
        self.connect(error=None)
        self.ember("phone", "--yes")
        self.assertEqual(self.android_builds(), 1)
        # A patcher fix makes the saved APK out of date, even for the same Discord version.
        self.connect(apps={})
        self.commit("Fix the Android patch")
        self.ember("phone", "--yes")
        self.assertEqual(self.android_builds(), 2)

    def test_phone_app_with_another_key_is_left_alone(self):
        self.install("--no-autostart")
        theirs = {"com.discord.phoenix": {"version": 361203, "key": "someone else's"}}
        self.connect(apps=theirs)
        self.assertIn("signed with a different key", self.ember("phone", code=1))
        self.assertEqual(self.phones()["USB1"]["apps"], theirs)

    def test_phones_that_are_missing_unready_or_ambiguous(self):
        self.install("--no-autostart")
        self.connect(state="unauthorized")
        self.assertIn("accept the USB debugging", self.ember("phone", code=1))
        self.connect(state="no permissions (user in plugdev group; are your udev rules wrong?); see [http://x]")
        self.assertIn("isn't allowed to use your phone", self.ember("phone", code=1))
        (self.fake / "phones.json").write_text("{}")
        self.assertIn("No phone found", self.ember("phone", code=1))
        # The same phone over USB and Wi-Fi counts once.
        self.connect()
        self.connect("192.168.1.5:5555", **{"ro.serialno": "USB1"})
        self.ember("phone", "--yes")
        self.connect("USB2", model="Galaxy_S24")
        self.assertIn("USB2  Galaxy S24", self.ember("phone", code=1))
        self.assertIn("isn't connected", self.ember("phone", "--device", "nope", code=1))

    def test_desktop_updates_work_without_the_phone(self):
        self.install("--no-autostart")
        self.connect()
        self.ember("phone", "--yes")
        (self.fake / "phones.json").write_text("{}")
        self.release("1.0.2")
        self.assertIn("isn't connected", self.ember("update", "--yes"))
        self.assertEqual(self.version(), "1.0.2")
        self.assertIn("not connected", self.ember("status"))
        self.connect(apps={"com.discord.phoenix": {"version": 361203, "key": "someone else's"}})
        self.assertIn("Phone not updated", self.ember("update", "--yes"))
        # A phone that never had Phoenix doesn't get it from an update.
        self.connect(apps={})
        self.ember("update", "--yes")
        self.assertIsNone(self.phone_app())

        settings = self.home / ".config/emberkeep/config.json"
        settings.write_text(json.dumps({**json.loads(settings.read_text()), "phone": False}))
        self.connect(apps={"com.discord.phoenix": {"version": 361203}})
        self.assertNotIn("hone", self.ember("update", "--yes"))
        self.ember("phone", "--yes", code=1)
        self.assertFalse(json.loads(settings.read_text())["phone"])


if __name__ == "__main__":
    unittest.main()
