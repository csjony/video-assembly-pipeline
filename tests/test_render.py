"""Renders real (tiny) videos with FFmpeg and checks the result with ffprobe."""

import json
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from video_assembly.cli import app
from video_assembly.ffmpeg import DEFAULT_FONT
from video_assembly.measure import loudness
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
    ff("-i", str(d / "clip.mp4"), "-an", "-c", "copy", str(d / "mute.mp4"))
    ff("-f", "lavfi", "-i", "testsrc=s=800x800:d=1", "-frames:v", "1", str(d / "photo.png"))
    ff("-f", "lavfi", "-i", "sine=f=220:d=2.5", str(d / "voice.wav"))
    ff("-f", "lavfi", "-i", "sine=f=330:d=4", "-c:a", "libmp3lame", str(d / "music.mp3"))
    return d


def story(media: Path, **extra: object) -> Path:
    board = {
        "width": 320,
        "height": 180,
        "fps": 20,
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


def test_vertical_cut_with_transitions_chapters_and_report(media: Path, tmp_path: Path):
    board = story(
        media,
        transition={"type": "fade", "duration": 0.5},
        fit="blur",
        burn_subtitles=True,
    )
    data = json.loads(board.read_text())
    data["scenes"][0]["chapter"] = "Start"
    data["scenes"][1]["lower_third"] = "A clip: with 'quotes'"
    data["scenes"][2]["chapter"] = "Photo"
    data["scenes"][2]["transition"] = {"type": "wipeleft", "duration": 0.6}
    board.write_text(json.dumps(data))
    out, chapters, report = tmp_path / "v.mp4", tmp_path / "ch.txt", tmp_path / "r.json"

    result = CliRunner().invoke(
        app,
        [
            str(board),
            "-o",
            str(out),
            "--size",
            "180x320",
            "--chapters",
            str(chapters),
            "--report",
            str(report),
        ],
    )
    assert result.exit_code == 0, result.output

    # 6.3 s of scenes, less the two overlaps (0.5 capped title fade, 0.6 wipe).
    assert duration(out) == pytest.approx(6.3 - 0.5 - 0.6, abs=0.15)
    video = next(s for s in streams(out) if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (180, 320)
    assert chapters.read_text().splitlines()[0] == "0:00 Start"
    r = json.loads(report.read_text())
    assert [s["start"] for s in r["scenes"]] == [0, 1.0, 2.4]
    assert r["loudness"]["integrated"] == pytest.approx(-16, abs=0.6)
    assert r["loudness"]["true_peak"] <= -1  # the ceiling video sites ask for
    assert len(r["loudness"]["momentary"]) > 20


def test_bad_size_is_refused(media: Path):
    assert CliRunner().invoke(app, [str(story(media)), "--size", "big", "--dry-run"]).exit_code == 2
    assert CliRunner().invoke(app, [str(story(media)), "--size", "181x320", "--dry-run"]).exit_code == 2


def render(tmp_path: Path, board: dict[str, object], *options: str) -> Path:
    f = tmp_path / "s.json"
    f.write_text(json.dumps({"width": 320, "height": 180, "fps": 20, **board}))
    out = tmp_path / "out.mp4"
    result = CliRunner().invoke(app, [str(f), "-o", str(out), *options])
    assert result.exit_code == 0, result.output
    return out


def grey(path: Path, at: float, crop: str = "") -> bytes:
    """One frame as grey pixels, 320 x 180."""
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
         "-vf", f"{crop}format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True,
    ).stdout  # fmt: skip


def test_the_smallest_storyboard_renders_and_measures_as_silent(tmp_path: Path):
    # No subtitles, no voice, no music: each of the three once broke it.
    board = {"scenes": [{"type": "title", "text": "Just a card", "duration": 1}]}
    out = render(tmp_path, board, "--report", str(tmp_path / "r.json"))
    assert duration(out) == pytest.approx(1, abs=0.05)
    assert json.loads((tmp_path / "r.json").read_text())["loudness"]["true_peak"] == -120


def test_text_is_shown_as_written(tmp_path: Path):
    title = "100% %{pts} 'a\\\\b'"
    frame = grey(render(tmp_path, {"scenes": [{"type": "title", "text": title, "duration": 1}]}), 0.5)
    lit = [any(v > 128 for v in frame[row * 320 : row * 320 + 320]) for row in range(180)]
    assert any(lit)
    # "%{pts}" read as a clock would change the picture from one moment to the next.
    early = grey(tmp_path / "out.mp4", 0.1)
    assert sum(abs(a - b) > 60 for a, b in zip(early, frame, strict=True)) < 5


def test_long_captions_wrap_inside_the_frame(tmp_path: Path):
    caption = "Dr. Alexandria Featherstonehaugh, Director of Maritime Heritage and Navigation"
    scene = {"type": "title", "text": ".", "background": "#808080", "duration": 1, "lower_third": caption}
    out = render(tmp_path, {"scenes": [scene]}, "--size", "180x320")
    edge = grey(out, 0.8, "crop=6:320:174:0,")  # the caption's dark box never reaches the right edge
    assert min(edge) > 100


def test_mixed_cuts_and_transitions_and_odd_font_folders(tmp_path: Path):
    folder = tmp_path / "it's [my]; fonts, 100%"
    folder.mkdir()
    font = folder / "Title: bold.ttf"
    shutil.copy(DEFAULT_FONT, font)
    cards = [{"type": "title", "text": t, "duration": 1, "subtitle": "Hi"} for t in "abcd"]
    cards[2]["transition"] = {"type": "fade", "duration": 0.3}
    out = render(tmp_path, {"scenes": cards, "burn_subtitles": True}, "--font", str(font))
    assert duration(out) == pytest.approx(3.7, abs=0.05)


def test_sound_stays_with_the_picture_over_many_scenes(tmp_path: Path):
    # Each scene asks for 4.1 frames. The video must be as long as the timeline says.
    scenes = [{"type": "title", "text": str(i), "duration": 0.205} for i in range(60)]
    out = render(tmp_path, {"scenes": scenes}, "--report", str(tmp_path / "r.json"))
    planned = json.loads((tmp_path / "r.json").read_text())["total"]
    assert planned == pytest.approx(60 * 5 / 20)
    for s in streams(out):
        assert float(str(s["duration"])) == pytest.approx(planned, abs=0.06)


def test_a_failed_render_leaves_the_old_video_alone(media: Path, tmp_path: Path, monkeypatch):
    out = tmp_path / "v.mp4"
    out.write_text("last week's video")
    monkeypatch.setattr("video_assembly.ffmpeg.subtitle_size", lambda *_: "nonsense'[")
    result = CliRunner().invoke(app, [str(story(media, burn_subtitles=True)), "-o", str(out)])
    assert result.exit_code == 1 and "couldn't render" in result.output
    assert out.read_text() == "last week's video" and [p.name for p in tmp_path.iterdir()] == ["v.mp4"]


def test_mistakes_are_named_before_anything_renders(media: Path, tmp_path: Path):
    def says(board: object, *options: str) -> str:
        f = media / "bad.json"
        f.write_text(board if isinstance(board, str) else json.dumps(board))
        result = CliRunner().invoke(app, [str(f), "-o", str(tmp_path / "x.mp4"), *options])
        assert result.exit_code == 2, result.output
        return result.output

    photo = {"type": "image", "path": "photo.png", "duration": 1}
    assert "isn't valid" in says("{not json")
    assert "voice-over has no sound" in says({"scenes": [{**photo, "voiceover": "photo.png"}]})
    assert "keeps its clip's sound" in says(
        {"scenes": [{"type": "clip", "path": "mute.mp4", "keep_audio": True}]}
    )
    assert "image has no picture" in says({"scenes": [{**photo, "path": "voice.wav"}]})
    assert "starts at 9 s" in says({"scenes": [{"type": "clip", "path": "clip.mp4", "start": 9}]})
    assert "no folder" in says({"scenes": [photo]}, "--report", str(tmp_path / "nowhere/r.json"))
    clip = {"scenes": [{"type": "clip", "path": "clip.mp4"}]}
    assert "would replace it" in says(clip, "-o", str(media / "clip.mp4"))
    assert "isn't valid" not in says({"scenes": [{**photo, "path": "story-missing.png"}]})


def test_the_printed_command_runs_with_a_workdir(media: Path, tmp_path: Path):
    out = tmp_path / "by-hand.mp4"
    args = [str(story(media)), "-o", str(out), "--dry-run", "--workdir", str(tmp_path / "work")]
    printed = CliRunner().invoke(app, args).stdout
    subprocess.run(shlex.split(printed), check=True, capture_output=True)
    assert loudness(out).integrated == pytest.approx(-16, abs=3)
