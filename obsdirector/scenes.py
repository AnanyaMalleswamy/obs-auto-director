"""Create the director's scene layout in OBS (idempotent).

  Director: Slides  -> slides full screen (+ mic)
  Director: Camera  -> camera full screen (+ mic)
  Director: PiP     -> slides full screen + camera in a corner (+ mic)
  Director: BRB     -> "be right back" text (+ mic)
"""
from __future__ import annotations

import logging

from .client import OBSClient, is_already_exists
from .config import Config

log = logging.getLogger("obsdirector.scenes")


def _ensure_scene(obs: OBSClient, name: str) -> None:
    try:
        obs.request("CreateScene", {"sceneName": name})
        log.info("created scene %r", name)
    except Exception as e:
        if not is_already_exists(e):
            raise


def _item_id(obs: OBSClient, scene: str, source: str) -> int | None:
    r = obs.try_request("GetSceneItemId", {"sceneName": scene, "sourceName": source})
    return r["sceneItemId"] if r else None


def _ensure_input(obs: OBSClient, scene: str, name: str, kind: str, settings: dict) -> int:
    """Create input `name` inside `scene`, or add the existing input to the scene."""
    iid = _item_id(obs, scene, name)
    if iid is not None:
        return iid
    if obs.has_input(name):
        r = obs.request("CreateSceneItem", {"sceneName": scene, "sourceName": name})
        log.info("added existing input %r to %r", name, scene)
        return r["sceneItemId"]
    r = obs.request("CreateInput", {"sceneName": scene, "inputName": name, "inputKind": kind,
                                    "inputSettings": settings, "sceneItemEnabled": True})
    log.info("created input %r (%s) in %r", name, kind, scene)
    return r["sceneItemId"]


def _fit(
    obs: OBSClient,
    scene: str,
    item: int,
    x: float,
    y: float,
    w: float,
    h: float,
    align: int = 5,
    bounds_type: str = "OBS_BOUNDS_SCALE_INNER",
) -> None:
    """Place a scene item inside a box using OBS bounds (works without knowing the source size).
    align 5 = top|left (OBS_ALIGN_TOP=4 | OBS_ALIGN_LEFT=1); 0 = center."""
    obs.request("SetSceneItemTransform", {
        "sceneName": scene,
        "sceneItemId": item,
        "sceneItemTransform": {
            "positionX": x,
            "positionY": y,
            "alignment": align,
            "boundsType": bounds_type,
            "boundsAlignment": 0,
            "boundsWidth": w,
            "boundsHeight": h,
        },
    })

def setup(obs: OBSClient, cfg: Config) -> dict:
    src, sc = cfg["sources"], cfg["scenes"]
    v = obs.request("GetVideoSettings")
    W, H = float(v.get("baseWidth", 1920)), float(v.get("baseHeight", 1080))

    for name in (sc["slides"], sc["camera"], sc["pip"], sc["brb"]):
        _ensure_scene(obs, name)

  
    # full-screen slides  and camera
    s_item = _ensure_input(obs, sc["slides"], src["slides"], cfg.kind("screen"), src["slides_settings"])
    _fit(obs, sc["slides"], s_item, 0, 0, W, H, bounds_type="OBS_BOUNDS_SCALE_OUTER")
    c_item = _ensure_input(obs, sc["camera"], src["camera"], cfg.kind("camera"), src["camera_settings"])
    _fit(obs, sc["camera"], c_item, 0, 0, W, H)

    # picture in picture
    ps = _ensure_input(obs, sc["pip"], src["slides"], cfg.kind("screen"), src["slides_settings"])
    _fit(obs, sc["pip"], ps, 0, 0, W, H, bounds_type="OBS_BOUNDS_SCALE_OUTER")
    pc = _ensure_input(obs, sc["pip"], src["camera"], cfg.kind("camera"), src["camera_settings"])

    # Keep PiP compact and tucked cleanly inside the slide boundary
    pip_scale = min(sc["pip_scale"], 0.18)
    pw, ph, m = W * pip_scale, W * pip_scale * 9 / 16, 0.0#W * 0.015
    corner = sc["pip_corner"]
    x = m if "left" in corner else W - pw - m
    y = m if "top" in corner else H - ph - m
    _fit(obs, sc["pip"], pc, x, y, pw, ph)

    # BRB card
    t = _ensure_input(obs, sc["brb"], src["brb_text"], cfg.kind("text"),
                      {"text": sc["brb_message"], "font": {"face": "Sans", "size": 96, "style": "Bold"}})
    _fit(obs, sc["brb"], t, W * 0.1, H * 0.35, W * 0.8, H * 0.3)

    # mic in every scene so audio is recorded whatever is on program
    for scene in (sc["slides"], sc["camera"], sc["pip"], sc["brb"]):
        _ensure_input(obs, scene, src["mic"], cfg.kind("mic"), src["mic_settings"])

    obs.request("SetCurrentProgramScene", {"sceneName": sc["pip"]})
    return {"canvas": [W, H], "scenes": [sc["slides"], sc["camera"], sc["pip"], sc["brb"]]}
