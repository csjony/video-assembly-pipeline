"""Works out when each scene starts and how long it lasts, and writes the subtitle file."""

from __future__ import annotations

import math
import re
import textwrap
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
    voice: float | None = None  # how long its voice-over is

    @property
    def end(self) -> float:
        return self.start + self.duration


class PlanError(ValueError):
    """A scene that can't be made from the files it names."""


def plan(board: Storyboard, duration_of: Callable[[Path], float]) -> list[Slot]:
    """A scene lasts as long as its own length, or its voice-over if that's longer. A transition
    overlaps the end of one scene with the start of the next, so the video gets shorter by its
    length; it's capped at a third of either scene, so no scene is mostly transition.

    Everything is counted in whole frames. A picture can only change on a frame, so a scene of 2.81 s
    really shows for 2.833 s at 30 fps. Left uncounted, those extra moments add up, and after a
    hundred scenes the picture runs seconds behind the voice."""

    def frames(seconds: float) -> int:
        return max(1, math.ceil(round(seconds * board.fps, 3)))

    def seconds(count: int) -> float:
        return round(count / board.fps, 6)

    slots: list[Slot] = []
    at = before = 0  # in frames: where the next scene starts, and how long the last one is
    for i, scene in enumerate(board.scenes):
        if isinstance(scene, ClipScene):
            available = duration_of(scene.path)
            # Half a second of grace: files often end a little before their stated length.
            if scene.start >= available or (scene.end or 0) > available + 0.5:
                asked = (
                    f"starts at {scene.start:g} s" if scene.start >= available else f"ends at {scene.end:g} s"
                )
                raise PlanError(f"Scene {i + 1} {asked}, but {scene.path.name} is {available:.1f} s long")
            length = (scene.end if scene.end is not None else available) - scene.start
        elif isinstance(scene, ImageScene | TitleScene):
            length = scene.duration
        voice = duration_of(scene.voiceover) if scene.voiceover else None
        if voice is not None:
            length = max(length, voice + 0.3)  # a breath after the voice ends
        shown = frames(length)
        transition = None
        wanted = scene.transition or board.transition
        if i > 0 and wanted:
            overlap = min(round(wanted.duration * board.fps), before // 3, shown // 3)
            if overlap > 0:  # too short a scene for any: a straight cut
                transition = wanted.model_copy(update={"duration": seconds(overlap)})
                at -= overlap
        slots.append(Slot(i, scene, seconds(at), seconds(shown), transition, voice))
        at += shown
        before = shown
    return slots


def total(slots: list[Slot]) -> float:
    return round(max(s.end for s in slots), 6) if slots else 0.0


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
        h, m = divmod(m, 60)
        lines.append(f"{h}:{m:02}:{s:02} {title}" if h else f"{m}:{s:02} {title}")
    return "\n".join(lines)


def youtube_problem(slots: list[Slot]) -> str | None:
    """Why YouTube would ignore the chapter list, if it would."""
    starts = [start for start, _ in chapters(slots)]
    if len(starts) < 3:
        return f"YouTube needs at least 3 chapters, not {len(starts)}"
    if min(b - a for a, b in zip(starts, [*starts[1:], total(slots)], strict=True)) < 10:
        return "YouTube needs every chapter to last at least 10 seconds"
    return None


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


# The most characters one subtitle shows at once: two lines of a widescreen picture.
CUE_LENGTH = 84


def cues(slots: list[Slot]) -> list[tuple[float, float, str]]:
    """(start, end, text) for every subtitle. A long text is split at its sentences, and a long
    sentence at a word, and each piece stays up for its share of the voice-over (or the scene)."""
    out: list[tuple[float, float, str]] = []
    for slot in slots:
        text = " ".join((slot.scene.subtitle or "").split())
        if not text:
            continue
        pieces = [text]
        if len(text) > CUE_LENGTH:
            sentences = re.split(r"(?<=[.!?])\s+", text)
            pieces = [
                part
                for s in sentences
                for part in textwrap.wrap(s, max(CUE_LENGTH // 2, len(s) // -(-len(s) // CUE_LENGTH) + 8))
            ]
        spoken = slot.voice if slot.voice is not None else slot.duration
        t, letters = slot.start, sum(map(len, pieces))
        for n, piece in enumerate(pieces, start=1):
            # The last piece stays until the scene ends.
            end = slot.end if n == len(pieces) else t + spoken * len(piece) / letters
            out.append((round(t, 3), round(end, 3), piece))
            t = end
    # A transition overlaps two scenes; one subtitle leaves as the next arrives.
    following = [*(start for start, _, _ in out[1:]), float("inf")][: len(out)]
    return [(start, min(end, nxt), text) for (start, end, text), nxt in zip(out, following, strict=True)]


def srt(slots: list[Slot]) -> str:
    """The subtitles as a SubRip file."""
    return "\n".join(
        f"{n}\n{_timestamp(start)} --> {_timestamp(end)}\n{text}\n"
        for n, (start, end, text) in enumerate(cues(slots), start=1)
    )
