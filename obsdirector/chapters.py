"""Chapter export: FFMETADATA, YouTube description text, and embedding with FFmpeg."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def fmt_ts(sec: float) -> str:
    sec = max(0, int(sec))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _esc(s: str) -> str:
    # FFMETADATA escaping: '=', ';', '#', '\' and newline must be backslash-escaped
    for ch in "\\=;#\n":
        s = s.replace(ch, "\\" + ch)
    return s


def to_ffmetadata(chapters: list[dict], total: float, title: str = "") -> str:
    """chapters: [{"t": seconds, "title": str}, ...] sorted by t."""
    out = [";FFMETADATA1"]
    if title:
        out.append(f"title={_esc(title)}")
    for i, c in enumerate(chapters):
        start = int(c["t"] * 1000)
        end = int((chapters[i + 1]["t"] if i + 1 < len(chapters) else total) * 1000)
        if end <= start:
            continue
        out += ["", "[CHAPTER]", "TIMEBASE=1/1000", f"START={start}", f"END={end}", f"title={_esc(c['title'])}"]
    return "\n".join(out) + "\n"

#replaced the previous to_youtube function with a version that merges chapters that are too close together
def to_youtube(chapters: list[dict], min_gap: float = 10.0) -> str:
    """YouTube needs the first chapter at 00:00, >= 3 chapters, each >= 10 s.

    Chapters closer than `min_gap` seconds to the previous kept one are skipped
    (they stay in chapters.json / the video file; only the YouTube text is thinned).
    """
    kept: list[dict] = []
    for c in sorted(chapters, key=lambda c: c["t"]):
        if kept and c["t"] - kept[-1]["t"] < min_gap:
            continue
        kept.append(c)
    return "\n".join(f"{fmt_ts(c['t'])} {c['title']}" for c in kept) + "\n"


def probe_duration(path: str | Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return float(json.loads(r.stdout)["format"]["duration"])


def embed(recording: str | Path, chapters: list[dict], out: str | Path, title: str = "") -> Path:
    """Remux `recording` with chapters (no re-encode). Returns output path."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found on PATH")
    recording, out = Path(recording), Path(out)
    meta = out.with_suffix(".ffmeta.txt")
    meta.write_text(to_ffmetadata(chapters, probe_duration(recording), title))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(recording), "-f", "ffmetadata", "-i", str(meta),
                    "-map", "0", "-map_metadata", "1", "-map_chapters", "1", "-c", "copy", str(out)], check=True)
    return out


def read_chapters(path: str | Path) -> list[dict]:
    """Return chapters embedded in a media file (for verification)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return [{"t": float(c["start_time"]), "title": c.get("tags", {}).get("title", "")}
            for c in json.loads(r.stdout).get("chapters", [])]
