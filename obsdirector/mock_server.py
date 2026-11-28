"""A mock OBS: a subset of the obs-websocket v5 server, for development and tests.

It lets you (and CI, and AI coding agents) run the whole director without OBS,
a screen or a microphone:

* scenes/inputs/scene items are kept in memory;
* GetSourceScreenshot renders synthetic "slides" that change every
  --slide-period seconds (with a moving cursor so the detector must ignore noise);
* InputVolumeMeters events follow a talk/silence pattern;
* StopRecord writes a real MKV (FFmpeg test pattern) of the recorded length.

Only the requests the director uses are implemented; others return code 204
(UnknownRequestType) exactly like a real server does.
"""
from __future__ import annotations

import base64
import io
import logging
import math
import random
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from websockets.sync.server import serve

from .protocol import RPC_VERSION, Op, Status, Sub, auth_string, msg, parse

log = logging.getLogger("obsdirector.mock")

PALETTE = [(31, 58, 96), (90, 30, 60), (20, 80, 60), (100, 70, 20), (60, 60, 60), (40, 40, 110)]


class MockOBS:
    def __init__(self, password: str = "", slide_period: float = 8.0, talk: float = 20.0, silence: float = 12.0,
                 record_dir: str = "mock-recordings", mic_name: str = "Director Mic"):
        self.password, self.slide_period, self.talk, self.silence = password, slide_period, talk, silence
        self.record_dir = Path(record_dir)
        self.mic_name = mic_name
        self.t_start = time.monotonic()
        self.lock = threading.Lock()
        self.scenes: dict[str, list[dict]] = {"Scene": []}
        self.inputs: dict[str, dict] = {}
        self.program = "Scene"
        self.next_item = 1
        self.rec_start: float | None = None
        self.rec_chapters: list[tuple[float, str]] = []
        self.clients: set = set()
        self.stats = {"requests": 0, "switches": 0}
        self.ready = threading.Event()
        self.port = 0

    # -- simulated world ------------------------------------------------------
    def elapsed(self) -> float:
        return time.monotonic() - self.t_start

    def slide_image(self, width: int) -> Image.Image:
        t = self.elapsed()
        n = int(self.talk_time() // self.slide_period)  # slides only advance while the presenter talks
        W, H = 640, 360
        img = Image.new("RGB", (W, H), PALETTE[n % len(PALETTE)])
        d = ImageDraw.Draw(img)
        try:
            big, small = ImageFont.load_default(size=44), ImageFont.load_default(size=20)
        except TypeError:  # Pillow < 10.1
            big = small = ImageFont.load_default()
        d.text((40, 30), f"Lecture slide {n + 1}", fill=(255, 255, 255), font=big)
        rnd = random.Random(n)
        for i in range(rnd.randint(2, 5)):
            y = 120 + i * 45
            d.rectangle((40, y + 8, 52, y + 20), fill=(255, 210, 0))
            d.text((70, y), "point " + "x" * rnd.randint(8, 30), fill=(230, 230, 230), font=small)
        if n % 3 == 1:  # some slides have a "figure"
            d.ellipse((420, 150, 600, 330), outline=(255, 255, 255), width=6)
        # moving mouse cursor = noise the detector must ignore
        cx, cy = 320 + 200 * math.sin(t), 180 + 120 * math.cos(t * 1.3)
        d.polygon([(cx, cy), (cx + 14, cy + 30), (cx + 30, cy + 14)], fill=(255, 255, 255))
        if width and width != W:
            img = img.resize((width, max(1, int(H * width / W))))
        return img

    def talk_time(self) -> float:
        cycle = self.talk + self.silence
        k, r = divmod(self.elapsed(), cycle)
        return k * self.talk + min(r, self.talk)

    def mic_level(self) -> float:
        """Linear peak 0..1 following a talk/silence cycle."""
        cycle = self.talk + self.silence
        if self.elapsed() % cycle < self.talk:
            return random.uniform(0.05, 0.5)   # about -26..-6 dBFS
        return random.uniform(0.0005, 0.002)  # about -66..-54 dBFS

    # -- request handlers ----------------------------------------------------
    def handle(self, rt: str, d: dict) -> tuple[int, dict | None, str | None]:
        with self.lock:
            self.stats["requests"] += 1
            fn = getattr(self, "r_" + rt, None)
            if fn is None:
                return Status.UNKNOWN_REQUEST_TYPE, None, f"Your request type is not valid: {rt}"
            try:
                return fn(d)
            except KeyError as e:
                return Status.MISSING_REQUEST_FIELD, None, f"missing field {e}"

    def r_GetVersion(self, d):
        return 100, {"obsVersion": "mock-30.2.0", "obsWebSocketVersion": "5.5.0", "rpcVersion": RPC_VERSION,
                     "platform": "mock", "availableRequests": sorted(n[2:] for n in dir(self) if n.startswith("r_"))}, None

    def r_GetVideoSettings(self, d):
        return 100, {"baseWidth": 1920, "baseHeight": 1080, "outputWidth": 1920, "outputHeight": 1080,
                     "fpsNumerator": 30, "fpsDenominator": 1}, None

    def r_GetSceneList(self, d):
        return 100, {"currentProgramSceneName": self.program,
                     "scenes": [{"sceneName": s, "sceneIndex": i} for i, s in enumerate(self.scenes)]}, None

    def r_GetCurrentProgramScene(self, d):
        return 100, {"sceneName": self.program, "currentProgramSceneName": self.program}, None

    def r_CreateScene(self, d):
        n = d["sceneName"]
        if n in self.scenes:
            return Status.RESOURCE_ALREADY_EXISTS, None, f"A source already exists by that scene name: {n}"
        self.scenes[n] = []
        self.broadcast("SceneCreated", {"sceneName": n, "isGroup": False}, Sub.SCENES)
        return 100, {"sceneUuid": str(uuid.uuid4())}, None

    def r_GetInputList(self, d):
        return 100, {"inputs": [{"inputName": k, "inputKind": v["kind"], "inputUuid": v["uuid"]}
                                for k, v in self.inputs.items()]}, None

    def r_GetInputKindList(self, d):
        kinds = ["xshm_input_v2", "pipewire-screen-capture-source", "v4l2_input", "pulse_input_capture",
                 "text_ft2_source_v2", "ffmpeg_source", "image_source", "color_source_v3"]
        return 100, {"inputKinds": kinds}, None

    def _add_item(self, scene: str, source: str) -> int:
        iid = self.next_item
        self.next_item += 1
        self.scenes[scene].append({"sceneItemId": iid, "sourceName": source, "transform": {}})
        return iid

    def r_CreateInput(self, d):
        scene, name = d["sceneName"], d["inputName"]
        if scene not in self.scenes:
            return Status.RESOURCE_NOT_FOUND, None, f"No scene was found by the name of `{scene}`."
        if name in self.inputs:
            return Status.RESOURCE_ALREADY_EXISTS, None, "A source already exists by that input name."
        self.inputs[name] = {"kind": d["inputKind"], "settings": d.get("inputSettings", {}), "uuid": str(uuid.uuid4())}
        return 100, {"inputUuid": self.inputs[name]["uuid"], "sceneItemId": self._add_item(scene, name)}, None

    def r_CreateSceneItem(self, d):
        scene, src = d["sceneName"], d["sourceName"]
        if scene not in self.scenes or (src not in self.inputs and src not in self.scenes):
            return Status.RESOURCE_NOT_FOUND, None, "scene or source not found"
        return 100, {"sceneItemId": self._add_item(scene, src)}, None

    def r_GetSceneItemId(self, d):
        for it in self.scenes.get(d["sceneName"], []):
            if it["sourceName"] == d["sourceName"]:
                return 100, {"sceneItemId": it["sceneItemId"]}, None
        return Status.RESOURCE_NOT_FOUND, None, "No scene items were found in the specified scene by that name."

    def r_GetSceneItemList(self, d):
        if d["sceneName"] not in self.scenes:
            return Status.RESOURCE_NOT_FOUND, None, "scene not found"
        return 100, {"sceneItems": [{"sceneItemId": i["sceneItemId"], "sourceName": i["sourceName"],
                                     "sceneItemTransform": i["transform"]} for i in self.scenes[d["sceneName"]]]}, None

    def r_SetSceneItemTransform(self, d):
        for it in self.scenes.get(d["sceneName"], []):
            if it["sceneItemId"] == d["sceneItemId"]:
                it["transform"].update(d["sceneItemTransform"])
                return 100, None, None
        return Status.RESOURCE_NOT_FOUND, None, "scene item not found"

    def r_SetCurrentProgramScene(self, d):
        n = d["sceneName"]
        if n not in self.scenes:
            return Status.RESOURCE_NOT_FOUND, None, f"No source was found by the name of `{n}`."
        if n != self.program:
            self.program = n
            self.stats["switches"] += 1
            self.broadcast("CurrentProgramSceneChanged", {"sceneName": n}, Sub.SCENES)
        return 100, None, None

    def r_GetSourceScreenshot(self, d):
        name = d["sourceName"]
        if name not in self.inputs and name not in self.scenes:
            return Status.RESOURCE_NOT_FOUND, None, f"No source was found by the name of `{name}`."
        fmt = d.get("imageFormat", "png")
        buf = io.BytesIO()
        self.slide_image(int(d.get("imageWidth", 640))).save(buf, format="PNG" if fmt == "png" else "JPEG")
        return 100, {"imageData": f"data:image/{fmt};base64," + base64.b64encode(buf.getvalue()).decode()}, None

    def r_GetRecordStatus(self, d):
        active = self.rec_start is not None
        dur = int((time.monotonic() - self.rec_start) * 1000) if active else 0
        return 100, {"outputActive": active, "outputPaused": False, "outputDuration": dur,
                     "outputTimecode": time.strftime("%H:%M:%S.000", time.gmtime(dur / 1000)), "outputBytes": dur * 250}, None

    def r_StartRecord(self, d):
        if self.rec_start is not None:
            return Status.OUTPUT_RUNNING, None, "The output is already running."
        self.rec_start, self.rec_chapters = time.monotonic(), []
        self.broadcast("RecordStateChanged", {"outputActive": True, "outputState": "OBS_WEBSOCKET_OUTPUT_STARTED",
                                              "outputPath": None}, Sub.OUTPUTS)
        return 100, None, None

    def r_CreateRecordChapter(self, d):
        if self.rec_start is None:
            return Status.OUTPUT_NOT_RUNNING, None, "The output is not running."
        self.rec_chapters.append((time.monotonic() - self.rec_start, d.get("chapterName", "")))
        return 100, None, None

    def r_StopRecord(self, d):
        if self.rec_start is None:
            return Status.OUTPUT_NOT_RUNNING, None, "The output is not running."
        dur = max(1.0, time.monotonic() - self.rec_start)
        self.rec_start = None
        self.record_dir.mkdir(parents=True, exist_ok=True)
        path = (self.record_dir / time.strftime("%Y-%m-%d %H-%M-%S.mkv")).resolve()
        if shutil.which("ffmpeg"):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=15:duration={dur:.2f}",
                            "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur:.2f}",
                            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path)], check=False)
        else:
            path.write_bytes(b"")
        self.broadcast("RecordStateChanged", {"outputActive": False, "outputState": "OBS_WEBSOCKET_OUTPUT_STOPPED",
                                              "outputPath": str(path)}, Sub.OUTPUTS)
        return 100, {"outputPath": str(path)}, None

    # -- transport -----------------------------------------------------------
    def broadcast(self, event_type: str, data: dict, bit: int) -> None:
        for c in list(self.clients):
            c.event(event_type, data, bit)

    def serve_forever(self, host: str = "127.0.0.1", port: int = 4455) -> None:
        with serve(lambda ws: _Conn(self, ws).run(), host, port, max_size=64 * 1024 * 1024) as server:
            self.server = server
            self.port = server.socket.getsockname()[1]
            self.ready.set()
            log.info("mock OBS listening on ws://%s:%d %s", host, self.port, "(password required)" if self.password else "(no auth)")
            server.serve_forever()


