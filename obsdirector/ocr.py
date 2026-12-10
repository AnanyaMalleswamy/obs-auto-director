"""OCR slide-heading extraction (extended goal).

Given a slide screenshot, return the slide's heading as a short string, or None
when no reliable heading is found. This module never talks to OBS and never
creates chapters; slide-change detection stays in vision.py (dHash).

Pipeline: crop the top part of the slide -> grayscale -> upscale -> autocontrast
-> Tesseract word data -> group words into lines -> score lines (confidence,
size, position) -> clean -> reject unreliable/paragraph-like text.

pytesseract and the Tesseract executable are optional; if either is missing
`TitleExtractor.extract` logs one warning and returns None.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageOps

log = logging.getLogger("obsdirector.ocr")

MAX_TITLE_CHARS = 80       # longer than this is a paragraph, not a heading
MAX_TITLE_WORDS = 12
MIN_TITLE_CHARS = 3
UPSCALE = 2.5              # Tesseract works best on text ~30 px tall
MIN_ALNUM_RATIO = 0.6      # share of letters/digits in a usable heading


@dataclass
class OcrSettings:
    enabled: bool = False
    language: str = "eng"
    title_crop_ratio: float = 0.30
    min_confidence: float = 45.0
    tesseract_cmd: str = ""

    @classmethod
    def from_config(cls, section: dict[str, Any] | None) -> "OcrSettings":
        s = section or {}
        ratio = float(s.get("title_crop_ratio", 0.30))
        if not 0.05 <= ratio <= 1.0:
            raise ValueError(f"ocr.title_crop_ratio must be between 0.05 and 1.0, got {ratio}")
        conf = float(s.get("min_confidence", 45))
        if not 0 <= conf <= 100:
            raise ValueError(f"ocr.min_confidence must be between 0 and 100, got {conf}")
        return cls(enabled=bool(s.get("enabled", False)), language=str(s.get("language", "eng")) or "eng",
                   title_crop_ratio=ratio, min_confidence=conf, tesseract_cmd=str(s.get("tesseract_cmd", "") or ""))


def crop_title_region(img: Image.Image, ratio: float = 0.30) -> Image.Image:
    """Top `ratio` of the image (full width)."""
    h = max(1, int(round(img.height * ratio)))
    return img.crop((0, 0, img.width, min(h, img.height)))


def preprocess(img: Image.Image, ratio: float = 0.30) -> Image.Image:
    """Crop the title region, convert to grey, upscale and stretch contrast."""
    g = crop_title_region(img, ratio).convert("L")
    g = g.resize((max(1, int(g.width * UPSCALE)), max(1, int(g.height * UPSCALE))), Image.Resampling.LANCZOS)
    g = ImageOps.autocontrast(g, cutoff=1)
    # Tesseract prefers dark text on a light background; flip dark slides.
    if sum(g.resize((32, 32)).tobytes()) / 1024 < 110:
        g = ImageOps.invert(g)
    return g


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text.strip(" \t|_~`'\".,;:-–—•·*")


def _lines_from_data(data: dict[str, list], min_conf: float) -> list[dict]:
    """Group Tesseract image_to_data words into lines (reading order)."""
    lines: dict[tuple, dict] = {}
    n = len(data.get("text", []))
    for i in range(n):
        word = (data["text"][i] or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            continue
        if not word or conf < 0:      # conf -1 = layout element without text
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        ln = lines.setdefault(key, {"words": [], "confs": [], "top": data["top"][i], "heights": [], "order": i})
        ln["words"].append((data["left"][i], word))
        ln["confs"].append(conf)
        ln["heights"].append(data["height"][i])
        ln["top"] = min(ln["top"], data["top"][i])
    out = []
    for ln in lines.values():
        words = [w for _, w in sorted(ln["words"])]
        out.append({"text": clean_text(" ".join(words)), "conf": sum(ln["confs"]) / len(ln["confs"]),
                    "top": ln["top"], "height": sum(ln["heights"]) / len(ln["heights"]), "order": ln["order"]})
    return [l for l in out if l["text"]]


def _usable(text: str) -> bool:
    if not (MIN_TITLE_CHARS <= len(text) <= MAX_TITLE_CHARS) or len(text.split()) > MAX_TITLE_WORDS:
        return False
    alnum = sum(c.isalnum() for c in text)
    if alnum / len(text) < MIN_ALNUM_RATIO or not any(c.isalpha() for c in text):
        return False
    return True


def pick_heading(lines: list[dict], min_conf: float) -> str | None:
    """Choose the heading line: reliable, usable, large and high on the slide."""
    cands = [l for l in lines if l["conf"] >= min_conf and _usable(l["text"])]
    if not cands:
        return None
    # Prefer the tallest text (headings are the biggest); break ties by reading order.
    tallest = max(l["height"] for l in cands)
    big = [l for l in cands if l["height"] >= 0.75 * tallest]
    big.sort(key=lambda l: (l["top"], l["order"]))
    best = big[0]
    # Join a wrapped heading: a following big line directly below the first one.
    parts = [best]
    for l in big[1:]:
        prev = parts[-1]
        if 0 < l["top"] - prev["top"] <= 1.8 * prev["height"] and len(" ".join(p["text"] for p in parts + [l])) <= MAX_TITLE_CHARS:
            parts.append(l)
    title = clean_text(" ".join(p["text"] for p in parts))
    return title if _usable(title) else None


class TitleExtractor:
    """Wraps pytesseract. Build once per session; call `extract(img)` per confirmed slide."""

    def __init__(self, settings: OcrSettings):
        self.s = settings
        self._warned = False

    def _warn_once(self, msg: str) -> None:
        if not self._warned:
            log.warning(msg)
            self._warned = True

    def _run_tesseract(self, img: Image.Image) -> dict[str, list]:
        import pytesseract  # imported lazily: optional dependency
        if self.s.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = self.s.tesseract_cmd
        return pytesseract.image_to_data(img, lang=self.s.language, config="--psm 6",
                                         output_type=pytesseract.Output.DICT)

    
    def extract(self, img: Image.Image) -> str | None:
        """Extract a slide heading, retrying against the entire slide if needed."""
        try:
            # First attempt: configured title region.
            # Second attempt: entire slide, including centered/lower headings.
            ratios = list(dict.fromkeys([
                self.s.title_crop_ratio,
                1.0
            ]))

            for ratio in ratios:
                processed = preprocess(img, ratio)
                data = self._run_tesseract(processed)

                lines = _lines_from_data(data, self.s.min_confidence)
                title = pick_heading(lines, self.s.min_confidence)

                if title:
                    log.info("OCR extracted slide title: %s", title)
                    return title

            log.warning("OCR could not identify a reliable slide heading.")
            return None

        except ImportError:
            self._warn_once(
                'OCR disabled: install it using pip install -e ".[ocr]"'
            )

        except Exception as e:
            if type(e).__name__ == "TesseractNotFoundError":
                self._warn_once(
                    "Tesseract executable not found. "
                    "Check ocr.tesseract_cmd."
                )
            else:
                log.exception("OCR extraction failed: %s", e)

        return None
