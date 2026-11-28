"""Speech / silence detection from OBS InputVolumeMeters events.

OBS sends ~20 events/s per input with, for each channel, three linear values
[magnitude, peak, input_peak] in 0..1. We convert the loudest channel peak to
dBFS and apply a threshold with hang-over (hysteresis in time).
"""
from __future__ import annotations

import math
import threading
import time


def mul_to_db(m: float) -> float:
    return -120.0 if m <= 1e-6 else 20.0 * math.log10(m)


class SilenceTracker:
    def __init__(self, input_name: str, silence_db: float = -45.0, clock=time.monotonic):
        self.input_name, self.silence_db, self.clock = input_name, silence_db, clock
        self._lock = threading.Lock()
        self._last_voice = clock()
        self.level_db = -120.0
        self.seen = False  # True once we got a meter for our input

    def on_meters(self, event: dict) -> None:
        for inp in event.get("eventData", {}).get("inputs", []):
            if inp.get("inputName") != self.input_name:
                continue
            levels = inp.get("inputLevelsMul") or []
            peak = max((ch[1] for ch in levels if len(ch) > 1), default=0.0)
            db = mul_to_db(peak)
            with self._lock:
                self.seen = True
                self.level_db = db
                if db > self.silence_db:
                    self._last_voice = self.clock()

    def silent_for(self) -> float:
        """Seconds since the last frame above the threshold (0 if no meter data yet)."""
        with self._lock:
            if not self.seen:
                return 0.0
            return self.clock() - self._last_voice
