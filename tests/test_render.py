"""Renders real (tiny) videos with FFmpeg and checks the result with ffprobe."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from video_assembly.cli import app
from video_assembly.probe import duration, streams

pytestmark = [
    pytest.mark.ffmpeg,
    pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed"),
]


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def media(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("media")
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=3", "-f", "lavfi", "-i", "sine=f=440:d=3",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "clip.mp4"))  # fmt: skip
    ff("-f", "lavfi", "-i", "testsrc=s=800x800:d=1", "-frames:v", "1", str(d / "photo.png"))
    ff("-f", "lavfi", "-i", "sine=f=220:d=2.5", str(d / "voice.wav"))
    ff("-f", "lavfi", "-i", "sine=f=330:d=4", "-c:a", "libmp3lame", str(d / "music.mp3"))
    return d


def story(media: Path, **extra: object) -> Path:
    board = {
        "width": 320,
        "height": 180,
        "fps": 15,
        "scenes": [
            {"type": "title", "text": 'It\'s "quoted": and, colons', "duration": 1.5},
            {"type": "clip", "path": "clip.mp4", "start": 0.5, "end": 2.5, "keep_audio": True},
            {
                "type": "image",
                "path": "photo.png",
                "duration": 2,
                "zoom": 1.1,
                "voiceover": "voice.wav",
                "subtitle": "A still photo, with a voice-over",
            },
        ],  # fmt: skip
        "music": {"path": "music.mp3", "volume": 0.3},
        **extra,
    }
    f = media / "story.json"
    f.write_text(json.dumps(board))
    return f


def test_renders_with_soft_subtitles(media: Path, tmp_path: Path):
    out = tmp_path / "out.mp4"
    result = CliRunner().invoke(app, [str(story(media)), "-o", str(out)])
    assert result.exit_code == 0, result.output

    # 1.5 title + 2 clip + 2.8 image (stretched to the 2.5s voice-over plus a pause)
    assert duration(out) == pytest.approx(6.3, abs=0.15)
    kinds = sorted(str(s["codec_type"]) for s in streams(out))
    assert kinds == ["audio", "subtitle", "video"]
    video = next(s for s in streams(out) if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (320, 180)


def test_renders_with_burned_in_subtitles(media: Path, tmp_path: Path):
    out = tmp_path / "burned.mp4"
    result = CliRunner().invoke(app, [str(story(media, burn_subtitles=True)), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert sorted(str(s["codec_type"]) for s in streams(out)) == ["audio", "video"]


def test_dry_run_prints_the_command(media: Path):
    result = CliRunner().invoke(app, [str(story(media)), "--dry-run"])
    assert result.exit_code == 0
    assert "sidechaincompress" in result.output and "loudnorm=I=-16" in result.output


def test_missing_media_is_reported(media: Path, tmp_path: Path):
    f = tmp_path / "bad.json"
    f.write_text(json.dumps({"scenes": [{"type": "image", "path": "nope.png", "duration": 1}]}))
    result = CliRunner().invoke(app, [str(f)])
    assert result.exit_code == 2
    assert "nope.png" in result.output
