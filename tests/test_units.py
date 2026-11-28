"""Unit tests: protocol auth, dHash detector, silence tracker, chapter formats."""
from PIL import Image, ImageDraw

from obsdirector.audio import SilenceTracker, mul_to_db
from obsdirector.chapters import fmt_ts, to_ffmetadata, to_youtube
from obsdirector.protocol import auth_string
from obsdirector.vision import SlideChangeDetector, dhash, hamming


def test_auth_string_is_deterministic_and_salted():
    a = auth_string("pw", "salt", "challenge")
    assert a == auth_string("pw", "salt", "challenge")
    assert a != auth_string("pw", "salt2", "challenge")
    assert len(a) == 44  # base64 of 32-byte sha256


def slide(color, text_rows, cursor=(0, 0)):
    img = Image.new("RGB", (320, 180), color)
    d = ImageDraw.Draw(img)
    for i in range(text_rows):
        d.rectangle((20, 30 + i * 30, 200, 44 + i * 30), fill=(255, 255, 255))
    x, y = cursor
    d.polygon([(x, y), (x + 6, y + 14), (x + 14, y + 6)], fill=(255, 255, 255))
    return img


def test_dhash_ignores_cursor_but_sees_new_slide():
    a, a2 = slide((30, 60, 90), 3, (100, 100)), slide((30, 60, 90), 3, (250, 40))
    b = slide((90, 30, 60), 1, (100, 100))
    assert hamming(dhash(a), dhash(a2)) < 10
    assert hamming(dhash(a), dhash(b)) >= 10


def test_detector_needs_confirmation():
    det = SlideChangeDetector(threshold=10, confirm=2)
    a, b = slide((30, 60, 90), 3), slide((90, 30, 60), 1)
    assert det.feed(a) is False      # first frame sets the reference
    assert det.feed(a) is False
    assert det.feed(b) is False      # change seen once -> candidate
    assert det.feed(b) is True       # confirmed
    assert det.feed(b) is False      # already current


def test_silence_tracker():
    now = [0.0]
    st = SilenceTracker("Mic", silence_db=-45, clock=lambda: now[0])
    ev = lambda lvl: {"eventData": {"inputs": [{"inputName": "Mic", "inputLevelsMul": [[lvl, lvl, lvl]]}]}}
    assert st.silent_for() == 0.0           # no data yet -> never "silent"
    st.on_meters(ev(0.2))                   # -14 dBFS speech
    now[0] = 5.0
    st.on_meters(ev(0.001))                 # -60 dBFS
    assert abs(st.silent_for() - 5.0) < 1e-9
    st.on_meters(ev(0.3))
    assert st.silent_for() == 0.0
    assert round(mul_to_db(0.1)) == -20


def test_chapter_formats():
    ch = [{"t": 0, "title": "Start"}, {"t": 65.5, "title": "Slide 1; intro"}, {"t": 3700, "title": "End"}]
    meta = to_ffmetadata(ch, total=3800)
    assert meta.startswith(";FFMETADATA1")
    assert "START=65500" in meta and "END=3700000" in meta
    assert "title=Slide 1\; intro" in meta        # ';' escaped
    assert to_youtube(ch).splitlines()[1] == "01:05 Slide 1; intro"
    assert fmt_ts(3700) == "1:01:40"
