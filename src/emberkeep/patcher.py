"""The copy of Vendicated's DiscordPhoenixPatcher that Emberkeep runs."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import pty
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
from pathlib import Path

from . import Failure
from .paths import HOST_ARCH, WORK_PREFIX
from .ui import ANSI, GOOD, MUTED, RED, WARN, color_code, confirm, paint, say, spin

REPO_URL = os.environ.get("EMBERKEEP_PATCHER_URL") or "https://github.com/Vendicated/DiscordPhoenixPatcher.git"
MIN_NODE = (22, 18)


def find_node():
    """Prefer the README's Node 24+, but accept anything able to run TypeScript."""
    home = Path.home()
    candidates = [shutil.which("node")]
    candidates += sorted(map(str, Path("/usr/bin").glob("node-*")), reverse=True)
    candidates += map(str, home.glob(".nvm/versions/node/*/bin/node"))
    candidates += map(str, home.glob(".local/share/pnpm/nodejs/*/bin/node"))
    candidates += map(str, home.glob(".local/share/fnm/node-versions/*/installation/bin/node"))
    best = None
    for path in filter(None, candidates):
        try:
            text = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        match = re.match(r"v(\d+)\.(\d+)", text)
        if not match:
            continue
        version = tuple(map(int, match.groups()))
        if version[0] >= 24:
            return path
        if version >= MIN_NODE and (best is None or version > best[0]):
            best = (version, path)
    return best[1] if best else None


