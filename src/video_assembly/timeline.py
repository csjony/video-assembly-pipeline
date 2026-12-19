"""Works out when each scene starts and how long it lasts, and writes the subtitle file."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .storyboard import ClipScene, ImageScene, Scene, Storyboard, TitleScene


@dataclass(frozen=True)
class Slot:
    index: int
    scene: Scene
    start: float
    duration: float

    @property
    def end(self) -> float:
        return self.start + self.duration


def plan(board: Storyboard, duration_of: Callable[[Path], float]) -> list[Slot]:
    """A scene lasts as long as its own length, or its voice-over if that's longer."""
    slots: list[Slot] = []
    t = 0.0
    for i, scene in enumerate(board.scenes):
        if isinstance(scene, ClipScene):
            end = scene.end if scene.end is not None else duration_of(scene.path)
            length = end - scene.start
        elif isinstance(scene, ImageScene | TitleScene):
            length = scene.duration
        if scene.voiceover:
            length = max(length, duration_of(scene.voiceover) + 0.3)  # a breath after the voice ends
        slots.append(Slot(i, scene, round(t, 3), round(length, 3)))
        t += length
    return slots


def _timestamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def srt(slots: list[Slot]) -> str:
    """SubRip subtitles, one cue per scene that has subtitle text."""
    cues = []
    for n, slot in enumerate((s for s in slots if s.scene.subtitle), start=1):
        text = (slot.scene.subtitle or "").replace("\r", "").strip()
        cues.append(f"{n}\n{_timestamp(slot.start)} --> {_timestamp(slot.end)}\n{text}\n")
    return "\n".join(cues)
