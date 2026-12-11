
"""obs-director command line."""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from pathlib import Path

from . import __version__
from . import chapters as chap
from .client import OBSClient
from .config import EXAMPLE_TOML, Config
from .protocol import Sub


def _client(cfg: Config, args, meters: bool = False) -> OBSClient:
    subs = Sub.ALL | (Sub.INPUT_VOLUME_METERS if meters else 0)
    return OBSClient(
        args.url or cfg["obs"]["url"],
        args.password if args.password is not None else cfg["obs"]["password"],
        subscriptions=subs,
    )


def _cfg(args) -> Config:
    over: dict = {}
    if getattr(args, "no_record", False):
        over.setdefault("director", {})["record"] = False
    if getattr(args, "out_dir", None):
        over.setdefault("director", {})["out_dir"] = args.out_dir
    return Config.load(args.config, over)


def cmd_doctor(args) -> int:
    ok = True
    print(f"obs-director {__version__}, python {sys.version.split()[0]}")
    print(("[ OK ] ffmpeg " if shutil.which("ffmpeg") else "[WARN] ffmpeg missing (chapters cannot be embedded) ")
          + (shutil.which("ffmpeg") or ""))
    cfg = _cfg(args)
    try:
        with _client(cfg, args) as obs:
            v = obs.request("GetVersion")
            print(f"[ OK ] connected: OBS {v.get('obsVersion')} / obs-websocket {v.get('obsWebSocketVersion')} on {v.get('platform')}")
            scenes = [s["sceneName"] for s in obs.request("GetSceneList")["scenes"]]
            print(f"[ OK ] scenes: {scenes}")
            for need in ("GetSourceScreenshot", "SetCurrentProgramScene", "StartRecord", "CreateRecordChapter"):
                have = need in v.get("availableRequests", [need])
                print(f"[{' OK ' if have else 'WARN'}] request {need}")
    except Exception as e:
        print(f"[FAIL] cannot talk to OBS at {args.url or cfg['obs']['url']}: {e}")
        print("       Is OBS (or `obs-director mock`) running with Tools > WebSocket Server Settings > Enable?")
        ok = False
    return 0 if ok else 1


def cmd_kinds(args) -> int:
    cfg = _cfg(args)
    with _client(cfg, args) as obs:
        for k in obs.request("GetInputKindList").get("inputKinds", []):
            print(k)
    return 0


def cmd_init_config(args) -> int:
    p = Path(args.path)
    if p.exists() and not args.force:
        print(f"{p} exists (use --force)", file=sys.stderr)
        return 1
    p.write_text(EXAMPLE_TOML)
    print(f"wrote {p}")
    return 0


def cmd_setup(args) -> int:
    from .scenes import setup
    cfg = _cfg(args)
    with _client(cfg, args) as obs:
        print(json.dumps(setup(obs, cfg)))
    return 0


def cmd_run(args) -> int:
    from .director import Director
    cfg = _cfg(args)
    with _client(cfg, args, meters=True) as obs:
        if not args.skip_setup:
            from .scenes import setup
            setup(obs, cfg)
        res = Director(obs, cfg).run(duration=args.duration, read_stdin=not args.no_stdin)
    print(json.dumps(res))
    return 0


def cmd_chapters(args) -> int:
    sess = Path(args.session)
    chs = json.loads((sess / "chapters.json").read_text())
    out = Path(args.out) if args.out else sess / (Path(args.recording).stem + "-chapters.mkv")
    chap.embed(args.recording, chs, out, title=args.title or "")
    print(json.dumps({"output": str(out), "chapters": chap.read_chapters(out)}))
    return 0


def cmd_mock(args) -> int:
    from .mock_server import MockOBS
    MockOBS(password=args.password or "", slide_period=args.slide_period, talk=args.talk, silence=args.silence,
            record_dir=args.record_dir).serve_forever(args.host, args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="obs-director", description="Automatic lecture director for OBS Studio / OBS Studio Rust")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--config", "-c", help="TOML config file (see `init-config`)")
        sp.add_argument("--url", help="obs-websocket URL (default ws://127.0.0.1:4455)")
        sp.add_argument("--password", help="obs-websocket password")
        return sp

    common(sub.add_parser("doctor", help="check connection and capabilities")).set_defaults(fn=cmd_doctor)
    common(sub.add_parser("kinds", help="list input kinds your OBS supports")).set_defaults(fn=cmd_kinds)
    ic = sub.add_parser("init-config", help="write an example director.toml")
    ic.add_argument("path", nargs="?", default="director.toml")
    ic.add_argument("--force", action="store_true")
    ic.set_defaults(fn=cmd_init_config)
    common(sub.add_parser("setup", help="create the director scenes (idempotent)")).set_defaults(fn=cmd_setup)

    r = common(sub.add_parser("run", help="run the auto-director"))
    r.add_argument("--duration", type=float, help="stop after N seconds (default: until q / Ctrl+C)")
    r.add_argument("--no-record", action="store_true", help="do not start/stop OBS recording")
    r.add_argument("--no-stdin", action="store_true", help="ignore keyboard commands")
    r.add_argument("--skip-setup", action="store_true", help="assume scenes already exist")
    r.add_argument("--out-dir", help="where session folders are written (default ./sessions)")
    r.set_defaults(fn=cmd_run)

    c = sub.add_parser("chapters", help="embed a session's chapters into a recording")
    c.add_argument("--session", required=True, help="session folder (contains chapters.json)")
    c.add_argument("--recording", required=True)
    c.add_argument("--out")
    c.add_argument("--title")
    c.set_defaults(fn=cmd_chapters)

    m = sub.add_parser("mock", help="run a mock OBS websocket server (no OBS needed)")
    m.add_argument("--host", default="127.0.0.1")
    m.add_argument("--port", type=int, default=4455)
    m.add_argument("--password", default="")
    m.add_argument("--slide-period", type=float, default=8.0, help="seconds per synthetic slide")
    m.add_argument("--talk", type=float, default=20.0, help="seconds of speech per cycle")
    m.add_argument("--silence", type=float, default=12.0, help="seconds of silence per cycle")
    m.add_argument("--record-dir", default="mock-recordings")
    m.set_defaults(fn=cmd_mock)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s", datefmt="%H:%M:%S", stream=sys.stderr)
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        logging.getLogger("obsdirector").error("%s", e)
        if args.verbose:
            raise
        return 1


if __name__ == "__main__":
    sys.exit(main())