class Patcher:
    """A managed git clone, plus the Node.js binary used to run it."""

    def __init__(self, path, node):
        self.path, self.node = Path(path), node
        self.sync_text, self.sync_color = "not checked", MUTED

    @property
    def exists(self):
        return (self.path / ".git").exists() and (self.path / "scripts" / "patchDesktop.ts").is_file()

    def clone(self):
        if self.path.exists():
            raise Failure(f"{self.path} exists but isn't a working copy of the patcher. Delete it and try again.")
        work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=self.path.parent))
        try:
            command = ["git", "clone", "--quiet", REPO_URL, str(work / "repo")]
            status, _, err = spin("Cloning the patcher…", command, timeout=300)
            if status:
                raise Failure("Couldn't clone the patcher: " + (err.splitlines()[-1] if err else "unknown error"))
            (work / "repo").rename(self.path)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        say("Patcher downloaded", GOOD, "✓")

    def git(self, *args, label="Checking the patcher…", timeout=60):
        return spin(label, ["git", *args], cwd=self.path, timeout=timeout)

    def script(self, code, label, server="Discord's server"):
        """Run a snippet against the project's own modules and return its JSON."""
        prefix = f"const root = {json.dumps(self.path.as_uri())};\n"
        status, out, err = spin(label, [self.node, "--input-type=module", "-e", prefix + code], timeout=30)
        if status:
            if "fetch failed" in err or status == 124:
                raise Failure(f"Couldn't reach {server}. Check your connection.")
            errors = [line for line in err.splitlines() if "Error:" in line]
            raise Failure(errors[0].strip() if errors else err or "Node.js failed.")
        return json.loads(out)

    def options(self):
        return self.script(
            """
            const desktop = await import(root + "/src/desktop/download.ts");
            const splits = await import(root + "/src/android/splits.ts");
            const { defaultPackage } = await import(root + "/src/android/manifest.ts");
            console.log(JSON.stringify({
                platforms: desktop.platforms, desktopArch: desktop.architectures,
                androidArch: splits.architectures, densities: splits.densities,
                languages: splits.languages, package: defaultPackage
            }));""",
            "Reading the build options…",
        )

    def latest(self, system="linux", arch=HOST_ARCH):
        """The newest build's file name and version, e.g. 2.0.102043."""
        result = self.script(
            f"""
            const {{ getDesktopPackage }} = await import(root + "/src/desktop/download.ts");
            const {{ filename }} = await getDesktopPackage({json.dumps(system)}, {json.dumps(arch)});
            console.log(JSON.stringify(filename));""",
            "Looking up the latest Phoenix build…",
        )
        match = re.search(r"\d+(?:\.\d+)+", result)
        return result, match.group() if match else "unknown"

    def latest_android(self):
        """The newest Android build number, e.g. 361204."""
        return self.script(
            """
            const { latestAlpha } = await import(root + "/src/android/splits.ts");
            console.log(await latestAlpha());""",
            "Looking up the latest Android build…",
            "the server that lists Discord's Android builds",
        )

    def commit(self):
        return self.git("rev-parse", "HEAD")[1]

    def sync(self, review=True, assume=False):
        """Bring the clone up to date with upstream, showing new commits first."""

        def finish(text, rgb):
            self.sync_text, self.sync_color = text, rgb
            say(f"Patcher: {text}", rgb, "●")

        status, _, err = self.git("fetch", "--quiet", label="Checking the patcher for updates…")
        if status:
            offline = "unable to access" in err or status == 124
            reason = "couldn't reach GitHub" if offline else "git fetch failed"
            return finish(f"{reason}, using the copy you have", WARN)
        status, counts, _ = self.git("rev-list", "--left-right", "--count", "HEAD...@{upstream}")
        if status:
            return finish("no upstream branch to compare with", WARN)
        ahead, behind = map(int, counts.split())
        if not ahead and not behind:
            head = self.git("rev-parse", "--short", "HEAD")[1]
            return finish(f"in sync ({head})", GOOD)
        if self.git("status", "--porcelain", "--untracked-files=no")[1]:
            return finish("not updated, because its files were edited", WARN)
        if ahead:
            say("Upstream's history was rewritten, so your copy will be reset to match it.", WARN, "!")
        amount = f"{behind} new commit{'s' * (behind != 1)}"
        say(f"The patcher has {amount}:", WARN, "●")
        for line in self.git("log", "--format=%h  %an: %s", "--max-count=10", "HEAD..@{upstream}")[1].splitlines():
            say("  " + paint(line, MUTED))
        if (review or ahead) and not confirm("Use the new version?", assume=assume):
            return finish(f"{amount} waiting", WARN)
        if self.git("reset", "--hard", "--quiet", "@{upstream}")[0]:
            return finish("couldn't be updated", WARN)
        return finish(f"updated with {amount}", GOOD)

    def build(self, script, arguments, work):
        """Run a build script, showing its own progress bar in our colours."""
        columns, rows = shutil.get_terminal_size()
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, max(20, columns - 4), 0, 0))
        env = {**os.environ, "TMPDIR": str(work), "NODE_NO_WARNINGS": "1"}
        accent = color_code(RED).encode() or b"\x1b[0m"
        text = b""
        process = None
        try:
            process = subprocess.Popen(
                [self.node, str(self.path / "scripts" / script), *arguments],
                cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=slave,
            )
            os.close(slave)
            slave = -1
            if sys.stdout.isatty():
                sys.stdout.write("  ")
                sys.stdout.flush()
            while True:
                try:
                    data = os.read(master, 65536)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    break
                if not data:
                    break
                text = (text + data)[-20000:]
                data = data.replace(b"\x1b[36m", accent).replace(b"\r\x1b[K", b"\r\x1b[K  ")
                if not sys.stdout.isatty():
                    continue
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
            status = process.wait()
        finally:
            if process and process.poll() is None:
                process.kill()
                process.wait()
            if slave >= 0:
                os.close(slave)
            os.close(master)
            print()
        plain = ANSI.sub("", text.decode(errors="replace"))
        lines = [line.rsplit("\r", 1)[-1].strip() for line in plain.replace("\r\n", "\n").split("\n")]
        lines = [line for line in lines if line]
        if status:
            if lines and not sys.stdout.isatty():
                say(lines[-1])
            # The script has already printed the reason above.
            raise Failure("The patcher couldn't finish the build. Nothing was replaced." if lines else "The patcher stopped unexpectedly.")
        return [line for line in lines if line.startswith("Could not enable Experiments")]
