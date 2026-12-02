#!/usr/bin/env python3
"""Log the microphone level from live OBS to CSV for the silence experiment.

Two ways to add labels (markers) to the CSV:

1. --script FILE (recommended): the logger follows a fixed timeline and prints
   what to do on screen, e.g. "PAUSE: stay quiet for 4 s". Markers are written
   automatically, so you only talk or stay quiet on cue. Example file:
       talk 10
       pause 4
       talk 6
       break 15
       talk 10

2. Typed markers (optional): run without --script and type a label + Enter:
   pause:1, break:1, talk.

Examples:
  python scripts/silence_log.py --password PW --script examples/example_script.txt --out runs/run1.csv
  python scripts/silence_log.py --password PW --out runs/quiet_room.csv --duration 120

Run obs-director in another terminal at the same time to watch the scene switching.

Output columns: t (seconds since start), dbfs (blank on marker rows), marker (blank on sample rows).
"""
from __future__ import annotations

import argparse
import csv
import math
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from obsdirector.audio import SilenceTracker  # noqa: E402
from obsdirector.client import OBSClient  # noqa: E402
from obsdirector.protocol import Sub  # noqa: E402

KINDS = ("talk", "pause", "break")
PROMPTS = {
    "talk": "TALK: speak normally",
    "pause": "PAUSE: stay quiet, as if thinking",
    "break": "BREAK: stay quiet for the whole time",
}


def parse_script(path: Path) -> list[tuple[str, float]]:
    """Read lines like 'pause 4' (kind and seconds). '#' starts a comment."""
    steps: list[tuple[str, float]] = []
    for n, raw in enumerate(path.read_text().splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 2 or parts[0].lower() not in KINDS:
            raise ValueError(f"{path}:{n}: expected 'talk|pause|break SECONDS', got {raw!r}")
        secs = float(parts[1])
        if secs <= 0:
            raise ValueError(f"{path}:{n}: seconds must be positive")
        steps.append((parts[0].lower(), secs))
    if not steps:
        raise ValueError(f"{path}: no steps found")
    return steps


def run_script(steps, write, now, stop: threading.Event) -> None:
    """Show each step on screen and write its marker to the CSV."""
    for i, (kind, secs) in enumerate(steps, start=1):
        if stop.is_set():
            return
        label = f"{kind}:{i}"
        write([f"{now():.3f}", "", label])
        print(f"\n[{i}/{len(steps)}] {PROMPTS[kind]}  ({secs:g} s)", file=sys.stderr, flush=True)
        end = now() + secs
        shown = None
        while now() < end and not stop.is_set():
            secs_left = math.ceil(end - now())
            if secs_left != shown:
                shown = secs_left
                print(f"    {secs_left} s left", file=sys.stderr, flush=True)
            time.sleep(0.1)
    print("\nScript finished.", file=sys.stderr, flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="ws://127.0.0.1:4455")
    ap.add_argument("--password", default="")
    ap.add_argument("--input", default="Director Mic", help="OBS input name of the microphone")
    ap.add_argument("--out", required=True, help="CSV file to write")
    ap.add_argument("--script", help="timeline file (talk/pause/break SECONDS per line)")
    ap.add_argument("--duration", type=float, default=None,
                    help="without --script: stop after N seconds")
    a = ap.parse_args()

    steps = parse_script(Path(a.script)) if a.script else None

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    f = out.open("w", newline="")
    writer = csv.writer(f)
    writer.writerow(["t", "dbfs", "marker"])
    lock = threading.Lock()
    t0 = time.monotonic()
    stop = threading.Event()

    def now() -> float:
        return time.monotonic() - t0

    def write(row) -> None:
        with lock:
            writer.writerow(row)
            f.flush()

    def on_sample(t: float, db: float) -> None:
        write([f"{t:.3f}", f"{db:.2f}", ""])

    tracker = SilenceTracker(a.input, clock=now, on_sample=on_sample)

    def read_markers() -> None:
        if not sys.stdin or not sys.stdin.isatty():
            return
        for line in sys.stdin:
            label = line.strip()
            if label:
                write([f"{now():.3f}", "", label])
                print(f"marker at {now():.1f}s: {label}", file=sys.stderr)

    if steps is None:
        threading.Thread(target=read_markers, daemon=True).start()

    obs = OBSClient(a.url, a.password, subscriptions=Sub.ALL | Sub.INPUT_VOLUME_METERS).connect()
    obs.on("InputVolumeMeters", tracker.on_meters)
    try:
        if steps is not None:
            total = sum(s for _, s in steps)
            print(f"logging '{a.input}' to {out}; script has {len(steps)} steps, about {total:g} s.",
                  file=sys.stderr, flush=True)
            print("Starting in 5 seconds. Get ready.", file=sys.stderr, flush=True)
            time.sleep(5)
            run_script(steps, write, now, stop)
        else:
            print(f"logging '{a.input}' to {out}. Type markers (pause:N, break:N, talk) + Enter. Ctrl+C to stop.",
                  file=sys.stderr, flush=True)
            while not obs.closed.is_set():
                if a.duration and now() >= a.duration:
                    break
                time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        obs.close()
        f.close()
    print(f"saved {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
