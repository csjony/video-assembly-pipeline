"""Measures a rendered video's loudness with FFmpeg's EBU R128 meter (the ebur128 filter)."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

FRAME = re.compile(r"t:\s*([\d.]+)\s+TARGET:.*?M:\s*(-?[\d.]+|-inf)\s+S:\s*(-?[\d.]+|-inf)")
SUMMARY = {
    "integrated": re.compile(r"Integrated loudness:\s+I:\s+(-?[\d.]+) LUFS"),
    "range": re.compile(r"Loudness range:\s+LRA:\s+(-?[\d.]+) LU"),
    "true_peak": re.compile(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS"),
}


@dataclass
class Loudness:
    integrated: float  # LUFS, over the whole video
    range: float  # LU
    true_peak: float  # dBFS
    # (seconds, momentary loudness in LUFS) every 0.1 s; -120 stands for silence.
    momentary: list[tuple[float, float]] = field(default_factory=list)


def _num(value: str) -> float:
    return -120.0 if value == "-inf" else max(-120.0, float(value))


def parse(log: str) -> Loudness:
    momentary = [(round(float(t), 2), _num(m)) for t, m, _ in FRAME.findall(log)]
    found = {}
    for key, pattern in SUMMARY.items():
        matches = pattern.findall(log)
        if not matches:
            raise ValueError(f"no {key} in the ebur128 output")
        found[key] = _num(matches[-1])
    return Loudness(momentary=momentary, **found)


def loudness(path: Path, ffmpeg: str = "ffmpeg") -> Loudness:
    out = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0",
         "-af", "ebur128=peak=true:framelog=info", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if out.returncode != 0:
        raise RuntimeError(f"ffmpeg couldn't measure {path}: {out.stderr[-500:]}")
    return parse(out.stderr)
