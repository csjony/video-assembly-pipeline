import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from video_assembly.ffmpeg import escape_filter_value
from video_assembly.storyboard import Storyboard
from video_assembly.timeline import plan, srt


def board(**kw):
    return Storyboard.model_validate({"scenes": [{"type": "title", "text": "Hi", "duration": 2}], **kw})


def test_rejects_bad_storyboards():
    with pytest.raises(ValidationError, match="must be even"):
        board(width=1921)
    with pytest.raises(ValidationError, match="end must be after start"):
        Storyboard.model_validate({"scenes": [{"type": "clip", "path": "a.mp4", "start": 5, "end": 2}]})
    with pytest.raises(ValidationError):
        Storyboard.model_validate({"scenes": [{"type": "slideshow", "duration": 2}]})
    with pytest.raises(ValidationError):
        board(scenes=[], music=None)
    with pytest.raises(ValidationError, match="Extra inputs"):
        board(volume=3)


def test_media_paths_are_relative_to_the_storyboard(tmp_path: Path):
    f = tmp_path / "project" / "story.json"
    f.parent.mkdir()
    f.write_text(
        json.dumps(
            {
                "scenes": [{"type": "image", "path": "img/a.png", "duration": 2, "voiceover": "vo/1.wav"}],
                "music": {"path": "/abs/music.mp3"},
            }
        )
    )
    b = Storyboard.load(f)
    assert b.media_files() == [f.parent / "img/a.png", f.parent / "vo/1.wav", Path("/abs/music.mp3")]


def test_scenes_stretch_to_fit_their_voiceover():
    b = Storyboard.model_validate(
        {
            "scenes": [
                {"type": "title", "text": "Intro", "duration": 2},
                {"type": "clip", "path": "c.mp4", "start": 1, "end": 4},
                {"type": "image", "path": "i.png", "duration": 2, "voiceover": "vo.wav", "subtitle": "Hello"},
                {"type": "clip", "path": "full.mp4", "subtitle": "Bye"},
            ]
        }
    )
    lengths = {"vo.wav": 4.7, "full.mp4": 10.0}
    slots = plan(b, lambda p: lengths[p.name])

    assert [(s.start, s.duration) for s in slots] == [(0, 2), (2, 3), (5, 5.0), (10, 10)]
    assert srt(slots) == (
        "1\n00:00:05,000 --> 00:00:10,000\nHello\n\n2\n00:00:10,000 --> 00:00:20,000\nBye\n"
    )


def test_filter_values_are_escaped():
    assert escape_filter_value("work/a:b's [x].srt") == "work/a\\:b\\'s \\[x\\].srt"
