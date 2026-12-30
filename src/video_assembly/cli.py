"""assemble storyboard.json -o video.mp4"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from . import ffmpeg, measure, probe, timeline
from .storyboard import Storyboard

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
) -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise typer.BadParameter(f"{tool} isn't installed or isn't on PATH")
    try:
        board = Storyboard.load(storyboard)
    except ValidationError as e:
        typer.echo(f"The storyboard isn't valid:\n{e}", err=True)
        raise typer.Exit(2) from e

    if size:
        if not (m := re.fullmatch(r"(\d+)x(\d+)", size)):
            raise typer.BadParameter("use WIDTHxHEIGHT, e.g. 1080x1920", param_hint="--size")
        board.width, board.height = int(m[1]), int(m[2])
    if fit:
        board.fit = fit  # type: ignore[assignment]
    try:
        board = Storyboard.model_validate(board.model_dump())
    except ValidationError as e:
        typer.echo(f"Those options don't make a valid storyboard:\n{e}", err=True)
        raise typer.Exit(2) from e

    missing = [str(p) for p in board.media_files() if not p.is_file()]
    if missing:
        typer.echo("Missing media files:\n  " + "\n  ".join(missing), err=True)
        raise typer.Exit(2)
    if any(s.type == "title" for s in board.scenes) and not font.is_file():
        raise typer.BadParameter(f"font not found: {font}")

    slots = timeline.plan(board, probe.duration)
    with tempfile.TemporaryDirectory(prefix="assemble-") as tmp:
        cmd = ffmpeg.build(board, slots, output, Path(tmp), font=font)
        if dry_run:
            typer.echo(shlex.join(cmd.argv))
            return
        cmd.write_files()
        # Listen to the mix first, so its loudness can be set exactly in the render.
        heard = subprocess.run(cmd.listen, capture_output=True, text=True, check=False)
        if heard.returncode == 0:
            stats = ffmpeg.parse_mix_stats(heard.stderr)
            cmd = ffmpeg.build(board, slots, output, Path(tmp), font=font, mix=stats)
        typer.echo(f"Rendering {len(slots)} scenes, {cmd.total:.1f}s, to {output}")
        result = subprocess.run(cmd.argv, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            typer.echo(result.stderr[-4000:], err=True)
            raise typer.Exit(1)
    typer.echo(f"Done: {output} ({probe.duration(output):.1f}s)")
    if chapters:
        chapters.write_text(timeline.youtube_chapters(slots) + "\n", encoding="utf-8")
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
