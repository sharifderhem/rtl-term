"""Compare our bidi + shaping with python-bidi and arabic-reshaper."""
import random

import pytest

from rtl_term.bidi import get_display
from rtl_term.shaping import shape

bidi = pytest.importorskip("bidi")
from bidi import get_display as ref_display  # noqa: E402
reshaper = pytest.importorskip("arabic_reshaper")

WORDS = ["مرحبا", "بالعالم", "هذا", "اختبار", "لا", "السلام", "عليكم", "الملف",
         "שלום", "עולם", "Claude", "API", "file.py", "v2", "123", "45.6", "٣٤٥",
         "(", ")", "،", ".", ":", "-", "!", "؟", "[x]", "«نص»", "10%", "$5",
         "مع", "كلمة", "English", "في", "الوسط", "خطأ", "error:", "#", "+1"]


def sentences(seed, count):
    rnd = random.Random(seed)
    for _ in range(count):
        yield " ".join(rnd.choice(WORDS) for _ in range(rnd.randint(1, 9)))


def test_bidi_matches_reference():
    bad = []
    for s in sentences(1, 3000):
        if get_display(s, mirror=False) != ref_display(s):
            bad.append((s, get_display(s, mirror=False), ref_display(s)))
    assert not bad, "%d mismatches, first: %r" % (len(bad), bad[:3])


def test_bidi_examples():
    assert get_display("مرحبا") == "ابحرم"
    assert get_display("hello") == "hello"
    assert get_display("قرأت file.py أمس") == "سمأ file.py تأرق"


SHAPE_CFG = reshaper.ArabicReshaper(configuration={
    "delete_harakat": False, "support_ligatures": True,
    "RIAL SIGN": False, "ARABIC LIGATURE ALLAH": False,
    "ARABIC LIGATURE BISMILLAH AR-RAHMAN AR-RAHEEM": False,
    "ARABIC LIGATURE JALLAJALALOUHOU": False,
    "ARABIC LIGATURE SALLALLAHOU ALAYHE WASALLAM": False,
})


def test_shaping_matches_reference():
    arabic = [w for w in WORDS if any("؀" <= c <= "ۿ" for c in w)]
    for w in arabic + ["سلام", "لأن", "إلا", "كلام", "پیام", "گفتگو", "مـثـال"]:
        ours = "".join(g for g in shape(list(w)) if g is not None)
        assert ours == SHAPE_CFG.reshape(w), w


def test_order_detection():
    from rtl_term.render import order_score
    from bidi import get_display as ref
    logical = "الطقس اليوم معتدل ولطيف، والسماء صافية مع نسيم خفيف"
    assert order_score(logical) > 0
    assert order_score(ref(logical)) < 0
    assert order_score("שלום עולם, מה נשמע היום") > 0
    assert order_score(ref("שלום עולם, מה נשמע היום")) < 0
    assert order_score("hello") == 0


def test_order_detection_short_input():
    from rtl_term.render import order_score
    assert order_score("مرحبا، أريد تعديل الملف config.py من فضلك") > 1
    assert order_score("كلضف نم config.py فلملا ليدعت ديرأ ،ابحرم") < -1
