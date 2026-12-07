"""A compact Unicode Bidirectional Algorithm (UAX #9) for one line of text.

Implements the implicit part of the algorithm (rules W1-W7, N1-N2, I1-I2,
L1-L2 and bracket mirroring). Explicit embeddings/isolates are treated as
neutrals: agent output practically never contains them, and a terminal line
is a poor place to honour them anyway.

Works on a list of bidi classes, so the caller can reorder any objects
(terminal cells with colours) and not just characters.
"""

import unicodedata

_STRONG = ("L", "R", "AL")
_EXPLICIT = {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI", "BN"}
_WHITESPACE_LIKE = {"WS", "S", "B", "LRE", "RLE", "LRO", "RLO", "PDF",
                    "LRI", "RLI", "FSI", "PDI", "BN"}

_MIRROR_PAIRS = "()[]{}<>«»‹›⁅⁆⁽⁾₍₎≤≥⟨⟩⟪⟫⦃⦄"
MIRROR = {}
for _a, _b in zip(_MIRROR_PAIRS[::2], _MIRROR_PAIRS[1::2]):
    MIRROR[_a] = _b
    MIRROR[_b] = _a


def bidi_class(ch):
    if not ch:
        return "WS"
    return unicodedata.bidirectional(ch[0]) or "L"


def base_level(classes):
    """P2/P3: direction of the first strong character (0 = LTR, 1 = RTL)."""
    for c in classes:
        if c == "L":
            return 0
        if c in ("R", "AL"):
            return 1
    return 0


_OPENERS = {"(": ")", "[": "]", "{": "}"}


def _bracket_pairs(chars):
    """BD16: matching bracket pairs, as (open index, close index), sorted."""
    pairs, stack = [], []
    for i, ch in enumerate(chars):
        if ch in _OPENERS:
            if len(stack) == 63:
                break
            stack.append((_OPENERS[ch], i))
        elif ch in (")", "]", "}"):
            for depth in range(len(stack) - 1, -1, -1):
                if stack[depth][0] == ch:
                    pairs.append((stack[depth][1], i))
                    del stack[depth:]
                    break
    return sorted(pairs)


def _resolve_brackets(t, chars, base, sos):
    """N0: a bracket pair takes the direction of what it encloses."""
    e = "R" if base & 1 else "L"
    for o, c in _bracket_pairs(chars):
        strong = {"L" if x == "L" else "R" for x in t[o + 1:c] if x in ("L", "R", "EN", "AN")}
        if not strong:
            continue
        if e in strong:
            d = e
        else:
            ctx = sos
            for k in range(o - 1, -1, -1):
                if t[k] in ("L", "R", "EN", "AN"):
                    ctx = "L" if t[k] == "L" else "R"
                    break
            d = ctx if ctx != e else e
        t[o] = t[c] = d


def resolve_levels(classes, base, chars=None):
    n = len(classes)
    t = ["ON" if c in _EXPLICIT else c for c in classes]
    sos = eos = "R" if base & 1 else "L"

    # W1: NSM takes the type of the previous character.
    prev = sos
    for i in range(n):
        if t[i] == "NSM":
            t[i] = prev
        prev = t[i]
    # W2: EN after AL becomes AN.
    last = sos
    for i in range(n):
        if t[i] in _STRONG:
            last = t[i]
        elif t[i] == "EN" and last == "AL":
            t[i] = "AN"
    # W3
    t = ["R" if c == "AL" else c for c in t]
    # W4
    for i in range(1, n - 1):
        if t[i] == "ES" and t[i - 1] == "EN" == t[i + 1]:
            t[i] = "EN"
        elif t[i] == "CS" and t[i - 1] == t[i + 1] and t[i - 1] in ("EN", "AN"):
            t[i] = t[i - 1]
    # W5: ET next to EN becomes EN.
    i = 0
    while i < n:
        if t[i] == "ET":
            j = i
            while j < n and t[j] == "ET":
                j += 1
            if (i > 0 and t[i - 1] == "EN") or (j < n and t[j] == "EN"):
                for k in range(i, j):
                    t[k] = "EN"
            i = j
        else:
            i += 1
    # W6
    t = ["ON" if c in ("ES", "ET", "CS") else c for c in t]
    # W7: EN after L (or sos L) becomes L.
    last = sos
    for i in range(n):
        if t[i] in ("L", "R"):
            last = t[i]
        elif t[i] == "EN" and last == "L":
            t[i] = "L"
    # N0: paired brackets.
    if chars is not None:
        _resolve_brackets(t, chars, base, sos)
    # N1/N2: neutrals take the surrounding direction, else the base one.
    i = 0
    while i < n:
        if t[i] not in ("L", "R", "EN", "AN"):
            j = i
            while j < n and t[j] not in ("L", "R", "EN", "AN"):
                j += 1
            before = sos if i == 0 else ("L" if t[i - 1] == "L" else "R")
            after = eos if j == n else ("L" if t[j] == "L" else "R")
            d = before if before == after else sos
            for k in range(i, j):
                t[k] = d
            i = j
        else:
            i += 1
    # I1/I2
    levels = []
    for c in t:
        if base & 1:
            levels.append(base + 1 if c in ("L", "EN", "AN") else base)
        else:
            levels.append(base + 1 if c == "R" else base + 2 if c in ("EN", "AN") else base)
    # L1: trailing whitespace goes back to the base level.
    for i in range(n - 1, -1, -1):
        if classes[i] in _WHITESPACE_LIKE:
            levels[i] = base
        else:
            break
    return levels


def visual_order(levels):
    """L2: return logical indices in visual (left-to-right) order."""
    order = list(range(len(levels)))
    if not levels:
        return order
    high = max(levels)
    low_odd = min((lv for lv in levels if lv & 1), default=high + 1)
    for lv in range(high, low_odd - 1, -1):
        i = 0
        n = len(order)
        while i < n:
            if levels[order[i]] >= lv:
                j = i
                while j < n and levels[order[j]] >= lv:
                    j += 1
                order[i:j] = order[i:j][::-1]
                i = j
            else:
                i += 1
    return order


def reorder(classes, base=None, chars=None):
    """Return (visual order of logical indices, levels).

    chars (first character of each item) enables bracket-pair resolution.
    """
    if base is None:
        base = base_level(classes)
    levels = resolve_levels(classes, base, chars)
    return visual_order(levels), levels


def get_display(text, base=None, mirror=True):
    """String convenience wrapper (used by tests)."""
    classes = [bidi_class(c) for c in text]
    order, levels = reorder(classes, base, text)
    out = []
    for i in order:
        ch = text[i]
        if mirror and levels[i] & 1:
            ch = MIRROR.get(ch, ch)
        out.append(ch)
    return "".join(out)
