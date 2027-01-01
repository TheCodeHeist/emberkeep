"""Colours, the banner, keyboard input and progress output."""

from __future__ import annotations

import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import time
import tty
from contextlib import contextmanager

from . import Failure

BANNER = [
    "███████╗███╗   ███╗██████╗ ███████╗██████╗",
    "██╔════╝████╗ ████║██╔══██╗██╔════╝██╔══██╗",
    "█████╗  ██╔████╔██║██████╔╝█████╗  ██████╔╝",
    "██╔══╝  ██║╚██╔╝██║██╔══██╗██╔══╝  ██╔══██╗",
    "███████╗██║ ╚═╝ ██║██████╔╝███████╗██║  ██║",
    "╚══════╝╚═╝     ╚═╝╚═════╝ ╚══════╝╚═╝  ╚═╝",
    "██╗  ██╗███████╗███████╗██████╗",
    "██║ ██╔╝██╔════╝██╔════╝██╔══██╗",
    "█████╔╝ █████╗  █████╗  ██████╔╝",
    "██╔═██╗ ██╔══╝  ██╔══╝  ██╔═══╝",
    "██║  ██╗███████╗███████╗██║",
    "╚═╝  ╚═╝╚══════╝╚══════╝╚═╝",
]
# An original flame. Two rows here share one terminal row; "o" is the bright core.
FLAME = [
    "         #       ",
    "        ##       ",
    "       ###       ",
    "       ####      ",
    "      ######     ",
    "      ######     ",
    "      #######    ",
    "      ########   ",
    "  ##  ########   ",
    "  ##  #########  ",
    "  #############  ",
    " ############### ",
    " #######o####### ",
    "########oo###### ",
    "#######oooo######",
    "######ooooo######",
    "#####ooooooo#####",
    "#####ooooooo#####",
    " ###ooooooooo### ",
    " ###ooooooooo### ",
    " ####ooooooo###  ",
    "  ###ooooooo###  ",
    "   ###ooooo###   ",
    "     #######     ",
]
CREDIT = "by TheCodeHeist  ·  patching by Vendicated's DiscordPhoenixPatcher"

GRADIENT = [(190, 73, 56), (211, 101, 83), (250, 145, 129), (243, 217, 217), (248, 240, 242)]
RED, PALE = (211, 101, 83), (248, 240, 242)
GOOD, WARN, BAD = (140, 200, 140), (230, 190, 110), (240, 95, 80)
MUTED = (140, 134, 136)

INTERACTIVE = sys.stdin.isatty() and sys.stdout.isatty()
NO_COLOR = bool(os.environ.get("NO_COLOR")) or os.environ.get("TERM") == "dumb" or not sys.stdout.isatty()
TRUECOLOR = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def color_code(rgb):
    if NO_COLOR:
        return ""
    if TRUECOLOR:
        return "\x1b[38;2;%d;%d;%dm" % rgb
    r, g, b = (round(c / 255 * 5) for c in rgb)
    return f"\x1b[38;5;{16 + 36 * r + 6 * g + b}m"


def paint(text, rgb, bold=False):
    if NO_COLOR:
        return text
    return ("\x1b[1m" if bold else "") + color_code(rgb) + text + "\x1b[0m"


def blend(t):
    t = max(0.0, min(1.0, t)) * (len(GRADIENT) - 1)
    i = min(int(t), len(GRADIENT) - 2)
    return tuple(round(a + (b - a) * (t - i)) for a, b in zip(GRADIENT[i], GRADIENT[i + 1]))


def gradient(text):
    """Shade one line from left to right."""
    return "".join(paint(char, blend(x / max(1, len(text) - 1)), True) for x, char in enumerate(text))


def fit(line, width):
    """Cut a line to the visible width without splitting colour codes."""
    out, used, pos = [], 0, 0
    for match in ANSI.finditer(line):
        chunk = line[pos : match.start()][: width - used]
        out += [chunk, match.group()]
        used += len(chunk)
        pos = match.end()
    out.append(line[pos:][: width - used])
    return "".join(out)


def flame():
    """Draw the flame with half blocks, one line per pair of rows."""

    def shade(cell, y):
        if cell == "o":
            return blend(0.65 + 0.35 * y / (len(FLAME) - 1))
        return blend(0.5 * (1 - y / (len(FLAME) - 1)))

    lines = []
    for y in range(0, len(FLAME), 2):
        line = ""
        for top, bottom in zip(FLAME[y], FLAME[y + 1]):
            if top != " " and bottom != " ":
                background = color_code(shade(bottom, y + 1)).replace("[38;", "[48;")
                line += "█" if NO_COLOR else background + color_code(shade(top, y)) + "▀\x1b[0m"
            elif top != " ":
                line += paint("▀", shade(top, y))
            else:
                line += paint("▄", shade(bottom, y + 1)) if bottom != " " else " "
        lines.append(line)
    return lines


