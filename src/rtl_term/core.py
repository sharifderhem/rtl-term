"""Shadow screen and output processor.

Design: the program's output is forwarded to the real terminal unchanged
(so speed, scrollback, mouse, colours, everything keeps working). The same
bytes also update a hidden copy of the screen. After each batch, every line
that changed and contains right-to-left text is redrawn in visual order,
then the cursor is put back where the program left it. Lines about to
scroll off the top are fixed first, so scrollback holds readable text too.
"""

import copy
import re
import unicodedata

import pyte
from pyte import modes as mo
from wcwidth import wcwidth

from .render import OrderState, draw_units, logical_span, row_has_rtl, rtl_spans, sgr

_ALT_SCREEN_MODES = (47, 1047, 1049)

# Tokens of the output stream. The plain-ESC rule must not accept the
# introducers of longer sequences (ESC [ ] P X ^ _), or a sequence split across
# two reads would be taken as complete and we would draw inside it.
# Tokens of the output stream. Anything that does not match at the current
# position is an incomplete escape sequence held back until more bytes come.
_TOKEN = re.compile(
    rb"""
    (?P<lf>[\n\x0b\x0c])
  | (?P<idx>\x1b[DE])
  | (?P<str>\x1b[\]P_^X].*?(?:\x07|\x1b\\))
  | (?P<csi>\x1b\[[\x30-\x3f]*[\x20-\x2f]*[\x40-\x7e])
  | (?P<esc>\x1b[\x20-\x2f]*[\x30-\x4f\x51-\x57\x59\x5a\x5c\x60-\x7e])
  | (?P<text>[^\x1b\n\x0b\x0c]+)
    """,
    re.VERBOSE | re.DOTALL,
)


# Terminal settings and queries with a private marker (keyboard modes like
# "ESC [ > 4 ; 2 m", version/attribute queries, "ESC [ ? 4 m"...). They never
# change the screen contents, but pyte misreads some of them, e.g. as
# "underline on". They still go to the real terminal; only the copy skips them.
_SETTINGS_ONLY = re.compile(rb"\x1b\[(?:[<=>]|\?[\x30-\x3f]*[\x20-\x2f]*[^hl\x30-\x3f\x20-\x2f])")


def _utf8_tail(data):
    """Length of an incomplete UTF-8 sequence at the end of data."""
    for back in range(1, min(4, len(data)) + 1):
        b = data[-back]
        if b & 0xC0 == 0x80:
            continue
        if b & 0x80 == 0:
            return 0
        need = 2 if b & 0xE0 == 0xC0 else 3 if b & 0xF0 == 0xE0 else 4
        return back if back < need else 0
    return 0


class ShadowScreen(pyte.Screen):
    """pyte screen plus alternate screen buffer and zero-width safety."""

    def __init__(self, columns, lines):
        super().__init__(columns, lines)
        self._saved_main = None
        self.on_scroll = None

    def index(self):
        # pyte marks every row dirty on scroll. Track precisely instead: rows
        # move up by one and only the new bottom row is really new.
        top, bottom = self.margins or (0, self.lines - 1)
        if self.cursor.y != bottom:
            return super().index()
        before = self.dirty
        super().index()
        self.dirty = ({y - 1 for y in before if top < y <= bottom}
                      | {y for y in before if y < top or y > bottom}
                      | {bottom})
        if self.on_scroll:
            self.on_scroll(top, bottom)

    def draw(self, data):
        # pyte stops drawing at a zero-width non-combining character (ZWJ,
        # bidi marks): drop those so the copy stays in step with the terminal.
        if any(wcwidth(c) <= 0 and not unicodedata.combining(c) for c in data):
            data = "".join(c for c in data
                           if wcwidth(c) > 0 or unicodedata.combining(c))
        if data:
            super().draw(data)

    def set_mode(self, *modes, **kwargs):
        if kwargs.get("private") and any(m in _ALT_SCREEN_MODES for m in modes):
            if self._saved_main is None:
                self._saved_main = (copy.deepcopy(self.buffer),
                                    copy.copy(self.cursor))
                self.erase_in_display(2)
            modes = tuple(m for m in modes if m not in _ALT_SCREEN_MODES)
        super().set_mode(*modes, **kwargs)

    def reset_mode(self, *modes, **kwargs):
        if kwargs.get("private") and any(m in _ALT_SCREEN_MODES for m in modes):
            if self._saved_main is not None:
                buffer, cursor = self._saved_main
                self._saved_main = None
                self.buffer.clear()
                self.buffer.update(buffer)
                if 1049 in modes:
                    self.cursor = cursor
                self.dirty.update(range(self.lines))
            modes = tuple(m for m in modes if m not in _ALT_SCREEN_MODES)
        super().reset_mode(*modes, **kwargs)