class _Conn:
    def __init__(self, obs: MockOBS, ws):
        self.obs, self.ws = obs, ws
        self.subs = 0
        self.lock = threading.Lock()
        self.alive = True

    def send(self, op: int, d: dict) -> None:
        with self.lock:
            self.ws.send(msg(op, d))

    def event(self, et: str, data: dict, bit: int) -> None:
        if self.subs & bit:
            try:
                self.send(Op.EVENT, {"eventType": et, "eventIntent": bit, "eventData": data})
            except Exception:
                self.alive = False

    def meters(self) -> None:
        while self.alive:
            time.sleep(0.05)  # 20 Hz like OBS
            if not self.subs & Sub.INPUT_VOLUME_METERS:
                continue
            lvl = self.obs.mic_level()
            data = {"inputs": [{"inputName": self.obs.mic_name, "inputUuid": "mic",
                                "inputLevelsMul": [[lvl * 0.7, lvl, lvl], [lvl * 0.7, lvl, lvl]]}]}
            self.event("InputVolumeMeters", data, Sub.INPUT_VOLUME_METERS)

    def run(self) -> None:
        hello = {"obsWebSocketVersion": "5.5.0", "rpcVersion": RPC_VERSION}
        salt = challenge = ""
        if self.obs.password:
            salt, challenge = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
            hello["authentication"] = {"salt": salt, "challenge": challenge}
        self.send(Op.HELLO, hello)
        try:
            op, d = parse(self.ws.recv(timeout=10))
        except Exception:
            return
        if op != Op.IDENTIFY:
            self.ws.close(4007, "NotIdentified")
            return
        if self.obs.password and d.get("authentication") != auth_string(self.obs.password, salt, challenge):
            self.ws.close(4009, "AuthenticationFailed")
            return
        self.subs = int(d.get("eventSubscriptions", Sub.ALL))
        self.send(Op.IDENTIFIED, {"negotiatedRpcVersion": RPC_VERSION})
        self.obs.clients.add(self)
        threading.Thread(target=self.meters, daemon=True).start()
        try:
            for raw in self.ws:
                op, d = parse(raw)
                if op == Op.REQUEST:
                    code, data, comment = self.obs.handle(d.get("requestType", ""), d.get("requestData") or {})
                    st = {"result": code == Status.SUCCESS, "code": code}
                    if comment:
                        st["comment"] = comment
                    resp = {"requestType": d.get("requestType"), "requestId": d.get("requestId"), "requestStatus": st}
                    if data is not None:
                        resp["responseData"] = data
                    self.send(Op.REQUEST_RESPONSE, resp)
                elif op == Op.REIDENTIFY:
                    self.subs = int(d.get("eventSubscriptions", self.subs))
                    self.send(Op.IDENTIFIED, {"negotiatedRpcVersion": RPC_VERSION})
        except Exception as e:
            log.debug("client gone: %s", e)
        finally:
            self.alive = False
            self.obs.clients.discard(self)
