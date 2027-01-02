"""The storyboard format: what goes in the video, in order. Validated before anything runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]

# A few of FFmpeg's xfade transitions that suit explainer and social videos.
TransitionType = Literal[
    "fade",
    "fadeblack",
    "dissolve",
    "wipeleft",
    "wiperight",
    "slideleft",
    "slideup",
    "circleopen",
    "smoothleft",
]


class Transition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: TransitionType = "fade"
    duration: float = Field(default=0.5, gt=0, le=3)


class _Scene(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voiceover: Path | None = None
    subtitle: str | None = Field(default=None, max_length=300)
    # A name or caption shown low on the left while the scene plays.
    lower_third: str | None = Field(default=None, max_length=80)
    # Starts a chapter: a marker in the file, and a line in the YouTube chapter list.
    chapter: str | None = Field(default=None, max_length=80)
    # How this scene comes in; overrides the storyboard's default. None means a straight cut.
    transition: Transition | None = None


class ClipScene(_Scene):
    type: Literal["clip"]
    path: Path
    start: float = Field(default=0, ge=0)
    end: float | None = Field(default=None, gt=0)
    keep_audio: bool = False

    @model_validator(mode="after")
    def _range(self) -> ClipScene:
        if self.end is not None and self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class ImageScene(_Scene):
    type: Literal["image"]
    path: Path
    duration: float = Field(gt=0, le=600)
    # A slow zoom ("Ken Burns") so stills don't look frozen.
    zoom: float = Field(default=1.0, ge=1.0, le=1.5)


class TitleScene(_Scene):
    type: Literal["title"]
    text: str = Field(min_length=1, max_length=120)
    duration: float = Field(gt=0, le=60)
    background: HexColor = "#111111"
    color: HexColor = "#ffffff"


Scene = Annotated[ClipScene | ImageScene | TitleScene, Field(discriminator="type")]


class Music(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: Path
    volume: float = Field(default=0.25, gt=0, le=1)
    # Lower the music under voice-over (sidechain compression).
    duck: bool = True


class Storyboard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width: int = Field(default=1920, ge=160, le=3840)
    height: int = Field(default=1080, ge=90, le=2160)
    fps: int = Field(default=30, ge=12, le=60)
    scenes: list[Scene] = Field(min_length=1, max_length=500)
    music: Music | None = None
    burn_subtitles: bool = False
    # Three letters (ISO 639-2), so players can name the subtitle track.
    subtitle_language: str = Field(default="eng", pattern=r"^[a-z]{3}$")
    # Pictures of another shape: pad with bars, crop to fill, or fill with a blurred copy.
    fit: Literal["pad", "crop", "blur"] = "pad"
    # The transition between scenes that don't set their own.
    transition: Transition | None = None
    # Target loudness for the final mix, in LUFS (-16 suits online video, -14 YouTube-ish).
    loudness: float = Field(default=-16, ge=-30, le=-9)

    @field_validator("width", "height")
    @classmethod
    def _even(cls, v: int) -> int:
        if v % 2:
            raise ValueError("must be even, for H.264")
        return v

    @classmethod
    def load(cls, path: Path) -> Storyboard:
        """Loads a storyboard; relative media paths are relative to the storyboard file."""
        board = cls.model_validate(json.loads(path.read_text(encoding="utf-8")))
        base = path.parent
        for scene in board.scenes:
            if isinstance(scene, ClipScene | ImageScene) and not scene.path.is_absolute():
                scene.path = base / scene.path
            if scene.voiceover and not scene.voiceover.is_absolute():
                scene.voiceover = base / scene.voiceover
        if board.music and not board.music.path.is_absolute():
            board.music.path = base / board.music.path
        return board

    def media_files(self) -> list[Path]:
        files: list[Path] = []
        for s in self.scenes:
            if isinstance(s, ClipScene | ImageScene):
                files.append(s.path)
            if s.voiceover:
                files.append(s.voiceover)
        if self.music:
            files.append(self.music.path)
        return files
