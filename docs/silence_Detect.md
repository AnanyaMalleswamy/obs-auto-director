# Silence Detection Experiment

Milestone - 4

**Code:**

* `obsdirector/audio.py`
* `scripts/silence_log.py`
* `scripts/silence_sweep.py`
* `scripts/run_check.sh`
* `examples/example_script.txt`

## 1. Goal

Choose `silence_db` (the loudness below which the mic counts as silent) and `silence_timeout` (how long silence lasts before BRB appears), so that:

- a normal thinking pause (3 to 5 s) does not switch to BRB, and
- a real break (15 s) does switch to BRB.

## 2. Method

**Recording the level.** `scripts/silence_log.py` reads the microphone level from OBS (InputVolumeMeters) and writes one dBFS value per meter event to a CSV. With `--script`, it shows prompts on screen (TALK, PAUSE, BREAK) and writes a marker row at the start of each step, so the labels match what the speaker actually did.

**Test conditions.** Three runs with the same script:

| Run            | Condition              |
| -------------- | ---------------------- |
| `run1_quiet` | Quiet room             |
| `run2_noise` | Fan and keyboard noise |
| `run3_quiet` | Quiet room, repeated   |

Each run has 6 breaks and 9 pauses (3 per run).

**Replay and scoring.** `scripts/silence_sweep.py` replays each CSV through the same rules as `director.decide()` (outside Slides mode), for every combination of `silence_db` from −35 to −55 dB and `silence_timeout` from 5 to 12 s. It counts:

- **False BRB:** BRB during a pause.
- **Other BRB:** BRB outside pauses and breaks.
- **Missed break:** a break with no BRB.
- **Reaction time:** from the start of a break to the BRB switch.

**Best-setting rule.** No false BRBs, no other BRBs, no missed breaks, then the shortest mean reaction time.

## 3. Results

3.1 Sweep table (terminal output and also in runs/sweep.csv)

![1796256611785](image/silence_Detect/1796256611785.png)

**Observations**

- A 5-second timeout is too short: it causes false BRBs during speech.
- At −55 dB, the room noise is louder than the threshold, so most breaks are missed.
- At −35 and −40 dB with an 8-second timeout, the results are the same. The rule picks −35 dB by about 0.1 s of reaction time.

3.2 Audio levels

![1796256484486](image/silence_Detect/1796256484486.png)

| Segment              | Quiet room, run 1 | Noise, run 2 | Quiet room, run 3 |
| -------------------- | ----------------- | ------------ | ----------------- |
| Break, median (dBFS) | −63.6            | −52.1       | −61.9            |
| Pause, median (dBFS) | −64.4            | −51.6       | −60.1            |
| Talk, median (dBFS)  | −41.9            | −41.0       | −44.2            |
| Talk, highest (dBFS) | −21.0            | −21.3       | −22.2            |

- The quiet-room noise floor is about −62 to −64 dBFS.
- Background noise raises the floor to about −52 dBFS.
- Speech has a median of about −41 to −44 dBFS and peaks near −21 dBFS.
- Highest values in pause and break rows come from speech still playing just after a marker. The medians are the reliable noise-floor figures.

3.3 Level over time

* **Quiet room (run 1) - inside runs folder**

![1796256580247](image/silence_Detect/1796256580247.png)

* **Noise (run 2) - inside runs folder**

![1796256532393](image/silence_Detect/1796256532393.png)

## 4. Decision

- `silence_db = -40`
- `silence_timeout = 8`

**Why:**

- At −40 dB, the threshold is about 12 dB above the noise median in the noise run, so background noise doesn't count as speech.
- It sits at the bottom of normal speech. Brief dips between words don't trigger BRB, because the timeout needs 8 seconds with no sample above −40 dB.
- The noise run leaves only about 4 to 5 dB of margin at the highest noise peaks. A quieter room would give more room.

## 5. Live verification

Run with `scripts/run_check.sh`, with the director and the logger running together.

BRB in OBS-studio

![1796258564341](image/silence_Detect/1796258564341.png)

![1796258586849](image/silence_Detect/1796258586849.png)

PIP while talking / taking pause < silence_timeout (set in director.toml)

![1796258773804](image/silence_Detect/1796258773804.png)

![1796258798664](image/silence_Detect/1796258798664.png)

**Events from `events.jsonl`**

![1796258528819](image/silence_Detect/1796258528819.png)

Summary of the live run:

- Pauses of 3 to 5 seconds did not trigger BRB.
- Break 1: BRB at 49.3 s (8 s of silence), back to PiP at 56.7 s on voice.
- Break 2: BRB at 83.0 s (8 s of silence), back to PiP at 96.8 s on voice.

**Keyboard overrides** (typed in the director's terminal)

- `c`, `b`, `s`, `m <title>`, `a`, and `q` behaved as expected.
- The Camera lock held for 15 s, then returned to PiP with reason `manual-lock-over`.
- `p` was confirmed from BRB to PiP with reason `manual`.

In this after BRB instead of keyboard interrupt(i,e manual) it picked the slide-hold-over and changed to Pip as its the default setting..

* [ ] ![1796259151403](image/silence_Detect/1796259151403.png)

Here is the keyboard interrupt doing the same .. switching from (BRB -> Pip)

it is manual here!

![1796259424780](image/silence_Detect/1796259424780.png)

## 6. Limitations

- A slide shown during a quiet stretch goes straight from Slides to BRB. The silence check only runs after the 6-second slide hold, so the silence has already reached the timeout by then.
- Marker timing is accurate to about one second, so the first second after a marker can still contain speech from the previous step.
- One microphone and one speaker. The system can't tell speakers apart.
- Only one noise condition was tested. A different room or a louder fan could change the margin.
