"""The auto-director: a small state machine that switches OBS scenes.

Inputs : slide-change detector (screenshots), silence tracker (volume meters),
         manual commands (stdin), timers.
Outputs: SetCurrentProgramScene, recording start/stop, chapters, session log.

States are the four director scenes: PIP (default, presenter talking over
slides), SLIDES (a new slide just appeared -> show it full screen for a while),
CAMERA (manual only) and BRB (presenter silent for too long).
"""
from __future__ import annotations

import json
import logging
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import chapters as chap
from .audio import SilenceTracker
from .client import OBSClient
from .config import Config
from .ocr import OcrSettings, TitleExtractor
from .vision import SlideChangeDetector, decode_data_uri

log = logging.getLogger("obsdirector.director")

COMMANDS = {"s": "slides", "c": "camera", "p": "pip", "b": "brb", "a": "auto", "m": "mark", "q": "quit"}
MIN_CHAPTER_GAP = 1.0 #s chapters closer than this are merged into one


class Director:
    def __init__(self, obs: OBSClient, cfg: Config, out_dir: str | Path | None = None, clock=time.monotonic):
        self.obs, self.cfg, self.clock = obs, cfg, clock
        d = cfg["director"]
        self.d, self.sc, self.src = d, cfg["scenes"], cfg["sources"]
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = Path(out_dir or d["out_dir"]) / stamp
        (self.dir / "thumbs").mkdir(parents=True, exist_ok=True)
        self.events = open(self.dir / "events.jsonl", "w")
        self.detector = SlideChangeDetector(threshold=int(d["slide_threshold"]))
        self.ocr_cfg = OcrSettings.from_config(cfg.data.get("ocr"))
        self.ocr = TitleExtractor(self.ocr_cfg) if self.ocr_cfg.enabled else None
        self.silence = SilenceTracker(self.src["mic"], float(d["silence_db"]), clock=clock)
        self.cmds: queue.Queue[tuple[str, str]] = queue.Queue()  #replaced this with a queue of strings instead of tuples
        self.state = self.sc["pip"]
        self.state_since = clock()
        self.manual_until = 0.0
        self.slide_count = 0
        self.chapters: list[dict] = []
        self.t0 = clock()
        self.recording = False
        self.record_path: str | None = None
        self.switches = 0

    # -- helpers ------------------------------------------------------------
    def now_t(self) -> float:
        """Seconds on the recording timeline (OBS's own clock when recording)."""
        if self.recording:
            st = self.obs.try_request("GetRecordStatus")
            if st and st.get("outputActive"):
                return st.get("outputDuration", 0) / 1000.0
        return self.clock() - self.t0

    def log_event(self, kind: str, **kw) -> None:
        rec = {"wall": datetime.now().isoformat(timespec="milliseconds"), "t": round(self.now_t(), 3), "event": kind, **kw}
        self.events.write(json.dumps(rec) + "\n")
        self.events.flush()
        log.info("%-8s %s", kind, " ".join(f"{k}={v}" for k, v in kw.items()))

    def add_chapter(self, title: str) -> None: #replaced the previous add chapter becasue it was not merging chapters that were too close together
        t = round(self.now_t(), 3) if self.chapters else 0.0  # first chapter must start at 0
        merged = bool(self.chapters) and t - self.chapters[-1]["t"] < MIN_CHAPTER_GAP
        if merged:
            self.chapters[-1]["title"] = title  # collapse chapters that are too close together
        else:
            self.chapters.append({"t": t, "title": title})
            if self.recording:  # native marker (OBS >= 30.2, Hybrid MP4); only for chapters we kept
                self.obs.try_request("CreateRecordChapter", {"chapterName": title})
        self.log_event("chapter", title=title, merged=merged)

    def switch(self, scene: str, reason: str) -> None:
        if scene == self.state:
            return
        self.obs.request("SetCurrentProgramScene", {"sceneName": scene})
        self.log_event("switch", scene=scene, reason=reason, previous=self.state)
        self.state, self.state_since = scene, self.clock()
        self.switches += 1

    # -- inputs ---------------------------------------------------------------
    def _screenshot_width(self) -> int:
        w = int(self.d["screenshot_width"])
        if self.ocr is not None:  # 320 px is too small to read text; dHash resizes anyway
            w = max(w, int(self.cfg.data["ocr"].get("screenshot_width", 1280)))
        return w

    def slide_title(self, img) -> str:
        """Chapter title for a confirmed slide: OCR heading, else generic 'Slide N'."""
        generic = f"Slide {self.slide_count}"
        if self.ocr is None:
            return generic
        try:
            return self.ocr.extract(img) or generic
        except Exception as e:  # OCR must never interrupt recording
            log.warning("OCR error, using %r: %s", generic, e)
            return generic

    def check_slides(self) -> None:
        r = self.obs.try_request("GetSourceScreenshot", {
            "sourceName": self.src["slides"], "imageFormat": "png",
            "imageWidth": self._screenshot_width()})
        if not r:
            return
        img = decode_data_uri(r["imageData"])
        if self.detector.feed(img):
            self.slide_count += 1
            img.save(self.dir / "thumbs" / f"slide_{self.slide_count:03d}.png")
            self.log_event("slide", n=self.slide_count, distance=self.detector.last_distance)
            self.add_chapter(self.slide_title(img))
            if self.clock() >= self.manual_until:
                if self.state == self.sc["slides"]:
                    self.state_since = self.clock()  # another new slide: keep it on screen longer
                else:
                    self.switch(self.sc["slides"], "slide-change")
                    
    #replaced _stdin_reader with a version that puts tuples of (command, argument) into the queue instead of just strings
    def _stdin_reader(self) -> None:
        for line in sys.stdin:
            line = line.strip()
            c = line[:1].lower()
            if c in COMMANDS:
                self.cmds.put((COMMANDS[c], line[1:].strip()))  # "m Intro to RSA" -> ("mark", "Intro to RSA")
    #replaced handle_command with a version that takes a tuple of (command, argument) instead of just a string
    def handle_command(self, c: str, arg: str = "") -> bool:
        """Returns False when the session should end."""
        if c == "quit":
            return False
        if c == "mark":
            self.add_chapter(arg or f"Mark {len(self.chapters) + 1}")
        elif c == "auto":
            self.manual_until = 0
            self.log_event("auto")
        else:
            self.manual_until = self.clock() + float(self.d["manual_lock"])
            self.switch(self.sc[c], "manual")
        return True

    # -- policy ----------------------------------------------------------------
    def decide(self) -> None:
        now = self.clock()
        if now < self.manual_until:
            return
        silent = self.silence.silent_for()
        dwell = now - self.state_since
        timeout = float(self.d["silence_timeout"])
        if self.state == self.sc["slides"]:
            if dwell >= float(self.d["slide_hold"]):
                if silent >= timeout:
                    self.switch(self.sc["brb"], f"silence {silent:.0f}s")
                    self.add_chapter("Break")
                else:
                    self.switch(self.sc["pip"], "slide-hold-over")
            return
        if dwell < float(self.d["min_dwell"]):
            return
        if silent >= timeout and self.state != self.sc["brb"]:
            self.switch(self.sc["brb"], f"silence {silent:.0f}s")
            self.add_chapter("Break")
        elif self.state == self.sc["brb"] and silent < 1.0:
            self.switch(self.sc["pip"], "voice")
            self.add_chapter("Resumed")
        elif self.state == self.sc["camera"]:
            self.switch(self.sc["pip"], "manual-lock-over")

    # -- main loop -----------------------------------------------------------
    def run(self, duration: float | None = None, read_stdin: bool = True) -> dict:
        self.obs.on("InputVolumeMeters", self.silence.on_meters)
        self.obs.request("SetCurrentProgramScene", {"sceneName": self.state})
        if self.d["record"]:
            st = self.obs.request("GetRecordStatus")
            if not st.get("outputActive"):
                self.obs.request("StartRecord")
            self.recording = True
            time.sleep(0.3)
        self.t0 = self.clock()
        self.log_event("start", scene=self.state, record=self.recording)
        self.add_chapter("Start")
        if read_stdin and sys.stdin and sys.stdin.isatty():
            threading.Thread(target=self._stdin_reader, daemon=True).start()
            print("commands: s=slides c=camera p=pip b=brb a=auto m=mark q=quit (then Enter)", file=sys.stderr)

        next_poll = 0.0
        end = self.clock() + duration if duration else None
        try:
            while not self.obs.closed.is_set():
                now = self.clock()
                if end and now >= end:
                    break
                if now >= next_poll:
                    self.check_slides()
                    next_poll = now + float(self.d["poll_interval"])
                try:
                    cmd, arg = self.cmds.get_nowait()
                    if not self.handle_command(cmd, arg):
                        break
                except queue.Empty:
                    pass
                self.decide()
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass
        return self.finish()

    def finish(self) -> dict:
        total = self.now_t()
        if self.recording:
            r = self.obs.try_request("StopRecord") or {}
            self.record_path = r.get("outputPath")
            self.recording = False
        self.log_event("stop", recording=self.record_path, duration=round(total, 3))
        (self.dir / "chapters.json").write_text(json.dumps(self.chapters, indent=2))
        (self.dir / "chapters.txt").write_text(chap.to_youtube(self.chapters))
        (self.dir / "ffmetadata.txt").write_text(chap.to_ffmetadata(self.chapters, total))
        result = {"session_dir": str(self.dir), "chapters": len(self.chapters), "slides": self.slide_count,
                  "switches": self.switches, "recording": self.record_path, "duration": round(total, 3),
                  "recording_with_chapters": None}
        if self.d["embed_chapters"] and self.record_path and Path(self.record_path).exists():
            try:
                out = self.dir / (Path(self.record_path).stem + "-chapters.mkv")
                result["recording_with_chapters"] = str(chap.embed(self.record_path, self.chapters, out))
            except Exception as e:
                log.warning("could not embed chapters: %s", e)
        elif self.record_path:
            log.warning("recording %s is not on this machine; run `obs-director chapters` where it is", self.record_path)
        (self.dir / "summary.json").write_text(json.dumps(result, indent=2))
        self.events.close()
        return result
