"""Output split at any byte boundary must give the same final screen."""
import random

import pyte

from rtl_term.core import Processor


def stream():
    rnd = random.Random(7)
    words = ["مرحبا", "بالعالم", "اختبار", "config.py", "main()", "(هل هذا صحيح؟)", "١٢", "3"]
    parts = ["\x1b[?2026h", "\x1b]0;العنوان title\x07", "\x1b[?25l"]
    for i in range(60):
        parts.append("\x1b[%d;%dH" % (rnd.randint(1, 20), rnd.randint(1, 5)))
        parts.append("\x1b[38;2;%d;%d;%dm" % (rnd.randint(0, 255), 100, 50))
        parts.append(" ".join(rnd.choice(words) for _ in range(rnd.randint(1, 8))))
        parts.append("\x1b[39m\x1b[K")
        if i % 7 == 0:
            parts.append("\r\n" * rnd.randint(1, 3))
        if i % 11 == 0:
            parts.append("\x1b[?2026l\x1b[?2026h\x1bP+q544e\x1b\\\x1b7\x1b8")
    return "".join(parts).encode()


def final_screen(data, sizes):
    p = Processor(60, 20)
    term = pyte.Screen(60, 20)
    st = pyte.ByteStream(term)
    i = 0
    while i < len(data):
        n = sizes(i)
        st.feed(p.feed(data[i:i + n]))
        i += n
    st.feed(p.flush_held())
    return term.display


def test_split_anywhere_gives_same_screen():
    data = stream()
    whole = final_screen(data, lambda i: len(data))
    assert final_screen(data, lambda i: 1) == whole
    rnd = random.Random(3)
    for _ in range(20):
        assert final_screen(data, lambda i: rnd.randint(1, 40)) == whole
