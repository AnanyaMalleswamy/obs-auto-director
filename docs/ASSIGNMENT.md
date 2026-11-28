# Mini Project 10 — An Automatic Lecture Director with OBS Studio Rust

**Topics:** live production, scene composition, remote-control protocols
(WebSocket/JSON-RPC style), perceptual hashing, audio levels (dBFS), recording
and chapter metadata in containers. **Language:** Python (Rust stretch).
**Duration:** 1–2 weeks, teams of 2–3.

## Problem statement

[OBS Studio Rust](https://obs-rust.com) is a Rust rewrite of OBS Studio that keeps
the obs-websocket v5 API. Build `obs-director`, a command-line program that
connects to it and **directs a lecture recording automatically**: full-screen
slides when the slide changes, picture-in-picture while the lecturer talks, a
"be right back" card during long silences, and a chaptered recording at the end.
A reference implementation and a mock OBS are provided; your implementation must
meet [INTERFACE.md](INTERFACE.md).

## Milestones

| # | Deliverable | Evidence |
|---|-------------|----------|
| M1 | Read the v5 protocol doc; capture a session with the mock (`-v`) and annotate Hello/Identify/Request/Response/Event messages | annotated log |
| M2 | `setup` creates the 4 scenes in real OBS Studio Rust on your laptop | screenshot |
| M3 | Slide-change detection + switching on a real slide deck (≥ 20 slides) | session folder |
| M4 | Silence → BRB and back; keyboard overrides | events.jsonl |
| M5 | Chaptered recording plays in VLC (Playback → Chapter); YouTube chapter text | file + screenshot |
| M6 | Experiments + report | report |

## Experiments

1. **Detection accuracy.** Record yourself presenting 20 slides, including two with
   animations and one embedded video. Hand-label true slide-change times. Report
   precision/recall of detected changes for `slide_threshold` 4, 8, 12, 16, 24.
   Plot detection latency (detected − true) as a histogram for `poll_interval` 0.5, 1, 2 s.
2. **Hash comparison.** Replace dHash with (a) mean-squared pixel error and (b) SSIM
   (`scikit-image`). Which is most robust to the embedded video and to a moving cursor?
3. **Silence threshold.** Measure your room noise floor in dBFS with OBS's mixer.
   Choose `silence_db` and `silence_timeout` so that a normal pause to think does not
   trigger BRB but a 15-second break does. Justify with a level-over-time plot
   (log the meter events).
4. **Load on OBS.** Measure OBS CPU use (`top`) with screenshots at 320, 640, 1280 px
   and 0.5/1/4 Hz. Where is the cost: rendering, PNG encoding or WebSocket?

## Questions

1. Walk through the authentication math. Why does OBS send both a salt and a challenge?
2. Why do chapter times come from `GetRecordStatus.outputDuration` and not from the
   Python clock? What error would you otherwise see after one hour?
3. What is FFMETADATA, and why can we add chapters with `-c copy` (no re-encode)?
   Which containers support chapters (MP4, MKV, TS)?
4. Why does the detector require two consecutive confirmations? What does it cost?
5. Compare polling screenshots with writing a native OBS filter plugin. (Hint: OBS
   Studio Rust keeps the libobs C ABI.)

## Stretch goals (pick one)

- **Rust:** re-implement the client and director with the [`obws`](https://github.com/dnaka91/obws) crate.
- **OCR chapter titles:** Tesseract on the slide thumbnail's top band.
- **Speaker tracking:** face detection on camera screenshots; switch to Camera when
  the lecturer walks to the board.
- **Live:** stream to YouTube/Twitch with `StartStream` and post chapters at the end.
- **Plugin:** a minimal libobs video filter (C or Rust) that computes the hash per frame
  and emits a vendor event.

## Grading

| Criterion | Weight |
|-----------|--------|
| Works end-to-end on real OBS Studio Rust + `make selftest` passes | 40% |
| Experiments and answers with evidence | 30% |
| Design/interface docs, reproducibility | 20% |
| Stretch goal | 10% |