class Processor:
    def __init__(self, columns, lines, order="auto"):
        self.order = OrderState(order)
        self.screen = ShadowScreen(columns, lines)
        self.stream = pyte.ByteStream(self.screen)
        self.screen.on_scroll = self._scrolled
        self.held = b""
        # row -> list of (start, end) column ranges we drew over last time.
        self.patched = {}
        # row -> {column: unit} of what we drew there, for the pending-wrap fix.
        self.drawn = {}
        self._enabled = True

    @property
    def enabled(self):
        return self._enabled

    @enabled.setter
    def enabled(self, value):
        self._enabled = value
        if value:  # re-fix everything on screen
            self.screen.dirty.update(range(self.screen.lines))

    def _scrolled(self, top, bottom):
        for table in (self.patched, self.drawn):
            moved = {y - 1: v for y, v in table.items() if top < y <= bottom}
            for y in range(top, bottom + 1):
                table.pop(y, None)
            table.update(moved)

    def resize(self, columns, lines):
        self.screen.resize(lines, columns)
        self.patched.clear()
        self.drawn.clear()

    # -- stream handling -----------------------------------------------

    def feed(self, data):
        """Process program output; return the bytes for the real terminal."""
        buf = self.held + data
        self.held = b""
        out = bytearray()
        pending = bytearray()  # forwarded bytes not yet fed to the screen
        shadow = bytearray()   # the same bytes minus what the copy must skip
        pos = 0
        n = len(buf)
        while pos < n:
            m = _TOKEN.match(buf, pos)
            if m is None:
                self.held = buf[pos:]
                break
            kind = m.lastgroup
            chunk = m.group()
            if kind == "text" and m.end() == n:
                tail = _utf8_tail(chunk)
                if tail:
                    self.held = chunk[-tail:]
                    chunk = chunk[:-tail]
            if kind in ("lf", "idx") and self.enabled:
                self._feed(pending, out, shadow)
                pending = bytearray()
                shadow = bytearray()
                self._fix_scrolling_row(out)
            pending += chunk
            if not (kind == "csi" and _SETTINGS_ONLY.match(chunk)):
                shadow += chunk
            pos = m.end()
        self._feed(pending, out, shadow)
        if self.enabled:
            self._fix_dirty_rows(out)
        return bytes(out)

    def flush_held(self):
        """Forward an escape sequence that never completed."""
        data, self.held = self.held, b""
        out = bytearray()
        self._feed(data, out)
        return bytes(out)

    def _feed(self, data, out, shadow=None):
        if data:
            out += data
            self.stream.feed(bytes(data if shadow is None else shadow))

    # -- patching --------------------------------------------------------

    def _fix_scrolling_row(self, out):
        s = self.screen
        top, bottom = s.margins or (0, s.lines - 1)
        if s.cursor.y != bottom or top not in s.dirty:
            return
        if top in self.patched or row_has_rtl(s.buffer[top]):
            self._patch_rows([top], out)
        s.dirty.discard(top)

    def _fix_dirty_rows(self, out):
        s = self.screen
        rows = [y for y in sorted(s.dirty) if 0 <= y < s.lines
                and (y in self.patched or row_has_rtl(s.buffer[y]))]
        s.dirty.clear()
        if rows:
            self._patch_rows(rows, out)

    def _patch_rows(self, rows, out):
        s = self.screen
        parts = []
        for y in rows:
            line = s.buffer[y]
            spans = rtl_spans(line, s.columns, s.default_char, self.order)
            covered = [(x, x + sum(u.width for u in units)) for x, units in spans]
            # Ranges drawn over earlier that are no longer covered the same
            # way: restore them first, then draw the new RTL spans on top.
            restore = [logical_span(line, start, end, s.columns, s.default_char)
                       for start, end in self.patched.get(y, ())
                       if not any(a <= start and end <= b for a, b in covered)]
            spans = restore + spans
            if covered:
                self.patched[y] = covered
            else:
                self.patched.pop(y, None)
            drawn = {}
            for x, units in spans:
                if units:
                    parts.append("\x1b[%d;%dH" % (y + 1, x + 1))
                    parts.append(draw_units(units))
                    col = x
                    for u in units:
                        drawn[col] = u
                        col += u.width
            if covered:
                self.drawn[y] = drawn
            else:
                self.drawn.pop(y, None)
        if not parts:
            return
        out += self._wrap(parts).encode("utf-8", "replace")

    def _wrap(self, parts):
        """Make our drawing safe in the program's current terminal state."""
        s = self.screen
        pre, post = [], []
        if s.charset:  # shift-out active: our text must use G0
            pre.append("\x0f")
            post.append("\x0e")
        if mo.IRM in s.mode:
            pre.append("\x1b[4l")
            post.append("\x1b[4h")
        if mo.DECOM in s.mode:
            pre.append("\x1b[?6l")
            post.append("\x1b[?6h")
        # Put the cursor and the current style back.
        x, y = s.cursor.x, s.cursor.y
        if mo.DECOM in s.mode and s.margins:
            y -= s.margins.top
        if x >= s.columns:
            # Pending wrap: redraw the last cell so the terminal wraps on the
            # next character exactly as it would have.
            col = s.columns - 1
            unit = self.drawn.get(s.cursor.y, {}).get(col)
            if unit is not None:
                char, text = unit.char, unit.text
            else:
                char = s.buffer[s.cursor.y][col]
                text = char.data or " "
            post.append("\x1b[%d;%dH" % (y + 1, s.columns))
            post.append(sgr(char) + text)
        else:
            post.append("\x1b[%d;%dH" % (y + 1, x + 1))
        post.append(sgr(s.cursor.attrs))
        return "".join(pre) + "".join(parts) + "".join(post)
