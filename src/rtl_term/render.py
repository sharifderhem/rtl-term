"""Turn one logical terminal row into the cells to draw for its RTL parts."""

import functools
import re
import unicodedata

from pyte import graphics

from .bidi import MIRROR, bidi_class, reorder
from .shaping import shape

RTL_RE = re.compile("[֐-ࣿיִ-﷿ﹰ-﻿]")
# Box drawing, block elements: UI chrome that must never move.
_BARRIER_RE = re.compile("[─-▟]")
# A list marker / prompt glyph at the start of a segment stays in place:
# "⏺ ", "• ", "> ", "- ", "1. ", "2) ".
_PREFIX_RE = re.compile(r"(?:[^\w\s(\[{«\"'“‘]+|\d+[.)])\s")


class Unit:
    """One visible glyph: a character (plus combining marks) and its style."""

    __slots__ = ("x", "text", "width", "char")

    def __init__(self, x, text, width, char):
        self.x = x
        self.text = text
        self.width = width
        self.char = char  # pyte Char, for colours and styles


def row_units(line, columns, default_char):
    units = []
    used = [x for x, c in line.items() if c.data not in (" ", "")]
    end = min(columns, max(used) + 2) if used else 0
    x = 0
    while x < end:
        ch = line[x]
        text = ch.data
        width = 1
        if x + 1 < columns:
            nxt = line[x + 1]
            if nxt.data == "" and text:
                width = 2
        if text == "":
            text = " "
        units.append(Unit(x, text, width, ch))
        x += width
    return units


def row_has_rtl(line):
    return RTL_RE.search("".join([c.data for c in line.values()])) is not None


def segments(units):
    """Split a row into runs separated by UI chrome or 2+ spaces.

    Yields (start, end) unit index ranges, stripped of surrounding spaces and
    of a leading list marker / prompt glyph.
    """
    n = len(units)
    key = "".join(u.text[0] for u in units)
    barrier = [bool(_BARRIER_RE.match(c)) for c in key]
    for i in range(n):
        if key[i] == " " and ((i > 0 and key[i - 1] == " ") or (i + 1 < n and key[i + 1] == " ")):
            barrier[i] = True
    i = 0
    while i < n:
        if barrier[i]:
            i += 1
            continue
        j = i
        while j < n and not barrier[j]:
            j += 1
        s, e = i, j
        while s < e and key[s] == " ":
            s += 1
        while e > s and key[e - 1] == " ":
            e -= 1
        m = _PREFIX_RE.match(key, s, e)
        if m:
            s = m.end()
        if s < e:
            yield s, e
        i = j


def _shape_units(units):
    """Shape a logical-order list of units; drop lam-alef partners.

    Returns (shaped units, number of cells freed by ligatures).
    """
    shaped = shape([u.text[0] for u in units])
    out = []
    pad = 0
    for u, glyph in zip(units, shaped):
        if glyph is None:  # merged into a lam-alef ligature
            pad += u.width
            continue
        out.append(Unit(u.x, glyph + u.text[1:], u.width, u.char))
    return out, pad


def _pad(n, like):
    return [Unit(-1, " ", 1, like.char) for _ in range(n)]


def visual_segment(units):
    """Shape and reorder a logical-order run of units; returns units to draw."""
    logical, pad = _shape_units(units)
    logical += _pad(pad, units[-1])
    classes = [bidi_class(u.text) for u in logical]
    order, levels = reorder(classes, chars=[u.text[0] for u in logical])
    out = []
    for i in order:
        u = logical[i]
        if levels[i] & 1 and u.text[0] in MIRROR:
            u = Unit(u.x, MIRROR[u.text[0]] + u.text[1:], u.width, u.char)
        out.append(u)
    return out


def shape_visual_segment(units):
    """The program already wrote this run in visual order: only join letters.

    Reversing gives right-to-left reading order for the Arabic words, which is
    what joining needs; the result is reversed back.
    """
    shaped, pad = _shape_units(units[::-1])
    return _pad(pad, units[0]) + shaped[::-1]


# --- logical vs visual order detection ---------------------------------------
# Some programs (e.g. Claude Code) already reverse RTL text themselves; others
# write it in normal (logical) order. Word shapes tell them apart: in logical
# order Arabic words start with "ال" and end with "ة"/"ى", Hebrew final letters
# end words. In visual order all of that appears mirrored.

