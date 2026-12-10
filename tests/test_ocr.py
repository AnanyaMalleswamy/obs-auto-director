"""OCR title extraction tests. Tesseract is mocked, so these are deterministic and need no install,
except the single optional test at the bottom, which is skipped when Tesseract is missing."""
import shutil

import pytest
from PIL import Image

from obsdirector import ocr as ocrmod
from obsdirector.config import Config
from obsdirector.ocr import OcrSettings, TitleExtractor, clean_text, crop_title_region, pick_heading
from test_director_logic import FakeOBS, make, meter  # noqa: F401  (reuse the fake OBS + helpers)
from obsdirector.director import Director


def data(*words):
    """Fake pytesseract image_to_data dict. words: (text, conf, line, top, height, left)."""
    keys = ["text", "conf", "line_num", "top", "height", "left"]
    d = {k: [w[i] for w in words] for i, k in enumerate(keys)}
    d["block_num"] = [1] * len(words)
    d["par_num"] = [1] * len(words)
    return d


def extractor(fake, **cfg):
    ex = TitleExtractor(OcrSettings.from_config({"enabled": True, **cfg}))
    ex._run_tesseract = lambda img: fake
    return ex


IMG = Image.new("RGB", (640, 360), (255, 255, 255))


def test_clear_heading_extracted():
    ex = extractor(data(("System", 92, 1, 10, 40, 0), ("Architecture", 90, 1, 10, 40, 150),
                        ("small", 95, 2, 120, 14, 0), ("body", 95, 2, 120, 14, 60)))
    assert ex.extract(IMG) == "System Architecture"


def test_empty_output_returns_none():
    assert extractor(data()).extract(IMG) is None
    assert extractor(data(("", -1, 1, 0, 0, 0), ("  ", 10, 1, 0, 0, 0))).extract(IMG) is None


def test_low_confidence_rejected():
    ex = extractor(data(("Introduction", 20, 1, 10, 40, 0)))
    assert ex.extract(IMG) is None
    assert extractor(data(("Introduction", 20, 1, 10, 40, 0)), min_confidence=10).extract(IMG) == "Introduction"


def test_whitespace_and_punctuation_cleaned():
    assert clean_text("  |  Machine \n  Learning\t Basics  : ") == "Machine Learning Basics"


def test_paragraph_and_noise_rejected():
    long_line = " ".join(["word"] * 30)
    assert extractor(data(*[(w, 90, 1, 10, 30, i * 10) for i, w in enumerate(long_line.split())])).extract(IMG) is None
    assert extractor(data(("#$%^&*", 90, 1, 10, 40, 0))).extract(IMG) is None
    assert extractor(data(("a", 90, 1, 10, 40, 0))).extract(IMG) is None


def test_reading_order_prefers_largest_top_line():
    lines = [{"text": "Footnote text here", "conf": 90, "top": 5, "height": 12, "order": 0},
             {"text": "Real Heading", "conf": 90, "top": 40, "height": 50, "order": 1}]
    assert pick_heading(lines, 45) == "Real Heading"


def test_missing_tesseract_returns_none_and_warns_once(caplog):
    class TesseractNotFoundError(Exception):
        pass

    ex = TitleExtractor(OcrSettings(enabled=True))

    def boom(img):
        raise TesseractNotFoundError("tesseract is not installed")
    ex._run_tesseract = boom
    with caplog.at_level("WARNING", logger="obsdirector.ocr"):
        assert ex.extract(IMG) is None
        assert ex.extract(IMG) is None
    assert len([r for r in caplog.records if "Tesseract executable not found" in r.message]) == 1


def test_other_exception_returns_none():
    ex = TitleExtractor(OcrSettings(enabled=True))
    ex._run_tesseract = lambda img: (_ for _ in ()).throw(RuntimeError("bad"))
    assert ex.extract(IMG) is None


def test_crop_dimensions():
    img = Image.new("RGB", (1000, 500))
    assert crop_title_region(img, 0.30).size == (1000, 150)
    assert crop_title_region(img, 1.0).size == (1000, 500)
    assert ocrmod.preprocess(img, 0.30).size == (2500, 375)   # x2.5 upscale, grayscale
    assert ocrmod.preprocess(img, 0.30).mode == "L"


def test_config_defaults_and_validation():
    s = OcrSettings.from_config(Config.load(None)["ocr"])
    assert (s.enabled, s.language, s.title_crop_ratio, s.min_confidence, s.tesseract_cmd) == (False, "eng", 0.30, 45, "")
    assert OcrSettings.from_config(None).enabled is False
    with pytest.raises(ValueError):
        OcrSettings.from_config({"title_crop_ratio": 2})
    with pytest.raises(ValueError):
        OcrSettings.from_config({"min_confidence": 150})


