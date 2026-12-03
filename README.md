# 10 · obs-director — An Automatic Lecture Director for OBS Studio Rust

[OBS Studio Rust](https://obs-rust.com) is a Rust port of OBS Studio that keeps
the **obs-websocket v5** remote-control protocol. `obs-director` uses that protocol
to turn OBS into a robot camera operator for lecture capture:

- builds the scenes for you: **Slides**, **Camera**, **Picture-in-Picture**, **BRB**;
- watches the slide source and cuts to full-screen slides **when the slide changes**
  (perceptual hash of screenshots), then goes back to picture-in-picture;
- listens to the microphone level and switches to **BRB** when the lecturer is silent;
- records the session and writes **chapters** (one per slide) as YouTube text,
  FFMETADATA and embedded into the recording with FFmpeg;
- accepts keyboard overrides (`s` `c` `p` `b` `m` `q`).

It also ships a **mock OBS server**, so you can develop and test with no OBS,
no screen and no microphone. Works the same with upstream OBS Studio ≥ 28.

```
          obs-websocket v5 (JSON over WebSocket, port 4455)
 ┌────────────────┐  requests: screenshot, switch scene,  ┌──────────────────────┐
 │  obs-director  │ ──────────── record, chapters ──────► │ OBS Studio Rust      │
 │ state machine  │ ◄──────────── events: volume meters ── │ (or `obs-director    │
 └───────┬────────┘                                        │  mock`)              │
         ▼                                                 └──────────────────────┘
 sessions/<time>/ events.jsonl  chapters.txt  thumbs/  recording-chapters.mkv
```

| Doc                                     | Content                                                            |
| --------------------------------------- | ------------------------------------------------------------------ |
| [docs/ASSIGNMENT.md](docs/ASSIGNMENT.md) | Student brief, milestones, experiments, grading                    |
| [docs/DESIGN.md](docs/DESIGN.md)         | Architecture, state machine, algorithms, decisions                 |
| [docs/INTERFACE.md](docs/INTERFACE.md)   | CLI, config file, obs-websocket requests/events used, output files |
| [AGENTS.md](AGENTS.md)                   | Exact steps for AI coding agents                                   |

## Requirements

- Python ≥ 3.11, FFmpeg/ffprobe on `PATH`
- For real use: OBS Studio Rust ≥ 1.0 (or OBS Studio ≥ 28) with
  *Tools → WebSocket Server Settings → Enable WebSocket server* checked
  (note the port and password from *Show Connect Info*).

## Install

```bash
cd mini_projects/10-obs-auto-director
make install                 # creates .venv and installs obs-director
source .venv/bin/activate
make test                    # unit + integration tests against the mock OBS
make selftest                # full CLI run against the mock → prints PASS
```

Without make: `python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[test]"`.

## Try it without OBS

```bash
obs-director mock --password mock &                  # fake OBS on ws://127.0.0.1:4455
obs-director doctor --password mock
obs-director run --password mock --duration 60       # watch the log; or omit --duration and press q
ls sessions/*/                                        # chapters.txt, events.jsonl, thumbs/, *-chapters.mkv
```

## Use with OBS Studio Rust

```bash
obs-director init-config director.toml       # edit password and, if needed, input kinds
obs-director --verbose doctor -c director.toml
obs-director kinds -c director.toml          # input kinds your OBS offers (screen/camera/mic)
obs-director setup -c director.toml          # creates the 4 scenes; then pick the display/camera in OBS
obs-director run   -c director.toml          # lecture! type s/c/p/b/m/q + Enter to override
```

After `setup`, open OBS once to point *Director Slides* at the right monitor or
window, *Director Camera* at your webcam and *Director Mic* at your microphone
(their property dialogs). The director only uses names, so you may also rename the
sources in the config to use inputs you already have.

## Layout

```
obsdirector/protocol.py    v5 opcodes, subscriptions, auth hash

obsdirector/client.py      minimal synchronous obs-websocket client

obsdirector/scenes.py      idempotent scene/input/transform setup

obsdirector/vision.py      dHash slide-change detector

obsdirector/audio.py       silence tracker from InputVolumeMeters, with optional sample hook

obsdirector/director.py    state machine, recording, chapters, session log

obsdirector/chapters.py    FFMETADATA / YouTube text / ffmpeg remux

obsdirector/mock_server.py mock OBS (subset of v5) with synthetic slides + mic

obsdirector/cli.py         command line

scripts/silence_log.py     log mic dBFS to CSV, optional scripted timeline (silence experiment)

scripts/silence_sweep.py   replay CSVs over threshold/timeout pairs, pick the best (silence experiment)

scripts/run_check.sh       one-command live silence check (silence experiment)

examples/example_script.txt timeline for the silence test (silence experiment)

tests/                     pytest suite (runs the mock in-process)
```
