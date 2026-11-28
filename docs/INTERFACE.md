# obs-director — Interface Specification

## 1. Command line

```
obs-director [-v] <command> [options]
```

| Command | Purpose | Key options |
|---------|---------|-------------|
| `doctor` | Connect, print versions, scenes, supported requests | `-c FILE --url URL --password PW` |
| `kinds` | List input kinds of the connected OBS | same |
| `init-config [PATH]` | Write example TOML (default `director.toml`) | `--force` |
| `setup` | Create/repair the 4 director scenes (idempotent); prints JSON | same as doctor |
| `run` | Run the director | `--duration S --no-record --no-stdin --skip-setup --out-dir DIR` |
| `chapters` | Embed a session's chapters into a recording | `--session DIR --recording FILE [--out FILE] [--title T]` |
| `mock` | Run the mock OBS server | `--host --port --password --slide-period --talk --silence --record-dir` |

Common: `--url` default `ws://127.0.0.1:4455`; `--password` overrides the config.
Exit codes: 0 ok · 1 error · 2 usage · 130 Ctrl+C.
Logs on stderr; `setup`, `run`, `chapters` print one JSON object on stdout.

### Keyboard commands during `run` (type letter + Enter)

| Key | Action |
|-----|--------|
| `s` / `c` / `p` / `b` | Force Slides / Camera / PiP / BRB, pause automation for `manual_lock` s |
| `a` | Resume automatic switching now |
| `m` | Add a chapter mark |
| `q` | Stop recording, write outputs, exit |

### `run` result (stdout)

```json
{"session_dir": "sessions/20261120-091956", "chapters": 7, "slides": 4, "switches": 7,
 "recording": "/home/u/Videos/2026-11-20 09-20-32.mkv", "duration": 36.2,
 "recording_with_chapters": "sessions/20261120-091956/2026-11-20 09-20-32-chapters.mkv"}
```

## 2. Configuration file (TOML)

All keys optional. Defaults:

| Section.key | Default | Meaning |
|-------------|---------|---------|
| `obs.url` | `ws://127.0.0.1:4455` | WebSocket URL |
| `obs.password` | `""` | Server password |
| `sources.slides` / `camera` / `mic` / `brb_text` | `Director Slides` / `Director Camera` / `Director Mic` / `Director BRB Text` | Input names |
| `sources.*_kind` | `auto` | Input kind; auto = per-OS table below |
| `sources.*_settings` | `{}` | Passed to `CreateInput.inputSettings` |
| `scenes.slides` / `camera` / `pip` / `brb` | `Director: Slides` … | Scene names |
| `scenes.pip_corner` | `bottom-right` | `top-left`, `top-right`, `bottom-left`, `bottom-right` |
| `scenes.pip_scale` | `0.25` | Camera box width ÷ canvas width (16:9 box) |
| `scenes.brb_message` | `We'll be right back` | BRB text |
| `director.poll_interval` | `1.0` | s between screenshots |
| `director.screenshot_width` | `320` | px |
| `director.slide_threshold` | `10` | dHash distance 0–64 |
| `director.slide_hold` | `6.0` | s full-screen slides after a change |
| `director.silence_db` | `-45.0` | dBFS threshold |
| `director.silence_timeout` | `8.0` | s silence before BRB |
| `director.min_dwell` | `3.0` | s between automatic switches |
| `director.manual_lock` | `15.0` | s automation pause after manual command |
| `director.record` | `true` | Start/stop OBS recording |
| `director.embed_chapters` | `true` | Remux recording with chapters at the end |
| `director.out_dir` | `sessions` | Output root |

Auto input kinds:

| OS | screen | camera | mic | text |
|----|--------|--------|-----|------|
| Linux | `xshm_input_v2` | `v4l2_input` | `pulse_input_capture` | `text_ft2_source_v2` |
| macOS | `screen_capture` | `av_capture_input_v2` | `coreaudio_input_capture` | `text_ft2_source_v2` |
| Windows | `monitor_capture` | `dshow_input` | `wasapi_input_capture` | `text_gdiplus_v3` |

On Wayland use `pipewire-screen-capture-source` for `slides_kind`.

## 3. obs-websocket v5 usage

Transport: WebSocket text frames, JSON `{"op": N, "d": {...}}`.
Handshake: server `Hello(0)` → client `Identify(1)` with
`authentication = b64(sha256(b64(sha256(password+salt)) + challenge))` and
`eventSubscriptions = All(0x7FF) | InputVolumeMeters(1<<16)` (run) → server `Identified(2)`.

### Requests sent

| Request | requestData | Used by |
|---------|-------------|---------|
| `GetVersion` | – | doctor |
| `GetSceneList`, `GetInputList`, `GetInputKindList` | – | setup, doctor, kinds |
| `GetVideoSettings` | – | setup (canvas size) |
| `CreateScene` | `sceneName` | setup (601 = exists is OK) |
| `CreateInput` | `sceneName, inputName, inputKind, inputSettings, sceneItemEnabled` | setup |
| `CreateSceneItem` | `sceneName, sourceName` | setup |
| `GetSceneItemId` | `sceneName, sourceName` | setup |
| `SetSceneItemTransform` | `sceneName, sceneItemId, sceneItemTransform{positionX, positionY, alignment, boundsType, boundsAlignment, boundsWidth, boundsHeight}` | setup |
| `SetCurrentProgramScene` | `sceneName` | setup, run |
| `GetSourceScreenshot` | `sourceName, imageFormat="png", imageWidth` | run (1 Hz) |
| `GetRecordStatus` | – | run (chapter timestamps) |
| `StartRecord` / `StopRecord` | – | run (`StopRecord.outputPath`) |
| `CreateRecordChapter` | `chapterName` | run (optional, OBS ≥ 30.2 Hybrid MP4) |

### Events consumed

| Event | Fields used |
|-------|-------------|
| `InputVolumeMeters` | `inputs[].inputName`, `inputs[].inputLevelsMul[ch] = [magnitude, peak, inputPeak]` |

The mock server implements exactly these requests (plus `GetCurrentProgramScene`,
`GetSceneItemList`) and emits `InputVolumeMeters`, `CurrentProgramSceneChanged`,
`RecordStateChanged`, `SceneCreated`. Unknown requests → status 204.

## 4. Output files (`sessions/<YYYYmmdd-HHMMSS>/`)

| File | Format |
|------|--------|
| `events.jsonl` | One JSON object per line: `{"wall": ISO8601, "t": seconds_on_recording, "event": "start"\|"switch"\|"slide"\|"chapter"\|"auto"\|"stop", ...}`; `switch` has `scene, reason, previous`; `slide` has `n, distance` |
| `chapters.json` | `[{"t": 0.0, "title": "Start"}, ...]` sorted by `t` |
| `chapters.txt` | YouTube description format `MM:SS Title` |
| `ffmetadata.txt` | FFmpeg FFMETADATA1 with `[CHAPTER]` blocks, TIMEBASE 1/1000 |
| `thumbs/slide_NNN.png` | Screenshot at each detected slide change |
| `<recording>-chapters.mkv` | Recording remuxed (`-c copy`) with chapters |
| `summary.json` | Same object as the `run` stdout |
