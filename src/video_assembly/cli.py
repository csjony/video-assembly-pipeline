"""assemble storyboard.json -o video.mp4"""

from __future__ import annotations

import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated

import typer

from . import ffmpeg, measure, probe, timeline
from .storyboard import ClipScene, ImageScene, Storyboard

AUDIO, VIDEO = "audio", "video"


def _stop(message: object, code: int = 2) -> typer.Exit:
    typer.echo(str(message), err=True)
    return typer.Exit(code)


def _check_media(board: Storyboard) -> None:
    """Each file exists and holds what its scene needs. FFmpeg would say so too, minutes later and
    in words like "Stream specifier ':a' in filtergraph description matches no streams"."""
    if missing := [str(p) for p in board.media_files() if not p.is_file()]:
        raise _stop("Missing media files:\n  " + "\n  ".join(missing))

    @functools.cache
    def kinds(path: Path) -> set[object]:
        return {s.get("codec_type") for s in probe.streams(path)}

    wanted: list[tuple[str, Path, str]] = []
    for i, s in enumerate(board.scenes, 1):
        if isinstance(s, ClipScene | ImageScene):
            wanted.append((f"Scene {i}'s {s.type}", s.path, VIDEO))
        if isinstance(s, ClipScene) and s.keep_audio:
            wanted.append((f"Scene {i} keeps its clip's sound, but it", s.path, AUDIO))
        if s.voiceover:
            wanted.append((f"Scene {i}'s voice-over", s.voiceover, AUDIO))
    if board.music:
        wanted.append(("The music", board.music.path, AUDIO))
    for what, path, kind in wanted:
        if kind not in kinds(path):
            raise _stop(f"{what} has no {'sound' if kind == AUDIO else 'picture'} in it: {path}")


def _ffmpeg_major() -> int:
    out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, check=False).stdout  # noqa: S607
    found = re.match(r"ffmpeg version n?(\d+)", out)
    return int(found[1]) if found else 99  # a build from source, named after its commit, is a recent one


def _run(argv: list[str], what: str) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise _stop(f"FFmpeg couldn't {what}:\n{done.stderr[-4000:]}", code=1)
    return done.stderr


app = typer.Typer(help="Build a video from a JSON storyboard with FFmpeg.", add_completion=False)


