# obs-director — Design

## 1. Problem

Recording a lecture well needs an operator: show the slide when it changes, show
the lecturer while they explain, hide dead air. Colleges rarely have one. OBS
(and its Rust port) can be fully remote-controlled over obs-websocket v5, so a
small program can make those decisions from signals OBS already has: what the
slide source looks like and how loud the microphone is.

## 2. Architecture

```mermaid
flowchart LR
  subgraph OBS[OBS Studio Rust / OBS / mock]
    S[Director Slides<br/>screen capture] --> SS[GetSourceScreenshot]
    M[Director Mic] --> VM[InputVolumeMeters events 20 Hz]
    PS[Program scene] --> REC[Recording output]
  end
  SS -- PNG 320px, 1 Hz --> V[vision.py<br/>dHash + confirm]
  VM --> A[audio.py<br/>peak dBFS + timeout]
  K[stdin commands] --> D
  V -- slide change --> D[director.py<br/>state machine]
  A -- silent_for() --> D
  D -- SetCurrentProgramScene --> PS
  D -- Start/StopRecord, CreateRecordChapter --> REC
  D --> L[(sessions/<time>/<br/>events.jsonl, chapters,<br/>thumbs, remuxed MKV)]
```

The client (`client.py`) runs one reader thread: responses are matched to
waiting callers by `requestId`; events are dispatched to callbacks. The director
loop runs at 10 Hz on the main thread and polls the screenshot at `poll_interval`.

## 3. State machine

```mermaid
stateDiagram-v2
  [*] --> PIP
  PIP --> SLIDES: slide change
  CAMERA --> SLIDES: slide change
  SLIDES --> SLIDES: another slide change (hold timer restarts)
  SLIDES --> PIP: hold over, voice present
  SLIDES --> BRB: hold over, silent ≥ timeout
  PIP --> BRB: silent ≥ timeout (after min_dwell)
  BRB --> PIP: voice again
  BRB --> SLIDES: slide change
  CAMERA --> PIP: manual lock expired
  note right of PIP: any manual command (s/c/p/b) forces a scene and\nfreezes automatic decisions for manual_lock seconds
```

Chapters are written at: session start (t = 0, "Start"), every confirmed slide
change ("Slide N"), entering BRB ("Break"), leaving BRB ("Resumed"), and manual `m`.
Chapter times come from OBS's own `GetRecordStatus.outputDuration`, so they match
the recording timeline even if the director started late.

## 4. Algorithms

**Slide change (vision.py).** Difference hash: grey-scale, resize to 9×8,
compare horizontal neighbours → 64-bit signature. Two frames are the same slide
when the Hamming distance < `slide_threshold` (default 10/64). A change must be
seen in `confirm = 2` consecutive polls, so slide transitions/animations do not
produce multiple chapters. Cost: < 1 ms per frame; the screenshot request (OBS
renders + PNG-encodes the source) dominates — keep it small (320 px).

Detection latency = up to one `poll_interval` + one more poll for confirmation

+ request time ≈ 1–2.5 s at the defaults. Students measure this (ASSIGNMENT).

***Silence (audio.py) :***

For each meter event take the maximum channel *peak*(linear 0..1), convert to dBFS (`20·log10`).

Remember the last time the level exceeded `silence_db`. `silent_for()` is the time since then

- the hang-over is the `silence_timeout` itself or to be precise: "*the timeout is the only wait*".

Before the first meter arrives, nothing is "silent", so a mis-named mic never forces BRB.

## 5. Key decisions

| Decision                                           | Alternatives                                  | Reason                                                                                                 |
| -------------------------------------------------- | --------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Own 120-line client instead of `obsws-python`    | obsws-python, `obws` (Rust)                 | Students see the whole protocol (Hello/Identify/auth/requestId). obws is the Rust stretch.             |
| Polling screenshots                                | OBS filter plugin (C/Rust) that hashes frames | Works with any OBS without plugins; plugin is a stretch with lower latency.                            |
| dHash                                              | MSE, SSIM, OCR                                | Robust to cursor/compression noise, trivial to implement, explainable.                                 |
| Scenes created by the tool, matched by name        | Ask user to build scenes                      | Reproducible setup; `setup` is idempotent so re-running is safe.                                     |
| OBS bounds (`OBS_BOUNDS_SCALE_INNER`) for layout | Compute scale from source size                | Works before the camera is configured (source size 0).                                                 |
| Chapters in 3 forms + remux                        | Only native OBS chapters                      | `CreateRecordChapter` exists only with Hybrid MP4 in OBS ≥ 30.2; the remux works for any container. |
| Mock server in the package                         | Require OBS for tests                         | CI and AI agents can run end-to-end; students can unit-test policy changes.                            |

## 6. Failure handling

| Failure                            | Behaviour                                                                           |
| ---------------------------------- | ----------------------------------------------------------------------------------- |
| OBS not reachable / wrong password | `doctor`/`run` exit 1 with a hint (close code 4009 = auth failed)               |
| Slides source missing              | Screenshot request fails → no slide detection, rest keeps working                  |
| Mic missing / misnamed             | No meter data → never BRB                                                          |
| Connection drops mid-session       | Loop ends, `finish()` writes chapters/logs; recording keeps running in OBS        |
| Recording on another machine       | Chapters written; remux skipped with a warning; use `obs-director chapters` there |
| Request unsupported by the server  | `try_request` returns None (e.g. `CreateRecordChapter` on old OBS)              |

## 7. Performance budget

| Item                            | Cost                                                |
| ------------------------------- | --------------------------------------------------- |
| Screenshot 320×180 PNG at 1 Hz | ~2–10 ms OBS render/encode + ~30 kB over localhost |
| Volume meter events             | 20/s × ~300 B = 6 kB/s                             |
| Director CPU                    | < 1 % of a core                                     |

## 8. Extension points

OCR of slide titles for chapter names (Tesseract), speaker tracking with a face
detector on the camera screenshot, a Rust version with `obws`, a native OBS
filter plugin written in Rust (libobs C ABI) for frame-accurate change detection,
streaming to YouTube Live with automatic chapters in the description.