_WORD_RE = re.compile("[\u0621-\u064a\u0671-\u06d3\u06d5\u06fa-\u06ff\u05d0-\u05ea]{3,}")
_END_ONLY = set("ةىךםןףץ")
_LETTER = "\u0621-\u064a\u0671-\u06d3\u06d5\u06fa-\u06ff\u05d0-\u05ea"
# Punctuation follows the word it ends: "مرحبا،" in logical order, "،ابحرم" in
# visual order.
_PUNCT_AFTER_RE = re.compile("[%s][،؛؟.!:,;?]+(?=\\s|$)" % _LETTER)
_PUNCT_BEFORE_RE = re.compile("(?:^|(?<=\\s))[،؛؟.!:,;?]+[%s]" % _LETTER)


def order_score(text):
    """> 0: looks logical, < 0: looks already visual, 0: no evidence."""
    # Letters that only end words are strong evidence (2); "ال"/"لا" is weaker
    # (1), since words like "أهلا" / "مثلا" really do end in "لا".
    score = 0
    for w in _WORD_RE.findall(text):
        if w.startswith("ال"):
            score += 1
        if w.endswith("لا"):
            score -= 1
        if w[-1] in _END_ONLY:
            score += 2
        if w[0] in _END_ONLY:
            score -= 2
    score += 2 * len(_PUNCT_AFTER_RE.findall(text))
    score -= 2 * len(_PUNCT_BEFORE_RE.findall(text))
    return score


class OrderState:
    """Remembers what a program writes, for lines with no evidence."""

    def __init__(self, mode="auto"):
        self.mode = mode          # "auto", "logical" or "visual"
        self.last = "logical"

    def decide(self, text):
        if self.mode != "auto":
            return self.mode
        score = order_score(text)
        if abs(score) >= 2:
            self.last = "logical" if score > 0 else "visual"
        return self.last


def rtl_spans(line, columns, default_char, order=None):
    """Return [(column, [units in visual order])] for each RTL segment."""
    units = row_units(line, columns, default_char)
    spans = []
    for s, e in segments(units):
        seg = units[s:e]
        if any(RTL_RE.search(u.text) for u in seg):
            key = "".join(u.text[0] for u in seg)
            mode = order.decide(key) if order else "logical"
            fix = shape_visual_segment if mode == "visual" else visual_segment
            spans.append((seg[0].x, fix(seg)))
    return spans


def logical_span(line, start, end, columns, default_char):
    units = [u for u in row_units(line, columns, default_char) if start <= u.x < end]
    return (start, units)


# --- SGR -------------------------------------------------------------------

def _inverse(*tables):
    out = {}
    for t in tables:
        for code, name in t.items():
            out.setdefault(name, code)
    return out


_FG = _inverse(graphics.FG_ANSI, graphics.FG_AIXTERM)
_BG = _inverse(graphics.BG_ANSI, graphics.BG_AIXTERM)
_IDX256 = {}
for _i, _hex in enumerate(graphics.FG_BG_256):
    if _i >= 16:
        _IDX256.setdefault(_hex, _i)


def _color(value, table, extended):
    if value == "default":
        return None
    if value in table:
        return str(table[value])
    if len(value) == 6:
        if value in _IDX256:
            return "%d;5;%d" % (extended, _IDX256[value])
        try:
            r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
        except ValueError:
            return None
        return "%d;2;%d;%d;%d" % (extended, r, g, b)
    return None


@functools.lru_cache(maxsize=4096)
def sgr(ch):
    codes = ["0"]
    if ch.bold:
        codes.append("1")
    if ch.italics:
        codes.append("3")
    if ch.underscore:
        codes.append("4")
    if ch.blink:
        codes.append("5")
    if ch.reverse:
        codes.append("7")
    if ch.strikethrough:
        codes.append("9")
    fg = _color(ch.fg, _FG, 38)
    if fg:
        codes.append(fg)
    bg = _color(ch.bg, _BG, 48)
    if bg:
        codes.append(bg)
    return "\x1b[" + ";".join(codes) + "m"


def draw_units(units):
    out = []
    last = None
    for u in units:
        style = sgr(u.char)
        if style != last:
            out.append(style)
            last = style
        out.append(u.text)
    return "".join(out)


def is_combining_like(ch):
    return unicodedata.category(ch) in ("Mn", "Me")
