"""Updating Emberkeep itself."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import Failure, paths
from .ui import GOOD, MUTED, WARN, confirm, paint, say, spin

REPO = os.environ.get("EMBERKEEP_REPO") or "TheCodeHeist/emberkeep"
WEB = os.environ.get("EMBERKEEP_WEB_URL") or "https://github.com"
API = os.environ.get("EMBERKEEP_API_URL") or "https://api.github.com"
BRANCH = os.environ.get("EMBERKEEP_REF") or "main"


@dataclass
class Published:
    """How the published version compares with the installed one."""

    commit: str
    count: int = 0
    new: list = field(default_factory=list)
    only_here: int = 0
    known: bool = True

    @property
    def amount(self):
        return f"{self.count} new commit{'s' * (self.count != 1)}"


def installed_commit():
    """The commit that install.sh noted, if it could tell."""
    try:
        commit = paths.INSTALLED_COMMIT.read_text().strip()
    except OSError:
        return None
    return commit if re.fullmatch(r"[0-9a-f]{40}", commit) else None


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "emberkeep"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read()


def fetch(url):
    try:
        return download(url)
    except urllib.error.HTTPError as error:
        raise Failure(f"GitHub answered with an error (HTTP {error.code}). Try again later.") from None
    except OSError:
        raise Failure("Couldn't reach GitHub. Check your connection.") from None


def summary(commit):
    """One safe line about a commit, in the style of the patcher's list."""
    title = commit["commit"]["message"].split("\n")[0]
    text = f"{commit['sha'][:7]}  {commit['commit']['author']['name']}: {title}"
    return "".join(char for char in text if char.isprintable())


def check():
    installed = installed_commit()
    api = f"{API}/repos/{REPO}"
    if installed:
        try:
            result = json.loads(download(f"{api}/compare/{installed}...{BRANCH}"))
            commits = result["commits"]
            head = commits[-1]["sha"] if commits else installed
            new = [summary(commit) for commit in reversed(commits[-10:])]
            return Published(head, result["ahead_by"], new, result["behind_by"])
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise Failure(f"GitHub answered with an error (HTTP {error.code}). Try again later.") from None
        except OSError:
            raise Failure("Couldn't reach GitHub. Check your connection.") from None
    return Published(json.loads(fetch(f"{api}/commits/{BRANCH}"))["sha"], known=False)


def available():
    """What's new, or None if there's nothing or it can't tell. Never gets in the way."""
    try:
        published = check()
    except Failure:
        return None
    return published if published.count else None


def mention():
    published = available()
    if published:
        say(f"Emberkeep itself has {published.amount}. Run: emberkeep self-update", WARN, "●")


def update(assume=False):
    """Install the published version over this one. True if it changed anything."""
    if Path(__file__).resolve().parents[1] != paths.PROGRAM.resolve():
        raise Failure("This copy isn't the installed one. Update it with git instead.")
    published = check()
    if published.known and not published.count:
        say(f"You already have the latest Emberkeep ({installed_commit()[:7]})", GOOD, "✓")
        return False
    replaces = published.only_here or not published.known
    if published.known:
        say(f"Emberkeep has {published.amount}:", WARN, "●")
        for line in published.new:
            say("  " + paint(line, MUTED))
        if replaces:
            say("Your copy also has changes that aren't in the published version. They'll be replaced.", WARN, "!")
    else:
        say("Your copy doesn't match anything published, so Emberkeep can't tell which is newer.", WARN, "!")
        say(f"It would be replaced with the published version ({published.commit[:7]}).")
    if not confirm("Update Emberkeep?", default=not replaces, assume=assume):
        return False
    install(published.commit)
    say(f"Emberkeep is updated ({published.commit[:7]})", GOOD, "✓")
    return True


def install(commit):
    """Download exactly this commit and let its own installer swap it in."""
    with tempfile.TemporaryDirectory(prefix="emberkeep-") as work:
        archive, source = Path(work, "source.tar.gz"), Path(work, "source")
        archive.write_bytes(fetch(f"{WEB}/{REPO}/archive/{commit}.tar.gz"))
        source.mkdir()
        for label, command in (
            ("Unpacking Emberkeep…", ["tar", "-xzf", str(archive), "-C", str(source), "--strip-components=1"]),
            ("Updating Emberkeep…", ["env", f"EMBERKEEP_COMMIT={commit}", "sh", str(source / "install.sh"), "--no-build"]),
        ):
            status, out, err = spin(label, command, timeout=120)
            if status:
                reason = (err or out or "unknown error").splitlines()[-1].strip(" ✗")
                raise Failure(f"Emberkeep wasn't updated: {reason}")


def restart():
    """Replace this process with the version that was just installed."""
    try:
        os.execv(paths.COMMAND, [str(paths.COMMAND)])
    except OSError as error:
        raise subprocess.SubprocessError(f"Run emberkeep again to use the new version ({error}).") from None
