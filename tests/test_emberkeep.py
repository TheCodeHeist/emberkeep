"""End-to-end tests in a throwaway home folder, using a fake patcher."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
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

    def test_custom_icon(self):
        self.install()
        picture = self.root / "logo.png"
        picture.write_bytes(b"png")
        self.ember("icon", str(picture))
        entry = (self.data / "applications/emberkeep-phoenix.desktop").read_text()
        self.assertIn("phoenix-icon.png", entry)
        self.ember("icon", "--default")
        self.assertIn("Icon=emberkeep\n", (self.data / "applications/emberkeep-phoenix.desktop").read_text())


if __name__ == "__main__":
    unittest.main()
