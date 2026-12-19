"""Turns a storyboard and its timeline into one FFmpeg command (argv, never a shell string)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .storyboard import ClipScene, ImageScene, Storyboard, TitleScene
from .timeline import Slot, srt

DEFAULT_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def escape_filter_value(value: str) -> str:
    """Escapes a value for use inside an FFmpeg filter graph option (paths, colours)."""
    for ch in ("\\", ":", "'", ",", ";", "[", "]", "="):
        value = value.replace(ch, "\\" + ch)
    return value


@dataclass
class Command:
    argv: list[str]
    total: float
    files: dict[Path, str] = field(default_factory=dict)  # helper files to write first

    def write_files(self) -> None:
        for path, content in self.files.items():
            path.write_text(content, encoding="utf-8")


def build(
    board: Storyboard,
    slots: list[Slot],
    output: Path,
    workdir: Path,
    font: Path = DEFAULT_FONT,
    ffmpeg: str = "ffmpeg",
) -> Command:
    W, H, fps = board.width, board.height, board.fps
    total = round(sum(s.duration for s in slots), 3)
    inputs: list[str] = []
    graph: list[str] = []
    files: dict[Path, str] = {}
    n_inputs = 0

    def add_input(*args: str) -> int:
        nonlocal n_inputs
        inputs.extend(args)
        n_inputs += 1
        return n_inputs - 1

    fit = (
        f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
        f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
    )
    voice_labels: list[str] = []

    for slot in slots:
        s, i, d = slot.scene, slot.index, slot.duration
        if isinstance(s, ClipScene):
            length = (s.end - s.start) if s.end is not None else d
            idx = add_input("-ss", f"{s.start:.3f}", "-t", f"{min(length, d):.3f}", "-i", str(s.path))
            # Hold the last frame if the voice-over runs longer than the clip.
            graph.append(
                f"[{idx}:v]{fit},fps={fps},format=yuv420p,tpad=stop_mode=clone:stop_duration={d:.3f},"
                f"trim=duration={d:.3f},setpts=PTS-STARTPTS[v{i}]"
            )
            if s.keep_audio:
                graph.append(
                    f"[{idx}:a]atrim=duration={d:.3f},asetpts=PTS-STARTPTS,"
                    f"adelay={int(slot.start * 1000)}:all=1[ca{i}]"
                )
                voice_labels.append(f"[ca{i}]")
        elif isinstance(s, ImageScene):
            idx = add_input("-loop", "1", "-framerate", str(fps), "-t", f"{d:.3f}", "-i", str(s.path))
            frames = max(1, round(d * fps))
            zoom = (
                f",zoompan=z='1+{s.zoom - 1:.4f}*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2'"
                f":d=1:s={W}x{H}:fps={fps}"
                if s.zoom > 1
                else ""
            )
            graph.append(
                f"[{idx}:v]{fit}{zoom},format=yuv420p,trim=duration={d:.3f},setpts=PTS-STARTPTS[v{i}]"
            )
        elif isinstance(s, TitleScene):
            idx = add_input("-f", "lavfi", "-i", f"color=c={s.background}:s={W}x{H}:r={fps}:d={d:.3f}")
            # The text goes through a file, so quotes and colons in it need no escaping.
            text_file = workdir / f"title_{i}.txt"
            files[text_file] = s.text
            size = max(24, H // 12)
            graph.append(
                f"[{idx}:v]drawtext=fontfile='{escape_filter_value(str(font))}'"
                f":textfile='{escape_filter_value(str(text_file))}':fontcolor={s.color}:fontsize={size}"
                f":x=(w-text_w)/2:y=(h-text_h)/2,format=yuv420p,setsar=1[v{i}]"
            )

        if s.voiceover:
            idx = add_input("-i", str(s.voiceover))
            graph.append(
                f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"adelay={int(slot.start * 1000)}:all=1[vo{i}]"
            )
            voice_labels.append(f"[vo{i}]")

    video_in = "".join(f"[v{s.index}]" for s in slots)
    graph.append(f"{video_in}concat=n={len(slots)}:v=1:a=0[vcat]")

    subs = srt(slots)
    subs_file = workdir / "subtitles.srt"
    video_out = "[vcat]"
    if subs:
        files[subs_file] = subs
        if board.burn_subtitles:
            graph.append(
                f"[vcat]subtitles=filename='{escape_filter_value(str(subs_file))}'"
                f":force_style='Fontsize=22,Outline=2'[vsub]"
            )
            video_out = "[vsub]"

    # Voice track: every voice-over and kept clip sound, at their scene's start time.
    if voice_labels:
        graph.append(
            f"{''.join(voice_labels)}amix=inputs={len(voice_labels)}:normalize=0:duration=longest,"
            f"apad=whole_dur={total:.3f}[voice]"
        )
    else:
        idx = add_input("-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo")
        graph.append(f"[{idx}:a]anull[voice]")

    if board.music:
        idx = add_input("-stream_loop", "-1", "-i", str(board.music.path))
        graph.append(
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={total:.3f},"
            f"volume={board.music.volume}[music]"
        )
        if board.music.duck and voice_labels:
            graph.append("[voice]asplit=2[voice_mix][voice_key]")
            graph.append(
                "[music][voice_key]sidechaincompress=threshold=0.03:ratio=10:attack=20:release=500[ducked]"
            )
            graph.append("[voice_mix][ducked]amix=inputs=2:normalize=0:duration=first[mixed]")
        else:
            graph.append("[voice][music]amix=inputs=2:normalize=0:duration=first[mixed]")
        mixed = "[mixed]"
    else:
        mixed = "[voice]"
    graph.append(f"{mixed}loudnorm=I={board.loudness}:TP=-1.5:LRA=11,aresample=48000[aout]")

    maps = ["-map", video_out, "-map", "[aout]"]
    sub_args: list[str] = []
    if subs and not board.burn_subtitles:
        sub_idx = add_input("-i", str(subs_file))
        maps += ["-map", f"{sub_idx}:s"]
        sub_args = ["-c:s", "mov_text", "-metadata:s:s:0", "language=eng"]

    argv = [
        ffmpeg, "-hide_banner", "-y", *inputs,
        "-filter_complex", ";".join(graph),
        *maps,
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "192k", *sub_args,
        "-t", f"{total:.3f}", "-movflags", "+faststart",
        str(output),
    ]  # fmt: skip
    return Command(argv=argv, total=total, files=files)
