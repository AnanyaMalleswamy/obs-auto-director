# Instructions for AI coding agents

Goal: install `obs-director` and prove it works using the bundled **mock OBS**.
A real OBS is not required (and usually not available) in agent sandboxes.

## Install and verify (copy exactly)

```bash
cd mini_projects/10-obs-auto-director
python3 --version              # need >= 3.11
ffmpeg -version | head -1      # needed for recordings/chapters
make install                   # .venv + pip install -e ".[test]"
make test                      # expect: 7 passed (takes ~15 s)
make selftest                  # expect last lines: PASS: N slides, M switches, K chapters ...
```

## Rules

- `obs-director mock` and `obs-director run` block. Run the mock in the background
  (`... &`) and always give `run` a `--duration N` and `--no-stdin`.
- `run` prints **one JSON object on stdout** at the end (session_dir, slides,
  switches, chapters, recording, recording_with_chapters). Logs go to stderr.
- Use a free port if 4455 is taken: `obs-director mock --port 14455` and
  `--url ws://127.0.0.1:14455` on every other command.
- The mock implements only the requests listed in docs/INTERFACE.md §3. If you
  add a feature that needs another request, implement it in
  `obsdirector/mock_server.py` (method `r_<RequestType>`) and add a test.
- Keep docs/INTERFACE.md in sync with CLI/config changes.

## Where to change things

| Task | File |
|------|------|
| switching rules | `obsdirector/director.py` → `decide()`, `check_slides()` |
| slide detection algorithm | `obsdirector/vision.py` |
| scene layout | `obsdirector/scenes.py` |
| new config keys | `obsdirector/config.py` (`DEFAULTS`, `EXAMPLE_TOML`) |
