"""Media durations with ffprobe."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


class ProbeError(RuntimeError):
    pass


def duration(path: Path, ffprobe: str = "ffprobe") -> float:
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        raise ProbeError(f"ffprobe couldn't read {path}: {out.stderr.strip()}")
    try:
        return float(json.loads(out.stdout)["format"]["duration"])
    except (KeyError, ValueError) as e:
        raise ProbeError(f"No duration for {path}") from e


def streams(path: Path, ffprobe: str = "ffprobe") -> list[dict[str, object]]:
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        raise ProbeError(f"ffprobe couldn't read {path}: {out.stderr.strip()}")
    result: list[dict[str, object]] = json.loads(out.stdout)["streams"]
    return result
