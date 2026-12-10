"""Configuration: defaults, TOML loading and per-OS OBS input kinds."""
from __future__ import annotations

import copy
import platform
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# OBS input kinds differ per platform. `obs-director kinds` lists what your OBS offers.
INPUT_KINDS = {
    "Linux":   {"screen": "xshm_input_v2", "camera": "v4l2_input", "mic": "pulse_input_capture", "text": "text_ft2_source_v2"},
    "Darwin":  {"screen": "screen_capture", "camera": "av_capture_input_v2", "mic": "coreaudio_input_capture", "text": "text_ft2_source_v2"},
    "Windows": {"screen": "monitor_capture", "camera": "dshow_input", "mic": "wasapi_input_capture", "text": "text_gdiplus_v3"},
}

DEFAULTS: dict[str, Any] = {
    "obs": {"url": "ws://127.0.0.1:4455", "password": ""},
    "sources": {
        # names of the OBS inputs the director uses / creates
        "slides": "Director Slides",
        "camera": "Director Camera",
        "mic": "Director Mic",
        "brb_text": "Director BRB Text",
        # input kinds; "auto" = pick from INPUT_KINDS for this OS
        "slides_kind": "auto", "camera_kind": "auto", "mic_kind": "auto", "text_kind": "auto",
        "slides_settings": {}, "camera_settings": {}, "mic_settings": {},
    },
    "scenes": {
        "slides": "Director: Slides",
        "camera": "Director: Camera",
        "pip": "Director: PiP",
        "brb": "Director: BRB",
        "pip_corner": "bottom-right",   # top-left | top-right | bottom-left | bottom-right
        "pip_scale": 0.25,              # camera width as a fraction of canvas width
        "brb_message": "We'll be right back",
    },
    "director": {
        "poll_interval": 1.0,      # s between slide screenshots
        "screenshot_width": 320,   # px, small is enough for change detection
        "slide_threshold": 10,     # dHash Hamming distance (0..64) that counts as a new slide
        "slide_hold": 6.0,         # s to show full-screen slides after a change
        "silence_db": -45.0,       # dBFS below which the mic counts as silent
        "silence_timeout": 8.0,    # s of silence before switching to BRB
        "min_dwell": 3.0,          # s minimum between automatic switches (except slide changes)
        "manual_lock": 15.0,       # s automatic switching pauses after a manual command
        "record": True,            # start/stop OBS recording with the session
        "embed_chapters": True,    # remux recording with chapters on exit (needs ffmpeg)
        "out_dir": "sessions",
    },
    "ocr": {                       # optional: use the slide heading as chapter title (needs Tesseract)
        "enabled": False,
        "language": "eng",
        "title_crop_ratio": 0.30,  # top fraction of the slide searched for the heading
        "min_confidence": 45,      # Tesseract word confidence 0..100
        "tesseract_cmd": "",       # explicit path to the tesseract executable; "" = from PATH
        "screenshot_width": 1280,  # px; screenshots are taken at least this wide while OCR is on
    },

}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))

    @classmethod
    def load(cls, path: str | Path | None, overrides: dict | None = None) -> "Config":
        d = copy.deepcopy(DEFAULTS)
        if path:
            with open(path, "rb") as f:
                d = _merge(d, tomllib.load(f))
        if overrides:
            d = _merge(d, overrides)
        return cls(d)

    def __getitem__(self, k: str) -> dict[str, Any]:
        return self.data[k]

    def kind(self, role: str) -> str:
        """Input kind for role in {screen, camera, mic, text}."""
        key = {"screen": "slides_kind", "camera": "camera_kind", "mic": "mic_kind", "text": "text_kind"}[role]
        v = self.data["sources"][key]
        if v != "auto":
            return v
        return INPUT_KINDS.get(platform.system(), INPUT_KINDS["Linux"])[role]


EXAMPLE_TOML = '''# obs-director configuration. Every key is optional; defaults shown.
[obs]
url = "ws://127.0.0.1:4455"
password = ""            # Tools > WebSocket Server Settings > Show Connect Info

[sources]
slides = "Director Slides"   # screen/window capture with the slides
camera = "Director Camera"
mic = "Director Mic"
# slides_kind = "xshm_input_v2"   # override auto-detected kinds; see `obs-director kinds`

[scenes]
pip_corner = "bottom-right"
pip_scale = 0.25

[director]
slide_threshold = 10
slide_hold = 6.0
silence_db = -45.0
silence_timeout = 8.0
record = true
'''
