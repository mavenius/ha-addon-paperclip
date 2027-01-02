#!/usr/bin/env python3
"""Run `claude auth login` with a masked code prompt.

Called by claude_login.sh (the ingress login menu). Extra arguments are
passed through to `claude auth login` (e.g. --console).

Claude's own "paste code" prompt shows nothing at all while you paste, so
there's no sign the code arrived. This runs claude in a pseudo-terminal and
passes its output through unchanged. Once the login URL has been printed and
claude has gone quiet (it's now waiting for the code), this shows its own
prompt that masks all but the last few characters, then types the finished
code into claude. claude's output during that prompt is held back and shown
right after, so its redraws don't overwrite the prompt line.
"""

import fcntl
import os
import pty
import re
import select
import signal
import sys
import termios
import time
import tty

from masked_input import ESC_RE, feed, render, winsize

CMD = ["gosu", "node", "env", "HOME=/paperclip", "claude", "auth", "login", *sys.argv[1:]]
PROMPT = "Paste the code from your browser, then press Enter: "
QUIET_SECONDS = 1.0
URL_RE = re.compile(r"https://\S+")


def main():
    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
    if not os.isatty(stdin):
        os.execvp(CMD[0], CMD)

    pid, master = pty.fork()
    if pid == 0:
        os.execvp(CMD[0], CMD)

    def sync_size(*_):
        try:
            fcntl.ioctl(master, termios.TIOCSWINSZ, winsize(stdin))
        except OSError:
            pass

    sync_size()
    signal.signal(signal.SIGWINCH, sync_size)

    saved = termios.tcgetattr(stdin)
    tty.setraw(stdin)
    try:
        relay(master, stdin, stdout)
    finally:
        termios.tcsetattr(stdin, termios.TCSADRAIN, saved)
    _, status = os.waitpid(pid, 0)
    sys.exit(os.waitstatus_to_exitcode(status))


def relay(master, stdin, stdout):
    # passthrough: act as a plain terminal until claude is waiting for the code
    # prompting: our masked prompt owns the line; claude's output is held back
    # sent: the code has been typed into claude; plain terminal again
    state = "passthrough"
    seen = ""  # recent claude output, escapes stripped, to spot the URL
    held = b""
    code = ""
    last_output = time.monotonic()

    while True:
        try:
            ready, _, _ = select.select([master, stdin], [], [], 0.2)
        except InterruptedError:
            continue

        if master in ready:
            try:
                data = os.read(master, 4096)
            except OSError:
                data = b""
            if not data:
                break  # claude exited
            last_output = time.monotonic()
            if state == "prompting":
                held += data
            else:
                os.write(stdout, data)
                if state == "passthrough":
                    seen = (seen + ESC_RE.sub("", data.decode(errors="replace")))[-8192:]

        if stdin in ready:
            data = os.read(stdin, 4096)
            if not data:
                break  # browser tab closed
            if state == "passthrough" and URL_RE.search(seen):
                # Already typing into claude's own prompt; don't take over.
                state = "sent"
            if state != "prompting":
                os.write(master, data)
            else:
                code, event = feed(code, data)
                if event == "enter":
                    os.write(stdout, b"\r\n")
                    os.write(master, code.encode())
                    time.sleep(0.3)  # keep Enter separate from the pasted text
                    os.write(master, b"\r")
                    state = "sent"
                elif event == "cancel":  # hand Ctrl-C to claude and stop prompting
                    os.write(stdout, b"\r\n")
                    os.write(master, b"\x03")
                    state = "sent"
                if state == "prompting":
                    render(stdin, stdout, PROMPT, code)
                else:
                    os.write(stdout, held)
                    held = b""

        if (
            state == "passthrough"
            and URL_RE.search(seen)
            and time.monotonic() - last_output > QUIET_SECONDS
        ):
            state = "prompting"
            os.write(stdout, b"\r\n\x1b[?25h")  # new line, cursor visible
            render(stdin, stdout, PROMPT, code)

    if state == "prompting":
        os.write(stdout, b"\r\n" + held)


if __name__ == "__main__":
    main()
