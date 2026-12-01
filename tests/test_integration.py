"""End-to-end: mock OBS server + setup + director, no OBS needed (~15 s)."""
import json
import shutil
import threading

import pytest

from obsdirector.chapters import read_chapters
from obsdirector.client import OBSClient
from obsdirector.config import Config
from obsdirector.director import Director
from obsdirector.mock_server import MockOBS
from obsdirector.protocol import Sub
from obsdirector.scenes import setup


@pytest.fixture()
def mock(tmp_path):
    m = MockOBS(password="pw", slide_period=3.0, talk=6.0, silence=6.0, record_dir=str(tmp_path / "rec"))
    threading.Thread(target=m.serve_forever, kwargs={"port": 0}, daemon=True).start()
    assert m.ready.wait(5)
    return m


def test_setup_is_idempotent(mock):
    cfg = Config.load(None)
    with OBSClient(f"ws://127.0.0.1:{mock.port}", "pw") as obs:
        setup(obs, cfg)
        n_inputs = len(mock.inputs)
        setup(obs, cfg)  # second run must not duplicate anything
        assert len(mock.inputs) == n_inputs == 4
        assert {"Director: Slides", "Director: Camera", "Director: PiP", "Director: BRB"} <= set(mock.scenes)
        pip = {i["sourceName"]: i["transform"] for i in mock.scenes["Director: PiP"]}
        assert pip["Director Camera"]["boundsWidth"] == pytest.approx(1920 * 0.18)



def test_setup_is_idempotent(mock):
    cfg = Config.load(None)
    with OBSClient(f"ws://127.0.0.1:{mock.port}", "pw") as obs:
        setup(obs, cfg)
        n_inputs = len(mock.inputs)
        setup(obs, cfg)  # second run must not duplicate anything
        assert len(mock.inputs) == n_inputs == 4
        assert {"Director: Slides", "Director: Camera", "Director: PiP", "Director: BRB"} <= set(mock.scenes)
        pip = {i["sourceName"]: i["transform"] for i in mock.scenes["Director: PiP"]}
        assert pip["Director Camera"]["boundsWidth"] == pytest.approx(1920 * 0.18)


def test_slides_use_scale_outer_and_pip_is_flush_bottom_right(mock):
    cfg = Config.load(None, {"scenes": {"pip_scale": 0.25, "pip_corner": "bottom-right"}})
    with OBSClient(f"ws://127.0.0.1:{mock.port}", "pw") as obs:
        res = setup(obs, cfg)

    W, H = res["canvas"]
    slides_scene = {i["sourceName"]: i["transform"] for i in mock.scenes["Director: Slides"]}
    pip_scene = {i["sourceName"]: i["transform"] for i in mock.scenes["Director: PiP"]}

    # Slides fill the canvas edge-to-edge (removes aspect-ratio black bars)
    assert slides_scene["Director Slides"]["boundsType"] == "OBS_BOUNDS_SCALE_OUTER"
    assert pip_scene["Director Slides"]["boundsType"] == "OBS_BOUNDS_SCALE_OUTER"

    # PiP camera is capped at 0.18 and anchored flush to bottom-right (margin = 0.0)
    cam = pip_scene["Director Camera"]
    expected_w = W * 0.18
    expected_h = expected_w * 9 / 16
    assert cam["boundsWidth"] == pytest.approx(expected_w)
    assert cam["boundsHeight"] == pytest.approx(expected_h)
    assert cam["positionX"] == pytest.approx(W - expected_w)
    assert cam["positionY"] == pytest.approx(H - expected_h)


def test_pip_respects_smaller_scale_and_top_left_corner(mock):
    cfg = Config.load(None, {"scenes": {"pip_scale": 0.15, "pip_corner": "top-left"}})
    with OBSClient(f"ws://127.0.0.1:{mock.port}", "pw") as obs:
        res = setup(obs, cfg)

    W, _ = res["canvas"]
    pip_scene = {i["sourceName"]: i["transform"] for i in mock.scenes["Director: PiP"]}
    cam = pip_scene["Director Camera"]

    assert cam["boundsWidth"] == pytest.approx(W * 0.15)
    assert cam["boundsHeight"] == pytest.approx(W * 0.15 * 9 / 16)
    assert cam["positionX"] == pytest.approx(0.0)
    assert cam["positionY"] == pytest.approx(0.0)


def test_director_session(mock, tmp_path):
    cfg = Config.load(None, {"director": {"poll_interval": 0.5, "slide_hold": 2.0, "silence_timeout": 3.0,
                                          "min_dwell": 1.0, "out_dir": str(tmp_path / "sessions")}})
    with OBSClient(f"ws://127.0.0.1:{mock.port}", "pw", subscriptions=Sub.ALL | Sub.INPUT_VOLUME_METERS) as obs:
        setup(obs, cfg)
        res = Director(obs, cfg).run(duration=14, read_stdin=False)
    assert res["slides"] >= 2, res
    assert res["switches"] >= 2, res
    events = [json.loads(l) for l in open(f"{res['session_dir']}/events.jsonl")]
    reasons = {e.get("reason", "").split()[0] for e in events if e["event"] == "switch"}
    assert "slide-change" in reasons
    assert "silence" in reasons, "mock goes silent for 6 s; BRB should trigger after 3 s"
    if shutil.which("ffmpeg"):
        chs = read_chapters(res["recording_with_chapters"])
        assert chs[0]["title"] == "Start" and len(chs) >= 3
