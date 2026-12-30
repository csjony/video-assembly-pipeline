import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from video_assembly.ffmpeg import escape_filter_value, parse_mix_stats
from video_assembly.storyboard import Storyboard
from video_assembly.timeline import cues, plan, srt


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


def test_transitions_overlap_scenes_and_chapters_follow():
    from video_assembly.timeline import chapters, ffmetadata, total, youtube_chapters

    b = Storyboard.model_validate(
        {
            "transition": {"type": "fade", "duration": 1},
            "scenes": [
                {"type": "title", "text": "Intro", "duration": 3, "chapter": "Intro"},
                {"type": "title", "text": "Cut", "duration": 6, "transition": None},
                {"type": "title", "text": "Wipe", "duration": 6, "chapter": "Part = two; #2",
                 "transition": {"type": "wipeleft", "duration": 2}},
                {"type": "title", "text": "Short", "duration": 1.5},
            ],
        }
    )  # fmt: skip
    slots = plan(b, lambda p: 0)

    # Scene 2 has no transition of its own, so it takes the default fade; scene 4's fade is
    # capped at a third of its 1.5 s.
    assert [(s.start, s.duration) for s in slots] == [(0, 3), (2, 6), (6, 6), (11.5, 1.5)]
    assert [s.transition.type if s.transition else None for s in slots] == [None, "fade", "wipeleft", "fade"]
    assert slots[3].transition and slots[3].transition.duration == 0.5
    assert total(slots) == 13
    assert chapters(slots) == [(0, "Intro"), (6, "Part = two; #2")]
    assert youtube_chapters(slots) == "0:00 Intro\n0:06 Part = two; #2"
    assert "title=Part \\= two\\; \\#2" in ffmetadata(slots)
    assert "START=6000\nEND=13000" in ffmetadata(slots)


def test_title_layout_wraps_long_titles_to_fit():
    from video_assembly.ffmpeg import CHAR_WIDTH, subtitle_size, title_layout

    size, lines = title_layout("From a JSON storyboard to a finished video", 1280, 720)
    assert len(lines) > 1
    assert all(len(line) * CHAR_WIDTH * size <= 1280 * 0.86 for line in lines)
    vertical_size, vertical_lines = title_layout("From a JSON storyboard to a finished video", 720, 1280)
    assert len(vertical_lines) >= len(lines)
    assert subtitle_size(1920, 1080) == 22 and subtitle_size(1080, 1920) < 22


def test_loudness_log_is_parsed():
    from video_assembly.measure import parse

    log = (
        "[Parsed_ebur128_0 @ 0x1] t: 0.1   TARGET:-23 LUFS    M:-inf S:-inf     I: -70.0 LUFS\n"
        "[Parsed_ebur128_0 @ 0x1] t: 0.2   TARGET:-23 LUFS    M: -18.3 S:-120.7     I: -18.3 LUFS\n"
        "  Integrated loudness:\n    I:         -16.1 LUFS\n    Threshold: -26.4 LUFS\n"
        "  Loudness range:\n    LRA:         3.2 LU\n"
        "  True peak:\n    Peak:        -1.6 dBFS\n"
    )
    got = parse(log.replace("Integrated loudness:\n    I:", "Integrated loudness:\n    I:"))
    assert got.momentary == [(0.1, -120.0), (0.2, -18.3)]
    assert (got.integrated, got.range, got.true_peak) == (-16.1, 3.2, -1.6)


def test_long_subtitles_split_at_sentences_and_follow_the_voice():
    text = (
        "The lamp itself is small. Rings of glass around it bend its light into one flat beam, "
        "seen many miles away."
    )
    board = Storyboard.model_validate(
        {"scenes": [{"type": "title", "text": "T", "duration": 12, "voiceover": "v.wav", "subtitle": text}]}
    )
    found = cues(plan(board, lambda _: 10.0))
    assert found[0][2] == "The lamp itself is small."
    assert " ".join(c[2] for c in found) == text  # nothing lost
    assert all(len(c[2]) <= 84 for c in found)
    assert [c[0] for c in found[1:]] == [c[1] for c in found[:-1]]  # no gaps, no overlaps
    assert found[1][0] == pytest.approx(10 * 25 / (len(text) - len(found) + 1), abs=0.01)
    assert found[-1][1] == 12


def test_mix_stats_are_read_and_silence_is_skipped():
    log = """[Parsed_loudnorm_3 @ 0x1]
{
	"input_i" : "-21.55", "input_tp" : "-4.10", "input_lra" : "6.30", "input_thresh" : "-32.08",
	"output_i" : "-16.02", "normalization_type" : "dynamic", "target_offset" : "0.12"
}"""
    stats = parse_mix_stats(log)
    assert stats and (stats.integrated, stats.true_peak, stats.offset) == (-21.55, -4.1, 0.12)
    assert parse_mix_stats(log.replace("-21.55", "-inf")) is None
