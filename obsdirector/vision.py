"""Slide-change detection with a difference hash (dHash).

dHash: shrink to 9x8 grey, compare each pixel with its right neighbour ->
64 bits. Two images are "the same slide" if the Hamming distance between their
hashes is small. It ignores small noise (mouse cursor, video compression) but
reacts to a new slide layout. Students: compare with pixel MSE / SSIM.
"""
from __future__ import annotations

import base64
import io

from PIL import Image


def decode_data_uri(uri: str) -> Image.Image:
    """Decode 'data:image/png;base64,....' (GetSourceScreenshot imageData)."""
    if "," in uri:
        uri = uri.split(",", 1)[1]
    return Image.open(io.BytesIO(base64.b64decode(uri)))


def dhash(img: Image.Image, size: int = 8) -> int:
    g = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = g.tobytes()  # one byte per pixel, row-major
    bits = 0
    for row in range(size):
        for col in range(size):
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


class SlideChangeDetector:
    """Feed screenshots; returns True when a new slide appears.

    A change must be stable for `confirm` consecutive frames before it is
    reported, so animations/transitions do not produce several chapters.
    """

    def __init__(self, threshold: int = 10, confirm: int = 2):
        self.threshold, self.confirm = threshold, confirm
        self.current: int | None = None
        self._candidate: int | None = None
        self._count = 0
        self.last_distance = 0

    def feed(self, img: Image.Image) -> bool:
        h = dhash(img)
        if self.current is None:
            self.current = h
            return False
        self.last_distance = hamming(h, self.current)
        if self.last_distance < self.threshold:
            self._candidate, self._count = None, 0
            return False
        if self._candidate is not None and hamming(h, self._candidate) < self.threshold:
            self._count += 1
        else:
            self._candidate, self._count = h, 1
        if self._count >= self.confirm:
            self.current, self._candidate, self._count = h, None, 0
            return True
        return False
