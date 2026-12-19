"""assemble storyboard.json -o video.mp4"""

from __future__ import annotations

import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from . import ffmpeg, probe, timeline
from .storyboard import Storyboard

app = typer.Typer(help="Build a video from a JSON storyboard with FFmpeg.", add_completion=False)


@app.command()
def main(
    storyboard: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option("-o", "--output")] = Path("video.mp4"),
    font: Annotated[Path, typer.Option(help="TTF font for title cards")] = ffmpeg.DEFAULT_FONT,
    dry_run: Annotated[bool, typer.Option(help="Print the FFmpeg command and stop")] = False,
) -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise typer.BadParameter(f"{tool} isn't installed or isn't on PATH")
    try:
        board = Storyboard.load(storyboard)
    except ValidationError as e:
        typer.echo(f"The storyboard isn't valid:\n{e}", err=True)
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
        typer.echo(f"Rendering {len(slots)} scenes, {cmd.total:.1f}s, to {output}")
        result = subprocess.run(cmd.argv, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            typer.echo(result.stderr[-4000:], err=True)
            raise typer.Exit(1)
    typer.echo(f"Done: {output} ({probe.duration(output):.1f}s)")


if __name__ == "__main__":
    app()
