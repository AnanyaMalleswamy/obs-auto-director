"""Director policy tests with a fake OBS and a fake clock (no OBS, no sockets, instant)."""
import base64
import io
import json
import threading

from PIL import Image

from obsdirector.chapters import to_youtube
from obsdirector.config import Config
from obsdirector.director import Director


class FakeOBS:
    """Records every request the director sends; answers screenshots with a tiny PNG."""

    def __init__(self):
        self.requests = []
        self.closed = threading.Event()
        buf = io.BytesIO()
        Image.new("RGB", (32, 18), (10, 20, 30)).save(buf, "PNG")
        self.png = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def on(self, *_):
        pass

    def request(self, rtype, data=None, check=True):
        self.requests.append((rtype, data))
        return {}

    def try_request(self, rtype, data=None):
        self.requests.append((rtype, data))
        return {"imageData": self.png} if rtype == "GetSourceScreenshot" else {}

    def scene_switches(self):
        return [d["sceneName"] for r, d in self.requests if r == "SetCurrentProgramScene"]

    def native_chapters(self):
        return [d["chapterName"] for r, d in self.requests if r == "CreateRecordChapter"]


def meter(level):
    return {"eventData": {"inputs": [{"inputName": "Director Mic", "inputLevelsMul": [[level] * 3]}]}}


def make(tmp_path, recording=False):
    now = [0.0]
    cfg = Config.load(None, {"director": {"out_dir": str(tmp_path), "record": False,
                                          "slide_hold": 6.0, "silence_timeout": 8.0,
                                          "min_dwell": 3.0, "manual_lock": 15.0}})
    obs = FakeOBS()
    d = Director(obs, cfg, clock=lambda: now[0])
    d.recording = recording          # chapters use the fake clock unless OBS reports a duration
    d.silence.on_meters(meter(0.2))  # first meter: from now on silence is measurable
    return d, obs, now


def slide_change(d):
    d.detector.feed = lambda img: True   # pretend vision.py confirmed a new slide
    d.check_slides()


def test_slide_change_goes_to_slides_then_back_to_pip(tmp_path):
    d, obs, now = make(tmp_path)
    now[0] = 10; d.silence.on_meters(meter(0.2))
    slide_change(d)
    assert d.state == "Director: Slides"
    now[0] = 12; d.silence.on_meters(meter(0.2)); d.decide()
    assert d.state == "Director: Slides"        # slide_hold (6 s) not over yet
    now[0] = 17; d.silence.on_meters(meter(0.2)); d.decide()
    assert d.state == "Director: PiP"
    assert obs.scene_switches() == ["Director: Slides", "Director: PiP"]


def test_second_slide_change_extends_hold_without_new_switch(tmp_path):
    d, obs, now = make(tmp_path)
    now[0] = 10; slide_change(d)
    now[0] = 14; slide_change(d)                 # new slide while still on Slides
    now[0] = 18; d.silence.on_meters(meter(0.2)); d.decide()
    assert d.state == "Director: Slides"         # hold restarted at t=14, ends at 20
    assert obs.scene_switches() == ["Director: Slides"]   # exactly one request


def test_brb_after_timeout_and_resume(tmp_path):
    d, obs, now = make(tmp_path)
    d.silence.on_meters(meter(0.2))                    # loud at t=0
    now[0] = 7;  d.decide(); assert d.state == "Director: PiP"      # 7 s < 8 s
    now[0] = 9;  d.decide(); assert d.state == "Director: BRB"      # 9 s >= 8 s
    now[0] = 12; d.silence.on_meters(meter(0.3)); d.decide()
    assert d.state == "Director: PiP"                               # voice is back
    assert [c["title"] for c in d.chapters] == ["Break", "Resumed"]


def test_no_repeated_requests_while_silent(tmp_path):
    d, obs, now = make(tmp_path)
    for t in range(9, 40):
        now[0] = t; d.decide()
    assert obs.scene_switches() == ["Director: BRB"]    # one request, not one per tick


def test_manual_override_blocks_automation_until_lock_expires(tmp_path):
    d, obs, now = make(tmp_path)
    now[0] = 1; d.handle_command("camera")
    assert d.state == "Director: Camera"
    now[0] = 5; slide_change(d)                          # slide change during lock
    assert d.state == "Director: Camera"                 # ignored (but chapter still recorded)
    assert any(c["title"].startswith("Slide") for c in d.chapters)
    now[0] = 12; d.silence.on_meters(meter(0.2)); d.decide()
    assert d.state == "Director: Camera"                 # still locked (until t=16)
    now[0] = 17; d.silence.on_meters(meter(0.2)); d.decide()
    assert d.state == "Director: PiP"                    # lock over -> automatic again


def test_auto_command_clears_lock_immediately(tmp_path):
    d, obs, now = make(tmp_path)
    now[0] = 1; d.handle_command("brb")
    assert d.state == "Director: BRB"
    now[0] = 5; d.silence.on_meters(meter(0.2))
    d.handle_command("auto"); d.decide()
    assert d.state == "Director: PiP"                    # voice present, lock cleared


def test_quit_command_ends_session(tmp_path):
    d, _, _ = make(tmp_path)
    assert d.handle_command("quit") is False


def test_chapters_sorted_and_close_ones_merged(tmp_path):
    d, obs, now = make(tmp_path, recording=True)
    # recording=True but FakeOBS has no outputActive -> falls back to the fake clock
    d.add_chapter("Start")
    now[0] = 0.4; d.add_chapter("Slide 1")               # < 1 s after Start -> merged
    now[0] = 30; d.add_chapter("Slide 2")
    now[0] = 45; d.add_chapter("Break")
    ts = [c["t"] for c in d.chapters]
    assert ts == sorted(ts) and ts[0] == 0.0
    assert [c["title"] for c in d.chapters] == ["Slide 1", "Slide 2", "Break"]
    # native OBS markers must match the kept chapters (merged one is NOT sent again)
    assert obs.native_chapters() == ["Start", "Slide 2", "Break"]


def test_mark_command_with_and_without_title(tmp_path):
    d, _, now = make(tmp_path)
    d.add_chapter("Start")
    now[0] = 20; d.handle_command("mark", "Intro to RSA")
    now[0] = 40; d.handle_command("mark")
    assert [c["title"] for c in d.chapters] == ["Start", "Intro to RSA", "Mark 3"]


def test_events_log_has_reason_for_every_switch(tmp_path):
    d, obs, now = make(tmp_path)
    now[0] = 10; slide_change(d)
    d.events.flush()
    rows = [json.loads(l) for l in open(d.dir / "events.jsonl")]
    sw = [r for r in rows if r["event"] == "switch"]
    assert sw and all({"scene", "reason", "previous", "t", "wall"} <= r.keys() for r in sw)


def test_youtube_text_respects_10s_minimum():
    ch = [{"t": 0, "title": "Start"}, {"t": 4, "title": "Slide 1"}, {"t": 15, "title": "Slide 2"},
          {"t": 20, "title": "Break"}, {"t": 40, "title": "Resumed"}]
    lines = to_youtube(ch).splitlines()
    assert lines == ["00:00 Start", "00:15 Slide 2", "00:40 Resumed"]