@app.command()
def main(
    storyboard: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option("-o", "--output")] = Path("video.mp4"),
    font: Annotated[Path, typer.Option(help="TTF font for title cards")] = ffmpeg.DEFAULT_FONT,
    dry_run: Annotated[bool, typer.Option(help="Print the FFmpeg command and stop")] = False,
    size: Annotated[
        str | None, typer.Option(help="Override the storyboard's size, e.g. 1080x1920 for a vertical cut")
    ] = None,
    fit: Annotated[
        str | None, typer.Option(help="Override how pictures fit the frame: pad, crop or blur")
    ] = None,
    chapters: Annotated[
        Path | None, typer.Option(help="Also write the chapter list for a YouTube description")
    ] = None,
    report: Annotated[
        Path | None, typer.Option(help="Also write a JSON report: the timeline and the measured loudness")
    ] = None,
    workdir: Annotated[
        Path | None,
        typer.Option(help="Keep the files the command reads (titles, subtitles, chapters) in this folder"),
    ] = None,
) -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise typer.BadParameter(f"{tool} isn't installed or isn't on PATH")
    try:
        board = Storyboard.load(storyboard)
    except ValueError as e:  # JSON that doesn't parse, or a storyboard that doesn't validate
        raise _stop(f"The storyboard isn't valid:\n{e}") from e

    if size:
        if not (m := re.fullmatch(r"(\d+)x(\d+)", size)):
            raise typer.BadParameter("use WIDTHxHEIGHT, e.g. 1080x1920", param_hint="--size")
        board.width, board.height = int(m[1]), int(m[2])
    if fit:
        board.fit = fit  # type: ignore[assignment]
    try:
        board = Storyboard.model_validate(board.model_dump())
    except ValueError as e:
        raise _stop(f"Those options don't make a valid storyboard:\n{e}") from e

    for folder in {p.resolve().parent for p in (output, chapters, report) if p}:
        if not folder.is_dir():
            raise _stop(f"There is no folder {folder}")
    if output.resolve() in {p.resolve() for p in (storyboard, *board.media_files())}:
        raise _stop(f"{output} is one of the storyboard's own files; the video would replace it")
    if any(s.type == "title" or s.lower_third for s in board.scenes) and not font.is_file():
        raise typer.BadParameter(f"font not found: {font}")

    try:
        _check_media(board)
        slots = timeline.plan(board, probe.duration)
    except (probe.ProbeError, timeline.PlanError) as e:
        raise _stop(e) from e

    with tempfile.TemporaryDirectory(prefix="assemble-") as tmp:
        work = workdir or Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        cmd = ffmpeg.build(board, slots, output, work, font=font)
        if dry_run:
            typer.echo(shlex.join(cmd.argv))
            if workdir:
                cmd.write_files()
            elif cmd.files:
                typer.echo("To run it yourself, add --workdir: the command reads files from there.", err=True)
            return
        cmd.write_files()
        major = _ffmpeg_major()
        # Listen to the mix first, so its loudness can be set exactly in the render.
        heard = _run(ffmpeg.through_file(cmd.listen, work / "listen.txt", major), "mix the sound")
        # The render goes to a file of its own until it's whole, so a failed one can't replace a good video.
        partial = output.with_name(f".{output.stem}.partial{output.suffix}")
        mix = ffmpeg.parse_mix_stats(heard)
        cmd = ffmpeg.build(board, slots, partial, work, font=font, mix=mix, silent=mix is None)
        typer.echo(f"Rendering {len(slots)} scenes, {cmd.total:.1f}s, to {output}")
        try:
            _run(ffmpeg.through_file(cmd.argv, work / "graph.txt", major), "render the video")
            os.replace(partial, output)
        finally:
            partial.unlink(missing_ok=True)
    typer.echo(f"Done: {output} ({probe.duration(output):.1f}s)")
    if chapters:
        chapters.write_text(timeline.youtube_chapters(slots) + "\n", encoding="utf-8")
        if problem := timeline.youtube_problem(slots):
            typer.echo(f"Note: {problem}, or it shows none.")
    if report:
        level = measure.loudness(output)
        typer.echo(
            f"Loudness {level.integrated} LUFS (target {board.loudness}), true peak {level.true_peak} dBFS"
        )
        report.write_text(json.dumps(_report(board, slots, level), indent=1), encoding="utf-8")


def _report(board: Storyboard, slots: list[timeline.Slot], level: measure.Loudness) -> dict[str, object]:
    scenes = []
    for slot in slots:
        s = slot.scene
        scenes.append(
            {
                "index": slot.index,
                "type": s.type,
                "label": getattr(s, "text", None) or (Path(str(getattr(s, "path", ""))).name),
                "start": slot.start,
                "duration": slot.duration,
                "transition": slot.transition.model_dump() if slot.transition else None,
                "voiceover": slot.voice,
                "subtitle": s.subtitle,
                "lower_third": s.lower_third,
                "chapter": s.chapter,
            }
        )
    return {
        "width": board.width,
        "height": board.height,
        "fps": board.fps,
        "total": timeline.total(slots),
        "target_loudness": board.loudness,
        "music": bool(board.music),
        "duck": bool(board.music and board.music.duck),
        "chapters": timeline.chapters(slots),
        "cues": timeline.cues(slots),
        "scenes": scenes,
        "loudness": {
            "integrated": level.integrated,
            "range": level.range,
            "true_peak": level.true_peak,
            "momentary": level.momentary,
        },
    }


if __name__ == "__main__":
    app()
