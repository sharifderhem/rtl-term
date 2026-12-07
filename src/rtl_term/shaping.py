"""Arabic letter joining for terminals that draw one glyph per cell.

Terminals without shaping draw every Arabic letter in its isolated form, so
words look like separate letters. We replace each letter with its Unicode
"presentation form" (initial / medial / final / isolated), which fonts draw
so neighbouring cells connect. The tables are derived at import time from
Python's own Unicode database, so no extra dependency is needed and Persian
and Urdu letters are covered too.
"""

import unicodedata

FORMS = {}        # base letter -> {"isolated"|"final"|"initial"|"medial": glyph}
LAM_ALEF = {}     # alef variant -> {"isolated"|"final": ligature glyph}
LAM = "ل"
_ALEFS = {"آ", "أ", "إ", "ا"}
_JOIN_CAUSING = {"ـ", "‍"}  # tatweel, zero width joiner


def _build():
    # Standard block first so it wins over compatibility duplicates.
    for start, end in ((0xFE70, 0xFEFF), (0xFB50, 0xFDFF)):
        for cp in range(start, end + 1):
            decomp = unicodedata.decomposition(chr(cp))
            if not decomp.startswith("<"):
                continue
            tag, *codes = decomp.split()
            tag = tag.strip("<>")
            if tag not in ("isolated", "final", "initial", "medial"):
                continue
            base = "".join(chr(int(c, 16)) for c in codes)
            if len(base) == 1:
                FORMS.setdefault(base, {}).setdefault(tag, chr(cp))
            elif len(base) == 2 and base[0] == LAM and base[1] in _ALEFS:
                LAM_ALEF.setdefault(base[1], {}).setdefault(tag, chr(cp))


_build()


def joining_type(ch):
    """'D' joins both sides, 'R' joins only to the previous letter, None."""
    if ch in _JOIN_CAUSING:
        return "D"
    forms = FORMS.get(ch)
    if not forms:
        return None
    if "initial" in forms or "medial" in forms:
        return "D"
    return "R"


def shape(bases):
    """Shape a logical-order list of base characters.

    Returns a list of the same length: each item is the glyph to draw, or
    None when the character was merged into a lam-alef ligature (the caller
    removes it and pads elsewhere so the line keeps its width).
    """
    n = len(bases)
    types = [joining_type(b) for b in bases]
    out = list(bases)
    i = 0
    while i < n:
        b = bases[i]
        t = types[i]
        if t is None or b in _JOIN_CAUSING:
            i += 1
            continue
        prev_joins = i > 0 and types[i - 1] == "D" and out[i - 1] is not None
        # Lam + alef becomes one ligature glyph.
        if b == LAM and i + 1 < n and bases[i + 1] in LAM_ALEF:
            lig = LAM_ALEF[bases[i + 1]]
            out[i] = lig.get("final" if prev_joins else "isolated", b)
            out[i + 1] = None
            i += 2
            continue
        next_joins = i + 1 < n and types[i + 1] in ("D", "R")
        if t == "R":
            form = "final" if prev_joins else "isolated"
        elif prev_joins and next_joins:
            form = "medial"
        elif prev_joins:
            form = "final"
        elif next_joins:
            form = "initial"
        else:
            form = "isolated"
        forms = FORMS[b]
        out[i] = forms.get(form) or forms.get("isolated") or b
        i += 1
    return out
