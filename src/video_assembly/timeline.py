"""Works out when each scene starts and how long it lasts, and writes the subtitle file."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .storyboard import ClipScene, ImageScene, Scene, Storyboard, TitleScene, Transition


@dataclass(frozen=True)
class Slot:
    index: int
    scene: Scene
    start: float
    duration: float
    transition: Transition | None = None  # how this scene comes in; overlaps the previous one

    @property
    def end(self) -> float:
        return self.start + self.duration


def plan(board: Storyboard, duration_of: Callable[[Path], float]) -> list[Slot]:
    """A scene lasts as long as its own length, or its voice-over if that's longer. A transition
    overlaps the end of one scene with the start of the next, so the video gets shorter by its
    length; it's capped at a third of either scene, so no scene is mostly transition."""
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
        transition = None
        if i > 0:
            wanted = scene.transition or board.transition
            if wanted:
                overlap = round(min(wanted.duration, slots[-1].duration / 3, length / 3), 3)
                transition = wanted.model_copy(update={"duration": overlap})
                t -= overlap
        slots.append(Slot(i, scene, round(t, 3), round(length, 3), transition))
        t += length
    return slots


def total(slots: list[Slot]) -> float:
    return round(max(s.end for s in slots), 3) if slots else 0.0


def chapters(slots: list[Slot]) -> list[tuple[float, str]]:
    """(start, title) for each scene that starts a chapter. The first always starts at 0:00."""
    marks = [(s.start, s.scene.chapter) for s in slots if s.scene.chapter]
    if marks and marks[0][0] > 0:
        marks[0] = (0.0, marks[0][1])
    return marks


def youtube_chapters(slots: list[Slot]) -> str:
    """The chapter list as YouTube reads it from a video description."""
    lines = []
    for start, title in chapters(slots):
        m, s = divmod(int(start), 60)
        lines.append(f"{m}:{s:02} {title}")
    return "\n".join(lines)


def ffmetadata(slots: list[Slot]) -> str:
    """Chapter markers in FFmpeg's metadata format, so players can jump between them."""
    marks = chapters(slots)
    end = total(slots)
    out = [";FFMETADATA1"]
    for n, (start, title) in enumerate(marks):
        stop = marks[n + 1][0] if n + 1 < len(marks) else end
        safe = (
            " ".join(title.split())
            .replace("\\", "\\\\")
            .replace("=", "\\=")
            .replace(";", "\\;")
            .replace("#", "\\#")
        )
        out += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={round(start * 1000)}",
            f"END={round(stop * 1000)}",
            f"title={safe}",
        ]
    return "\n".join(out) + "\n"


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
