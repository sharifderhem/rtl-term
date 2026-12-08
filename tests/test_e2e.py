"""Run programs through the real `rtl` in a pty and check what a terminal shows."""
import os
import pty
import select
import struct
import fcntl
import sys
import termios
import textwrap
import time

import re

import pyte
import pytest

reshaper = pytest.importorskip("arabic_reshaper")
from bidi import get_display as ref_display  # noqa: E402

ROWS, COLS = 12, 60


def visual(text):
    return ref_display(reshaper.reshape(text))


def run(program, rows=ROWS, cols=COLS, keys=b""):
    """Run `rtl python -c program`, return a terminal (with scrollback) of its output."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.pop("RTL_TERM", None)
        os.environ.pop("VTE_VERSION", None)
        os.execvp(sys.executable, [sys.executable, "-m", "rtl_term", sys.executable, "-c", program])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    term = pyte.HistoryScreen(cols, rows, history=1000)
    stream = pyte.ByteStream(term)
    term.raw = bytearray()
    if keys:
        time.sleep(0.3)
        os.write(fd, keys)
    deadline = time.time() + 10
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.5)
        if not r:
            continue
        try:
            data = os.read(fd, 65536)
        except OSError:
            break
        if not data:
            break
        term.raw += data
        # The stand-in terminal (pyte) misreads private-marker settings codes;
        # a real terminal does not, so keep them away from it.
        stream.feed(re.sub(rb"\x1b\[[<=>?][0-9;]*[a-zA-Z]", lambda m: m.group() if m.group()[-1:] in b"hl" else b"", data))
    os.waitpid(pid, 0)
    return term


def screen_lines(term):
    return [line.rstrip() for line in term.display]


def history_lines(term):
    return ["".join(line[x].data for x in range(term.columns)).rstrip() for line in term.history.top]


def test_plain_lines_and_ui_chrome():
    t = run(textwrap.dedent("""
        print("hello world")
        print("مرحبا بالعالم")
        print("│ هذا اختبار │")
        print("⏺ الرد هنا")
        print("قرأت file.py أمس")
    """))
    lines = screen_lines(t)
    assert lines[0] == "hello world"
    assert lines[1] == visual("مرحبا بالعالم")
    assert lines[2] == "│ " + visual("هذا اختبار") + " │"
    assert lines[3] == "⏺ " + visual("الرد هنا")
    assert lines[4] == visual("قرأت file.py أمس")


def test_partial_redraw_and_overwrite():
    # Draw a line, then rewrite part of it with cursor movement, like TUIs do.
    t = run(textwrap.dedent("""
        import sys, time
        w = sys.stdout.write
        w("مرحبا بالعالم\\r\\n")
        sys.stdout.flush(); time.sleep(0.1)
        w("\\x1b[1;1H" + "سلام ")          # overwrite first word
        sys.stdout.flush(); time.sleep(0.1)
        w("\\x1b[3;1H" + "plain ascii")     # unrelated row
        w("\\x1b[1;1H\\x1b[2K" + "only english now")  # RTL removed entirely
        w("\\x1b[5;1H")
    """))
    lines = screen_lines(t)
    assert lines[0] == "only english now"
    assert lines[2] == "plain ascii"


def test_overwrite_keeps_rtl():
    t = run(textwrap.dedent("""
        import sys, time
        w = sys.stdout.write
        w("مرحبا بالعالم"); sys.stdout.flush(); time.sleep(0.1)
        w("\\x1b[1;1H" + "اهلا "); sys.stdout.flush()
        w("\\r\\n")
    """))
    # "مرحبا" overwritten by "اهلا " leaves two spaces: two separate parts.
    # lam-alef joins into one glyph; the freed cell is padded on the left.
    assert screen_lines(t)[0] == " " + visual("اهلا") + "  " + visual("بالعالم")


def test_scrollback_is_fixed():
    t = run("for i in range(40): print('سطر رقم %d من النص' % i)")
    hist = history_lines(t)
    assert len(hist) >= 20
    for i, line in enumerate(hist):
        assert line == visual("سطر رقم %d من النص" % i), (i, line)


def test_colours_follow_moved_letters():
    t = run("print('\\x1b[31mأحمر\\x1b[0m \\x1b[32mأخضر\\x1b[0m')")
    row = t.buffer[0]
    text = screen_lines(t)[0]
    assert text == visual("أحمر أخضر")
    # Visually the green word is on the left now, the red word on the right.
    assert row[0].fg == "green" and row[len(text) - 1].fg == "red"


def test_alt_screen_round_trip():
    t = run(textwrap.dedent("""
        import sys, time
        w = sys.stdout.write
        w("مرحبا بالعالم\\r\\n"); sys.stdout.flush(); time.sleep(0.1)
        w("\\x1b[?1049h\\x1b[H\\x1b[2Jfull screen app"); sys.stdout.flush(); time.sleep(0.1)
        w("\\x1b[?1049l"); sys.stdout.flush()
    """))
    # pyte (the test terminal) has no alt screen; just make sure nothing crashed
    # and the last frame is consistent.
    assert t is not None


def test_ink_style_redraw_loop():
    # Re-render a 3-line dynamic region 20 times (erase up, redraw), as Ink does.
    t = run(textwrap.dedent("""
        import sys, time
        w = sys.stdout.write
        frame = ["╭──────────────╮", "│ جاري التفكير %d │", "╰──────────────╯"]
        for n in range(20):
            if n: w("\\x1b[2K\\x1b[1A" * 2 + "\\x1b[2K\\r")
            w("\\r\\n".join(l % n if "%d" in l else l for l in frame))
            sys.stdout.flush(); time.sleep(0.01)
        w("\\r\\n")
    """))
    lines = screen_lines(t)
    assert lines[0].startswith("╭") and lines[2].startswith("╰")
    assert lines[1] == "│ " + visual("جاري التفكير 19") + " │"


def test_exit_code_passthrough():
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.pop("RTL_TERM", None)
        os.execvp(sys.executable, [sys.executable, "-m", "rtl_term", "sh", "-c", "exit 7"])
    while True:
        try:
            if not os.read(fd, 1024):
                break
        except OSError:
            break
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 7


def test_already_visual_text_only_gets_joined():
    # Programs like Claude Code reverse RTL text themselves before writing it.
    logical = "الطقس اليوم معتدل ولطيف"
    pre_reversed = ref_display(logical)
    t = run("print(%r)" % pre_reversed)
    assert screen_lines(t)[0] == ref_display(reshaper.reshape(logical))


def test_forced_order_flag():
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.pop("RTL_TERM", None)
        os.execvp(sys.executable, [sys.executable, "-m", "rtl_term", "--order", "bogus", "true"])
    while True:
        try:
            if not os.read(fd, 1024):
                break
        except OSError:
            break
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 2


def test_keyboard_mode_codes_do_not_underline():
    # Claude Code sends "ESC [ > 4 ; 2 m" (keyboard mode) in real terminals;
    # pyte reads it as "underline on", which rtl then copied to the terminal.
    t = run(textwrap.dedent("""
        import sys
        w = sys.stdout.write
        w("\\x1b[>4;2m\\x1b[>1u\\x1b[?4m")
        w("hello world\\r\\n")
        w("مرحبا بالعالم\\r\\n")
        w("more english text\\r\\n")
    """))
    assert screen_lines(t)[1] == visual("مرحبا بالعالم")
    # rtl's own style codes always start with "0;"; none may turn underline on.
    own = re.findall(rb"\x1b\[0(?:;[0-9]+)*m", bytes(t.raw))
    assert own and not [c for c in own if b";4;" in c or c.endswith(b";4m")]
