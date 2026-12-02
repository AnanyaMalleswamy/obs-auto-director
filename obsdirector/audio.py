"""Speech / silence detection from OBS InputVolumeMeters events.

OBS sends ~20 events/s per input. Each channel has three linear values
[magnitude, peak, input_peak] in 0..1. We take the loudest channel peak,
convert it to dBFS, and remember when the level was last above silence_db.
silent_for() is the time since that moment. The director compares it with
silence_timeout and decides when to switch scenes.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Callable

FLOOR_DB = -120.0   # reported for digital silence
MIN_LINEAR = 1e-6   # linear levels at or below this count as digital silence


def mul_to_db(m: float) -> float:
    return FLOOR_DB if m <= MIN_LINEAR else 20.0 * math.log10(m)


class SilenceTracker:
    def __init__(
        self,
        input_name: str,
        silence_db: float = -45.0,
        clock=time.monotonic,
        on_sample: Callable[[float, float], None] | None = None,
    ):
        self.input_name, self.silence_db, self.clock = input_name, silence_db, clock
        self.on_sample = on_sample  # optional (t, dbfs) callback, e.g. a CSV logger
        self._lock = threading.Lock()
        self._last_voice = 0.0      # set when the first meter arrives
        self.level_db = FLOOR_DB
        self.seen = False           # True once we got a meter for our input

    def on_meters(self, event: dict) -> None:
        for inp in event.get("eventData", {}).get("inputs", []):
            if inp.get("inputName") != self.input_name:
                continue
            levels = inp.get("inputLevelsMul") or []
            peak = max((ch[1] for ch in levels if len(ch) > 1), default=0.0)
            db = mul_to_db(peak)
            now = self.clock()
            with self._lock:
                if not self.seen:
                    self._last_voice = now  # start the silence timer at the first meter
                self.seen = True
                self.level_db = db
                if db > self.silence_db:
                    self._last_voice = now
            if self.on_sample:
                self.on_sample(now, db)

    def silent_for(self) -> float:
        """Seconds since the last level above silence_db (0 if no meter data yet)."""
        with self._lock:
            if not self.seen:
                return 0.0
            return self.clock() - self._last_voice
