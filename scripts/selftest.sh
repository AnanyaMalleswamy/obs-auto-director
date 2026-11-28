#!/usr/bin/env bash
# End-to-end self test without OBS: mock server -> setup -> 36 s director run.
# Usage: scripts/selftest.sh   (run from the project folder, package installed)
set -euo pipefail
PORT=${PORT:-14455}
TMP=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
cd "$TMP"
obs-director mock --port "$PORT" --password selftest --slide-period 4 --talk 12 --silence 16 >mock.log 2>&1 &
sleep 1.5
obs-director doctor --url ws://127.0.0.1:$PORT --password selftest
obs-director run --url ws://127.0.0.1:$PORT --password selftest --duration 36 --no-stdin \
  2>run.log >result.json
cat result.json
python3 - "$TMP/result.json" <<'PY'
import json, subprocess, sys
r = json.load(open(sys.argv[1]))
assert r["slides"] >= 3, f"expected >= 3 slide changes, got {r['slides']}"
ev = [json.loads(l) for l in open(r["session_dir"] + "/events.jsonl")]
scenes = {e["scene"] for e in ev if e["event"] == "switch"}
assert {"Director: Slides", "Director: BRB"} <= scenes, f"scenes used: {scenes}"
out = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", r["recording_with_chapters"]],
                     capture_output=True, text=True, check=True).stdout
n = len(json.loads(out)["chapters"])
assert n >= 4, f"only {n} chapters in output file"
print(f"PASS: {r['slides']} slides, {r['switches']} switches, {n} chapters embedded in {r['recording_with_chapters']}")
PY
echo "session files in $TMP"
