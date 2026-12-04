#!/usr/bin/env python3
"""Replay logged runs through the director's silence rules for many threshold/timeout pairs.

Example:
  python scripts/silence_sweep.py runs/run1_quiet.csv runs/run2_noise.csv runs/run3_quiet.csv \
      --out runs/sweep.csv --plot runs/level.png

Scoring uses the markers from silence_log.py (scripted or typed):
  pause:*  a BRB entry inside a pause is a FALSE BRB
  break:*  a BRB entry inside a break is a DETECTION; the time from the break marker to that entry is the
           reaction time; a break with no BRB entry is a MISSED break
  talk     neutral; any other marker is ignored for scoring

BEST SETTING rule: among settings with no false BRBs, no other BRBs (outside pauses and breaks),
and no missed breaks, pick the one with the shortest mean reaction time.

The replay follows the same rules as director.decide() outside Slides mode:
  PiP -> BRB  when silent_for() >= timeout and the scene has lasted at least min_dwell
  BRB -> PiP  when silent_for() <  1.0 s   and the scene has lasted at least min_dwell
"""
from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from obsdirector.audio import SilenceTracker  # noqa: E402

FLOOR_DB = -120.0


@dataclass
class Run:
    name: str
    samples: list[tuple[float, float]] = field(default_factory=list)   # (t, dbfs)
    markers: list[tuple[float, str]] = field(default_factory=list)     # (t, marker type)


def load(path: Path) -> Run:
    run = Run(name=path.stem)
    with path.open() as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or "t" not in reader.fieldnames:
            raise ValueError(f"{path} is not a silence_log.py CSV (no 't' column)")
        for row in reader:
            t = float(row["t"])
            if row.get("dbfs"):
                run.samples.append((t, float(row["dbfs"])))
            elif row.get("marker"):
                kind = row["marker"].split(":")[0].strip().lower()
                run.markers.append((t, kind))
    run.samples.sort()
    run.markers.sort()
    return run


def event_for(db: float) -> dict:
    lin = 0.0 if db <= FLOOR_DB else 10 ** (db / 20.0)
    return {"eventData": {"inputs": [{"inputName": "Mic", "inputLevelsMul": [[lin, lin, lin]]}]}}


def simulate(run: Run, db: float, timeout: float, min_dwell: float) -> list[float]:
    """Return the times at which the director would switch to BRB."""
    now = [0.0]
    tracker = SilenceTracker("Mic", silence_db=db, clock=lambda: now[0])
    state, since, entries = "pip", 0.0, []
    for t, level in run.samples:
        now[0] = t
        tracker.on_meters(event_for(level))
        silent, dwell = tracker.silent_for(), t - since
        if state == "pip" and silent >= timeout and dwell >= min_dwell:
            state, since = "brb", t
            entries.append(t)
        elif state == "brb" and silent < 1.0 and dwell >= min_dwell:
            state, since = "pip", t
    return entries


def marker_at(run: Run, t: float) -> str:
    kind = "none"
    for mt, mk in run.markers:
        if mt <= t:
            kind = mk
        else:
            break
    return kind


def score(run: Run, entries: list[float]) -> dict:
    false_brb = sum(1 for e in entries if marker_at(run, e) == "pause")
    other = sum(1 for e in entries if marker_at(run, e) not in ("pause", "break"))
    breaks, detected, reactions = 0, 0, []
    for i, (st, kind) in enumerate(run.markers):
        if kind != "break":
            continue
        end = run.markers[i + 1][0] if i + 1 < len(run.markers) else float("inf")
        breaks += 1
        hit = next((e for e in entries if st <= e < end), None)
        if hit is not None:
            detected += 1
            reactions.append(hit - st)
    return {"false_brb": false_brb, "other_brb": other, "breaks": breaks, "detected": detected,
            "missed": breaks - detected,
            "mean_reaction_s": round(sum(reactions) / len(reactions), 2) if reactions else ""}


def sweep(runs: list[Run], dbs: list[float], timeouts: list[float], min_dwell: float) -> list[dict]:
    rows = []
    for db in dbs:
        for to in timeouts:
            total = {"false_brb": 0, "other_brb": 0, "breaks": 0, "detected": 0, "missed": 0}
            reactions = []
            for run in runs:
                s = score(run, simulate(run, db, to, min_dwell))
                for k in total:
                    total[k] += s[k]
                if s["mean_reaction_s"] != "":
                    reactions.append(s["mean_reaction_s"])
            rows.append({"silence_db": db, "silence_timeout": to, **total,
                         "mean_reaction_s": round(sum(reactions) / len(reactions), 2) if reactions else ""})
    return rows


def pick_best(rows: list[dict]) -> dict | None:
    ok = [r for r in rows if r["false_brb"] == 0 and r["other_brb"] == 0
          and r["missed"] == 0 and r["mean_reaction_s"] != ""]
    return min(ok, key=lambda r: r["mean_reaction_s"]) if ok else None


def print_table(rows: list[dict]) -> None:
    cols = ["silence_db", "silence_timeout", "false_brb", "other_brb", "breaks", "detected", "missed",
            "mean_reaction_s"]
    print("  ".join(f"{c:>16}" for c in cols))
    for r in rows:
        print("  ".join(f"{str(r[c]):>16}" for c in cols))