def banner(below=13):
    """The full banner if it leaves room for that many lines, or else a one-line version."""
    columns, rows = shutil.get_terminal_size()
    width = max(map(len, BANNER))
    if columns < width + 4 or rows < len(BANNER) + 4 + below:
        return ["", "  " + gradient("E M B E R K E E P"), "  " + paint(CREDIT, MUTED), ""]
    art = ["  " + paint(line, blend(i / (len(BANNER) - 1)), True) for i, line in enumerate(BANNER)]
    if columns >= width + len(FLAME[0]) + 8:
        art = ["  " + left + "  " + right for left, right in zip(flame(), art)]
    return ["", *art, "  " + paint(CREDIT, MUTED), ""]


def show(lines, clear=False):
    columns, rows = shutil.get_terminal_size()
    body = "".join("\r\n" * (i > 0) + fit(line, columns - 1) + "\x1b[K" for i, line in enumerate(lines[: rows - 1]))
    sys.stdout.write(("\x1b[2J" if clear else "") + "\x1b[H" + body + "\x1b[J")
    sys.stdout.flush()


def page(title):
    """Start a screen whose output scrolls normally."""
    show(banner() + ["  " + paint(title, PALE, bold=True), ""], clear=True)
    print()


def say(text, rgb=None, mark=" "):
    print("  " + paint(mark, rgb or MUTED) + " " + text, flush=True)


def size(count):
    return f"{count / 1024**3:.1f} GB" if count >= 1024**3 else f"{count / 1024**2:.0f} MB"


KEYS = {"A": "up", "B": "down", "C": "right", "D": "left"}


def read_key():
    fd = sys.stdin.fileno()
    while not select.select([fd], [], [], 0.5)[0]:
        pass
    data = os.read(fd, 1)
    if not data:
        raise EOFError
    if data == b"\x1b":
        sequence = b""
        while select.select([fd], [], [], 0.03)[0]:
            sequence += os.read(fd, 1)
            if sequence[-1:].isalpha() or sequence[-1:] == b"~":
                break
        text = sequence.decode(errors="ignore")
        return KEYS.get(text[-1:], "") if text[:1] in ("[", "O") else "esc"
    if data in (b"\r", b"\n"):
        return "enter"
    if data in (b"\x7f", b"\x08"):
        return "backspace"
    return data.decode(errors="ignore")


def flush_input():
    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)


in_tui = False


@contextmanager
def full_screen():
    """Take over the terminal, and always hand it back as it was."""
    global in_tui
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    in_tui = True
    try:
        tty.setcbreak(fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        yield
    finally:
        in_tui = False
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()
        except OSError:
            pass


def pause():
    print("\n  " + paint("Press any key to go back", MUTED), flush=True)
    flush_input()
    read_key()


def confirm(question, default=True, assume=False):
    """Ask yes or no. assume=True (from --yes) skips the question."""
    if assume:
        return True
    if not INTERACTIVE:
        raise Failure(f"{question} Run this in a terminal, or add --yes to agree.")
    print(f"\n  {question} {paint('[Y/n]' if default else '[y/N]', MUTED)} ", end="", flush=True)
    if not in_tui:
        answer = input().strip().lower()
        return default if not answer else answer in ("y", "yes")
    flush_input()
    while True:
        key = read_key().lower()
        if key in ("y", "n", "enter", "esc"):
            answer = default if key == "enter" else key == "y"
            print("yes" if answer else "no", flush=True)
            return answer


def bar(done, total, label):
    if not sys.stdout.isatty():
        return
    filled = int(24 * done / total)
    blocks = paint("█" * filled, RED) + paint("░" * (24 - filled), MUTED)
    print(f"\r  {blocks} {100 * done // total:3}%  {label}\x1b[K", end="", flush=True)


def spin(label, command, cwd=None, timeout=60):
    """Run a quiet command behind a spinner. Returns (exit code, stdout, stderr)."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "NODE_NO_WARNINGS": "1", "LC_ALL": "C.UTF-8"}
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        except FileNotFoundError:
            return 127, "", f"{command[0]} is not installed."
        started, frame = time.monotonic(), 0
        try:
            while process.poll() is None:
                if time.monotonic() - started > timeout:
                    process.kill()
                    process.wait()
                    return 124, "", "Timed out."
                if sys.stdout.isatty():
                    print("\r  " + paint("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[frame % 10], RED) + f" {label}\x1b[K", end="", flush=True)
                frame += 1
                time.sleep(0.08)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if sys.stdout.isatty():
                print("\r\x1b[K", end="", flush=True)
        out.seek(0)
        err.seek(0)
        return process.returncode, out.read().decode(errors="replace").strip(), err.read().decode(errors="replace").strip()
