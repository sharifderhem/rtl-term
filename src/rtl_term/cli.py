"""rtl: run any terminal program with Arabic/Hebrew/Persian shown right-to-left.

Usage:  rtl --auto on       every new terminal runs inside rtl (recommended)
        rtl --auto off|status
        rtl [--order auto|logical|visual] <command> [args...]
        rtl claude,  rtl codex,  rtl bash,  rtl   (no command: your $SHELL)

--order  How the program writes RTL text. "auto" (default) detects it per
         line: some programs already reverse RTL text themselves (they only
         need letters joined), others write it in normal order.
Toggle:  Ctrl+] then r  switches the fix off/on (e.g. before copying text).
"""

import errno
import fcntl
import os
import pty
import select
import signal
import struct
import sys
import termios
import tty

from . import __version__
from .core import Processor

TOGGLE_PREFIX = b"\x1d"  # Ctrl+]


def _get_size(fd):
    try:
        rows, cols, _, _ = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
        if rows and cols:
            return rows, cols
    except OSError:
        pass
    return 24, 80


def _set_size(fd, rows, cols):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        try:
            n = os.write(fd, view)
        except InterruptedError:
            continue
        except BlockingIOError:
            select.select([], [fd], [])
            continue
        view = view[n:]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if argv and argv[0] in ("-V", "--version"):
        print("rtl", __version__)
        return 0
    if argv and argv[0] == "--auto":
        from . import auto
        return auto.main(argv[1] if len(argv) > 1 else "")
    order = os.environ.get("RTL_ORDER", "auto")
    while argv and argv[0].startswith("--order"):
        opt = argv.pop(0)
        order = opt.split("=", 1)[1] if "=" in opt else (argv.pop(0) if argv else "")
    if order not in ("auto", "logical", "visual"):
        print("rtl: --order must be auto, logical or visual", file=sys.stderr)
        return 2
    if not argv:
        argv = [os.environ.get("SHELL") or "/bin/sh"]

    # Not a terminal, or already inside rtl: just run the program.
    if not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("RTL_TERM"):
        try:
            os.execvp(argv[0], argv)
        except OSError as e:
            print("rtl: %s: %s" % (argv[0], e.strerror), file=sys.stderr)
            return 127

    rows, cols = _get_size(sys.stdout.fileno())
    pid, master = pty.fork()
    if pid == 0:
        os.environ["RTL_TERM"] = "1"
        try:
            os.execvp(argv[0], argv)
        except OSError as e:
            os.write(2, ("rtl: %s: %s\r\n" % (argv[0], e.strerror)).encode())
        os._exit(127)

    _set_size(master, rows, cols)
    proc = Processor(cols, rows, order)
    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()

    # Terminals with their own bidi (VTE: GNOME Terminal, Tilix...) would
    # reorder our already-reordered text again: switch theirs to explicit.
    vte = bool(os.environ.get("VTE_VERSION")) and os.environ.get("TERM_PROGRAM") != "vscode"
    if vte:
        _write_all(stdout, b"\x1b[8l")

    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_w, False)

    def on_winch(_sig, _frame):
        try:
            os.write(wake_w, b"w")
        except OSError:
            pass

    old_attrs = termios.tcgetattr(stdin)
    old_winch = signal.signal(signal.SIGWINCH, on_winch)
    tty.setraw(stdin)
    prefix = False
    broken = False
    try:
        while True:
            timeout = 0.05 if proc.held else None
            try:
                ready, _, _ = select.select([master, stdin, wake_r], [], [], timeout)
            except InterruptedError:
                continue
            if not ready and proc.held:
                try:
                    _write_all(stdout, proc.flush_held())
                except Exception:
                    broken = True
                continue
            if wake_r in ready:
                os.read(wake_r, 64)
                rows, cols = _get_size(stdout)
                proc.resize(cols, rows)
                _set_size(master, rows, cols)
            if master in ready:
                try:
                    data = os.read(master, 65536)
                except OSError as e:
                    if e.errno != errno.EIO:
                        raise
                    data = b""
                if not data:
                    break
                if broken:
                    _write_all(stdout, data)
                    continue
                try:
                    fixed = proc.feed(data)
                except Exception:  # never take the terminal down: pass through
                    broken = True
                    fixed = proc.held + data
                _write_all(stdout, fixed)
            if stdin in ready:
                data = os.read(stdin, 4096)
                if not data:
                    break
                if prefix:
                    prefix = False
                    if data[:1] in (b"r", b"R"):
                        proc.enabled = not proc.enabled
                        data = data[1:]
                    else:
                        data = TOGGLE_PREFIX + data
                elif data == TOGGLE_PREFIX:
                    prefix = True
                    continue
                if data:
                    _write_all(master, data)
    finally:
        termios.tcsetattr(stdin, termios.TCSAFLUSH, old_attrs)
        signal.signal(signal.SIGWINCH, old_winch)
        if vte:
            _write_all(stdout, b"\x1b[8h")
        os.close(master)

    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else status >> 8


if __name__ == "__main__":
    sys.exit(main())
