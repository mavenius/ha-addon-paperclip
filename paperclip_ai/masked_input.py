"""Masked secret entry for the ingress login page's web terminal.

Shows asterisks for all but the last few characters plus a character count,
so it's clear that a paste arrived. Shared by claude_auth_login.py and
azdo_pat_set.py.
"""

import fcntl
import os
import re
import sys
import termios
import tty

KEEP = 4  # trailing characters left unmasked
# Terminal escape sequences: CSI (arrows, colors, bracketed-paste markers),
# OSC (titles, hyperlinks), and two-character escapes.
ESC_RE = re.compile(r"\x1b(\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|.)?")


def winsize(fd):
    return fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8)


def render(stdin, stdout, prompt, text):
    cols = int.from_bytes(winsize(stdin)[2:4], sys.byteorder) or 80
    # Never reveal a short secret whole while it's being typed.
    keep = KEEP if len(text) > 2 * KEEP else 0
    shown = "*" * (len(text) - keep) + text[len(text) - keep:]
    count = f"  ({len(text)} characters)" if text else ""
    room = max(cols - len(prompt) - len(count) - 1, 8)
    if len(shown) > room:
        shown = "\u2026" + shown[-(room - 1):]
    os.write(stdout, f"\r\x1b[K{prompt}{shown}{count}".encode())


def feed(text, data):
    """Apply raw keyboard bytes to text. Returns (text, None|"enter"|"cancel")."""
    for ch in ESC_RE.sub("", data.decode(errors="ignore")):
        if ch in "\r\n":
            if text:
                return text, "enter"
        elif ch in "\x7f\x08":
            text = text[:-1]
        elif ch == "\x15":  # Ctrl-U
            text = ""
        elif ch == "\x03":  # Ctrl-C
            return text, "cancel"
        elif ch.isprintable() and not ch.isspace():
            text += ch
    return text, None


def read_secret(prompt):
    """Prompt for a secret on the terminal. Returns None if cancelled."""
    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
    saved = termios.tcgetattr(stdin)
    tty.setraw(stdin)
    try:
        text = ""
        while True:
            render(stdin, stdout, prompt, text)
            data = os.read(stdin, 4096)
            if not data:
                return None  # browser tab closed
            text, event = feed(text, data)
            if event:
                render(stdin, stdout, prompt, text)
                os.write(stdout, b"\r\n")
                return text if event == "enter" else None
    finally:
        termios.tcsetattr(stdin, termios.TCSADRAIN, saved)