def plot(run: Run, dbs: list[float], db_sel: float, to_sel: float, min_dwell: float, out: Path,
         note: str = "") -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(12, 4.5))
    ts = [t for t, _ in run.samples]
    ys = [max(v, -90.0) for _, v in run.samples]
    ax.plot(ts, ys, lw=0.8, color="#333", label="mic dBFS")
    for db in dbs:
        ax.axhline(db, ls="--", lw=0.8, color="tab:blue", alpha=0.6)
        ax.text(ts[-1] if ts else 0, db, f" {db:g} dB", va="bottom", ha="right", fontsize=8, color="tab:blue")
    shade = {"pause": "#f5c542", "break": "#e8604c"}
    for i, (mt, kind) in enumerate(run.markers):
        end = run.markers[i + 1][0] if i + 1 < len(run.markers) else (ts[-1] if ts else mt)
        if kind in shade:
            ax.axvspan(mt, end, color=shade[kind], alpha=0.15)
        ax.axvline(mt, color="grey", lw=0.5)
        ax.text(mt, -5, kind, rotation=90, fontsize=7, va="top", color="grey")
    for e in simulate(run, db_sel, to_sel, min_dwell):
        ax.axvline(e, color="tab:red", lw=1.2)
    ax.set_xlabel("time (s)")
    ax.set_ylabel("dBFS")
    ax.set_ylim(-90, 0)
    title = (f"{run.name}: mic level, markers (yellow=pause, red=break), "
             f"BRB entries in red for {db_sel:g} dB / {to_sel:g} s")
    if note:
        title += f"\n{note}"
    ax.set_title(title, fontsize=10)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=150)
    print(f"plot saved to {out}", file=sys.stderr)


def level_stats(run: Run) -> list[dict]:
    """Median and highest dBFS for each segment (the marker type active at each sample)."""
    by_segment: dict[str, list[float]] = {}
    for t, level in run.samples:
        by_segment.setdefault(marker_at(run, t), []).append(level)
    rows = []
    for segment, levels in sorted(by_segment.items()):
        levels.sort()
        n = len(levels)
        median = levels[n // 2] if n % 2 else (levels[n // 2 - 1] + levels[n // 2]) / 2
        rows.append({"file": run.name, "segment": segment, "samples": n,
                     "median_db": round(median, 1), "max_db": round(levels[-1], 1)})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="CSV files from silence_log.py")
    ap.add_argument("--dbs", default="-35,-40,-45,-50,-55", help="comma-separated silence_db values")
    ap.add_argument("--timeouts", default="5,8,10,12", help="comma-separated silence_timeout values (s)")
    ap.add_argument("--min-dwell", type=float, default=3.0, help="director min_dwell (s)")
    ap.add_argument("--out", help="write the summary table as CSV")
    ap.add_argument("--plot", help="write a PNG of the level over time for the first file")
    ap.add_argument("--plot-db", type=float, help="silence_db for the plot's BRB lines (default: best setting)")
    ap.add_argument("--stats", action="store_true", help="print median and max level per segment")
    ap.add_argument("--plot-timeout", type=float,
                    help="silence_timeout for the plot's BRB lines (default: best setting)")
    a = ap.parse_args()

    dbs = [float(x) for x in a.dbs.split(",")]
    timeouts = [float(x) for x in a.timeouts.split(",")]
    runs = []
    for p in a.files:
        try:
            runs.append(load(Path(p)))
        except ValueError as e:
            print(f"skipping: {e}", file=sys.stderr)
    if not runs:
        print("no logger CSVs to analyse", file=sys.stderr)
        return 1
    for r in runs:
        print(f"{r.name}: {len(r.samples)} samples, markers: {[m for _, m in r.markers]}")
    if a.stats:
        print(f"\n{'file':<20}{'segment':<10}{'samples':>9}{'median_db':>12}{'max_db':>10}")
        for r in runs:
            for row in level_stats(r):
                print(f"{row['file']:<20}{row['segment']:<10}{row['samples']:>9}"
                      f"{row['median_db']:>12}{row['max_db']:>10}")
        print()
    rows = sweep(runs, dbs, timeouts, a.min_dwell)
    print()
    print_table(rows)

    best = pick_best(rows)
    if best:
        print(f"\nBEST by rule (no false BRB, no other BRB, no missed break, shortest reaction): "
              f"silence_db={best['silence_db']:g}, silence_timeout={best['silence_timeout']:g}, "
              f"mean reaction={best['mean_reaction_s']} s")
    else:
        print("\nNo setting met the rule (no false BRB, no other BRB, no missed break).")

    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"\nsummary saved to {a.out}", file=sys.stderr)

    if a.plot:
        if a.plot_db is not None:
            db_sel = a.plot_db
        else:
            db_sel = best["silence_db"] if best else dbs[0]
        if a.plot_timeout is not None:
            to_sel = a.plot_timeout
        else:
            to_sel = best["silence_timeout"] if best else timeouts[0]
        if best:
            note = (f"BEST by rule: silence_db={best['silence_db']:g}, silence_timeout={best['silence_timeout']:g}, "
                    f"mean reaction {best['mean_reaction_s']} s")
        else:
            note = "No setting met the rule (no false BRB, no other BRB, no missed break)"
        plot(runs[0], dbs, db_sel, to_sel, a.min_dwell, Path(a.plot), note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())