def test_existing_toml_without_ocr_section_still_loads(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[director]\nslide_hold = 5.0\n')
    cfg = Config.load(p)
    assert cfg["ocr"]["enabled"] is False and cfg["director"]["slide_hold"] == 5.0


# ---- Director integration -------------------------------------------------------------------

def ocr_director(tmp_path, titles, enabled=True):
    """Director whose OCR returns titles in order (values may be None or an Exception)."""
    now = [0.0]
    cfg = Config.load(None, {"director": {"out_dir": str(tmp_path), "record": False},
                             "ocr": {"enabled": enabled}})
    obs = FakeOBS()
    d = Director(obs, cfg, clock=lambda: now[0])
    d.silence.on_meters(meter(0.2))
    calls = []
    it = iter(titles)

    def fake_extract(img):
        calls.append(img)
        v = next(it)
        if isinstance(v, Exception):
            raise v
        return v
    if d.ocr is not None:
        d.ocr.extract = fake_extract
    return d, obs, now, calls


def confirm_slide(d):
    d.detector.feed = lambda img: True
    d.check_slides()


def titles(d):
    return [c["title"] for c in d.chapters]


def test_director_uses_ocr_title(tmp_path):
    d, _, now, calls = ocr_director(tmp_path, ["System Architecture"])
    now[0] = 10; confirm_slide(d)
    assert titles(d) == ["System Architecture"] and len(calls) == 1


def test_director_falls_back_when_ocr_returns_none(tmp_path):
    d, _, now, _ = ocr_director(tmp_path, [None])
    now[0] = 10; confirm_slide(d)
    assert titles(d) == ["Slide 1"]


def test_director_survives_ocr_exception(tmp_path):
    d, _, now, _ = ocr_director(tmp_path, [RuntimeError("boom"), "Conclusion"])
    now[0] = 10; confirm_slide(d)
    now[0] = 30; confirm_slide(d)
    assert titles(d) == ["Slide 1", "Conclusion"]
    assert d.slide_count == 2 and d.state == "Director: Slides"


def test_director_ocr_disabled_keeps_original_behaviour(tmp_path):
    d, _, now, _ = ocr_director(tmp_path, [], enabled=False)
    assert d.ocr is None
    now[0] = 10; confirm_slide(d)
    assert titles(d) == ["Slide 1"]
    assert d._screenshot_width() == 320


def test_ocr_not_called_without_confirmed_change(tmp_path):
    d, _, now, calls = ocr_director(tmp_path, ["X"])
    d.detector.feed = lambda img: False
    for t in range(5):
        now[0] = t; d.check_slides()
    assert calls == [] and d.slide_count == 0


def test_multiple_slides_get_separate_titles(tmp_path):
    d, _, now, _ = ocr_director(tmp_path, ["Introduction", "Supervised Learning", None])
    for t in (10, 30, 50):
        now[0] = t; confirm_slide(d)
    assert titles(d) == ["Introduction", "Supervised Learning", "Slide 3"]
    assert [c["t"] for c in d.chapters] == sorted(c["t"] for c in d.chapters)


def test_ocr_titles_reach_exports(tmp_path):
    import json
    d, _, now, _ = ocr_director(tmp_path, ["Introduction", "System Architecture"])
    d.add_chapter("Start")
    now[0] = 20; confirm_slide(d)
    now[0] = 40; confirm_slide(d)
    now[0] = 60   # session must outlast the last chapter, or ffmetadata skips its zero length
    d.finish()
    assert [c["title"] for c in json.loads((d.dir / "chapters.json").read_text())] == ["Start", "Introduction", "System Architecture"]
    assert "00:40 System Architecture" in (d.dir / "chapters.txt").read_text()
    assert "title=System Architecture" in (d.dir / "ffmetadata.txt").read_text()


def test_ocr_enabled_requests_wide_screenshot(tmp_path):
    d, obs, now, _ = ocr_director(tmp_path, ["A"])
    d.check_slides()
    shots = [x for r, x in obs.requests if r == "GetSourceScreenshot"]
    assert shots[-1]["imageWidth"] == 1280


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract not installed")
def test_real_tesseract_reads_rendered_heading():
    pytest.importorskip("pytesseract")
    from PIL import ImageDraw, ImageFont
    img = Image.new("RGB", (960, 540), "white")
    try:
        font = ImageFont.load_default(size=56)
    except TypeError:
        pytest.skip("Pillow too old for scalable default font")
    ImageDraw.Draw(img).text((50, 40), "System Architecture", font=font, fill="black")
    assert TitleExtractor(OcrSettings(enabled=True)).extract(img) == "System Architecture"






def test_centered_heading_retries_full_slide():
    calls = []

    heading_data = data(
        ("Ready", 95, 1, 300, 60, 0),
        ("for", 95, 1, 300, 60, 150),
        ("Chapter", 95, 1, 300, 60, 250),
        ("Testing", 95, 1, 300, 60, 450),
    )

    ex = TitleExtractor(OcrSettings(enabled=True))

    def fake_tesseract(img):
        calls.append(img.size)

        # First crop cannot see the centered heading.
        if len(calls) == 1:
            return data()

        return heading_data

    ex._run_tesseract = fake_tesseract

    result = ex.extract(IMG)

    assert result == "Ready for Chapter Testing"
    assert len(calls) == 2
    assert calls[1][1] > calls[0][1]

