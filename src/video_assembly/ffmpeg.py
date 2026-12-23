"""Turns a storyboard and its timeline into one FFmpeg command (argv, never a shell string)."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from .storyboard import ClipScene, ImageScene, Storyboard, TitleScene
from .timeline import Slot, ffmetadata, srt, total

DEFAULT_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def escape_filter_value(value: str) -> str:
    """Escapes a value for use inside an FFmpeg filter graph option (paths, colours)."""
    for ch in ("\\", ":", "'", ",", ";", "[", "]", "="):
        value = value.replace(ch, "\\" + ch)
    return value


# DejaVu Sans Bold is about this wide per character, as a share of its size.
CHAR_WIDTH = 0.62


def title_layout(text: str, width: int, height: int) -> tuple[int, list[str]]:
    """A font size and line breaks that keep a title card's text inside the frame, so long
    titles wrap rather than run off the edges, in landscape and in a vertical cut alike."""
    size = max(24, min(width, height) // 12)
    while True:
        per_line = max(8, int(width * 0.86 / (CHAR_WIDTH * size)))
        lines = textwrap.wrap(text, per_line, break_long_words=True) or [text]
        if len(lines) <= 3 or size <= 24:
            return size, lines
        size = int(size * 0.9)


def subtitle_size(width: int, height: int) -> int:
    """libass sizes text against a 288-pixel-high canvas, so a tall frame needs a smaller size."""
    ratio = (width / height) / (16 / 9)
    return max(10, round(22 * min(1.0, ratio) ** 0.5))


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
    video_length = total(slots)
    inputs: list[str] = []
    graph: list[str] = []
    files: dict[Path, str] = {}
    n_inputs = 0

    def add_input(*args: str) -> int:
        nonlocal n_inputs
        inputs.extend(args)
        n_inputs += 1
        return n_inputs - 1

    def fitted(src: str, name: str) -> tuple[list[str], str]:
        """Fits a picture to the output size by the storyboard's fit (bars, crop, or a blurred
        fill), and returns the statements and the label of the result."""
        out = f"[{name}f]"
        if board.fit == "crop":
            return [
                f"{src}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1{out}"
            ], out
        if board.fit == "pad":
            return [
                f"{src}scale={W}:{H}:force_original_aspect_ratio=decrease,"
                f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1{out}"
            ], out
        blur = max(10, min(W, H) // 30)
        # The picture whole in the middle, over a blurred, zoomed copy that fills the frame.
        return [
            f"{src}split=2[{name}a][{name}b]",
            f"[{name}a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur={blur}:2[{name}bg]",
            f"[{name}b]scale={W}:{H}:force_original_aspect_ratio=decrease[{name}fg]",
            f"[{name}bg][{name}fg]overlay=(W-w)/2:(H-h)/2,setsar=1{out}",
        ], out

    # Every scene ends in the same shape, rate, pixel format and timebase, as xfade needs.
    same = f"fps={fps},format=yuv420p,setsar=1,settb=AVTB"
    voice_labels: list[str] = []

    for slot in slots:
        s, i, d = slot.scene, slot.index, slot.duration
        if isinstance(s, ClipScene):
            clip_length = (s.end - s.start) if s.end is not None else d
            idx = add_input("-ss", f"{s.start:.3f}", "-t", f"{min(clip_length, d):.3f}", "-i", str(s.path))
            steps, label = fitted(f"[{idx}:v]", f"c{i}")
            graph += steps
            # Hold the last frame if the voice-over runs longer than the clip.
            graph.append(
                f"{label}fps={fps},format=yuv420p,tpad=stop_mode=clone:stop_duration={d:.3f},"
                f"trim=duration={d:.3f},setpts=PTS-STARTPTS,{same}[s{i}]"
            )
            if s.keep_audio:
                graph.append(
                    f"[{idx}:a]atrim=duration={d:.3f},asetpts=PTS-STARTPTS,"
                    f"adelay={int(slot.start * 1000)}:all=1[ca{i}]"
                )
                voice_labels.append(f"[ca{i}]")
        elif isinstance(s, ImageScene):
            idx = add_input("-loop", "1", "-framerate", str(fps), "-t", f"{d:.3f}", "-i", str(s.path))
            steps, label = fitted(f"[{idx}:v]", f"i{i}")
            graph += steps
            frames = max(1, round(d * fps))
            zoom = (
                f",zoompan=z='1+{s.zoom - 1:.4f}*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2'"
                f":d=1:s={W}x{H}:fps={fps}"
                if s.zoom > 1
                else ""
            )
            graph.append(
                f"{label}{zoom.lstrip(',') + ',' if zoom else ''}format=yuv420p,trim=duration={d:.3f},"
                f"setpts=PTS-STARTPTS,{same}[s{i}]"
            )
        elif isinstance(s, TitleScene):
            idx = add_input("-f", "lavfi", "-i", f"color=c={s.background}:s={W}x{H}:r={fps}:d={d:.3f}")
            # The text goes through a file, so quotes and colons in it need no escaping.
            text_file = workdir / f"title_{i}.txt"
            size, lines = title_layout(s.text, W, H)
            files[text_file] = "\n".join(lines)
            graph.append(
                f"[{idx}:v]drawtext=fontfile='{escape_filter_value(str(font))}'"
                f":textfile='{escape_filter_value(str(text_file))}':fontcolor={s.color}:fontsize={size}"
                f":line_spacing={size // 4}:text_align=C:x=(w-text_w)/2:y=(h-text_h)/2,{same}[s{i}]"
            )

        if s.lower_third:
            # A caption low on the left that fades in, on a dark box so it reads on any picture.
            text_file = workdir / f"lower_third_{i}.txt"
            files[text_file] = s.lower_third
            size = max(18, min(W, H) // 24)
            graph.append(
                f"[s{i}]drawtext=fontfile='{escape_filter_value(str(font))}'"
                f":textfile='{escape_filter_value(str(text_file))}':fontcolor=white:fontsize={size}"
                f":box=1:boxcolor=black@0.6:boxborderw={size // 2}:x=w*0.05:y=h*0.68-text_h"
                f":alpha='if(lt(t,0.4),t/0.4,1)'[v{i}]"
            )
        else:
            graph.append(f"[s{i}]null[v{i}]")

        if s.voiceover:
            idx = add_input("-i", str(s.voiceover))
            graph.append(
                f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"adelay={int(slot.start * 1000)}:all=1[vo{i}]"
            )
            voice_labels.append(f"[vo{i}]")

    # Join the scenes: a cut where there's no transition, xfade where there is one. A
    # transition's offset is where the next scene starts on the timeline.
    joined = f"[v{slots[0].index}]"
    for slot in slots[1:]:
        if slot.transition:
            t = slot.transition
            graph.append(
                f"{joined}[v{slot.index}]xfade=transition={t.type}:duration={t.duration:.3f}"
                f":offset={slot.start:.3f}[j{slot.index}]"
            )
        else:
            graph.append(f"{joined}[v{slot.index}]concat=n=2:v=1:a=0[j{slot.index}]")
        joined = f"[j{slot.index}]"
    graph.append(f"{joined}null[vcat]")

    subs = srt(slots)
    subs_file = workdir / "subtitles.srt"
    video_out = "[vcat]"
    if subs:
        files[subs_file] = subs
        if board.burn_subtitles:
            graph.append(
                f"[vcat]subtitles=filename='{escape_filter_value(str(subs_file))}'"
                f":force_style='Fontsize={subtitle_size(W, H)},Outline=2'[vsub]"
            )
            video_out = "[vsub]"

    # Voice track: every voice-over and kept clip sound, at their scene's start time.
    if voice_labels:
        graph.append(
            f"{''.join(voice_labels)}amix=inputs={len(voice_labels)}:normalize=0:duration=longest,"
            f"apad=whole_dur={video_length:.3f}[voice]"
        )
    else:
        idx = add_input("-f", "lavfi", "-t", f"{video_length:.3f}", "-i", "anullsrc=r=48000:cl=stereo")
        graph.append(f"[{idx}:a]anull[voice]")

    if board.music:
        idx = add_input("-stream_loop", "-1", "-i", str(board.music.path))
        graph.append(
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={video_length:.3f},"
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
    if any(slot.scene.chapter for slot in slots):
        meta_file = workdir / "chapters.txt"
        files[meta_file] = ffmetadata(slots)
        meta_idx = add_input("-f", "ffmetadata", "-i", str(meta_file))
        maps += ["-map_metadata", str(meta_idx), "-map_chapters", str(meta_idx)]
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
        "-t", f"{video_length:.3f}", "-movflags", "+faststart",
        str(output),
    ]  # fmt: skip
    return Command(argv=argv, total=video_length, files=files)
