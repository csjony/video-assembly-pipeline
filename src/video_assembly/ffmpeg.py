"""Turns a storyboard and its timeline into one FFmpeg command (argv, never a shell string)."""

from __future__ import annotations

import json
import math
import re
import struct
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from .storyboard import ClipScene, ImageScene, Storyboard, TitleScene
from .timeline import Slot, ffmetadata, srt, total

DEFAULT_FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def escape_filter_value(value: str) -> str:
    """Escapes a value for an option of a filter in a filter graph, as FFmpeg reads it: first the
    filter's own options, where : ' and \\ mean something, then the graph, where more do."""
    for level in ("\\:'", "\\'[],;"):
        value = "".join("\\" + ch if ch in level else ch for ch in value)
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
            # Break the lines evenly, rather than leave one word alone on the last.
            for shorter in range(per_line - 1, max(map(len, text.split()), default=0), -1):
                even = textwrap.wrap(text, shorter)
                if len(even) > len(lines):
                    break
                lines = even
            return size, lines
        size = int(size * 0.9)


def subtitle_size(width: int, height: int) -> int:
    """libass sizes text against a 288-pixel-high canvas, so a tall frame needs a smaller size."""
    ratio = (width / height) / (16 / 9)
    return max(10, round(22 * math.sqrt(min(1.0, ratio))))


def font_family(path: Path) -> str | None:
    """The family name in a TrueType or OpenType file, which is how libass picks a font."""
    data = path.read_bytes()
    for i in range(struct.unpack(">H", data[4:6])[0]):
        tag, _, start, _ = struct.unpack(">4sIII", data[12 + 16 * i : 28 + 16 * i])
        if tag != b"name":
            continue
        count, strings = struct.unpack(">HH", data[start + 2 : start + 6])
        for n in range(count):
            record = start + 6 + 12 * n
            platform, _, _, name_id, length, offset = struct.unpack(">6H", data[record : record + 12])
            if name_id == 1:
                raw = data[start + strings + offset : start + strings + offset + length]
                return raw.decode("latin-1" if platform == 1 else "utf-16-be")
    return None


@dataclass(frozen=True)
class MixStats:
    """What a first listen to the mix found, for the second loudnorm pass."""

    integrated: float
    true_peak: float
    range: float
    threshold: float
    offset: float


def parse_mix_stats(log: str) -> MixStats | None:
    """Reads loudnorm's JSON from FFmpeg's log. None for a silent mix, which can't be measured."""
    found = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", log)
    if not found:
        raise ValueError("no loudnorm measurement in the FFmpeg output")
    raw = json.loads(found[-1])
    keys = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    values = [float(raw[k]) for k in keys]
    return None if any(abs(v) == float("inf") for v in values) else MixStats(*values)


# Peak ceiling for the mix, in dBTP. AAC adds a little back, so it sits below the -1 dBTP that
# video sites and EBU R128 ask for.
TRUE_PEAK = -2.0


@dataclass
class Command:
    argv: list[str]
    total: float
    files: dict[Path, str] = field(default_factory=dict)  # helper files to write first
    listen: list[str] = field(default_factory=list)  # measures the mix, for the second pass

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
    mix: MixStats | None = None,
    silent: bool = False,
) -> Command:
    """The render command. With `mix` (what running `listen` measured) the loudness is set in one
    even step to the target; without it, loudnorm has to guess as it goes and lands less exactly.
    A `silent` mix is left alone: turning silence up gives no number at all, and the encoder stops."""
    W, H, fps = board.width, board.height, board.fps
    video_length = total(slots)
    inputs: list[str] = []
    graph: list[str] = []
    sound: list[str] = []  # the audio half of the graph, which the first pass runs alone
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
            idx = add_input("-ss", f"{s.start:.6f}", "-t", f"{min(clip_length, d):.6f}", "-i", str(s.path))
            steps, label = fitted(f"[{idx}:v]", f"c{i}")
            graph += steps
            # Hold the last frame if the voice-over runs longer than the clip.
            graph.append(
                f"{label}fps={fps},format=yuv420p,tpad=stop_mode=clone:stop_duration={d:.6f},"
                f"trim=duration={d:.6f},setpts=PTS-STARTPTS,{same}[s{i}]"
            )
            if s.keep_audio:
                sound.append(
                    f"[{idx}:a]atrim=duration={d:.6f},asetpts=PTS-STARTPTS,"
                    f"adelay={int(slot.start * 1000)}:all=1[ca{i}]"
                )
                voice_labels.append(f"[ca{i}]")
        elif isinstance(s, ImageScene):
            idx = add_input("-loop", "1", "-framerate", str(fps), "-t", f"{d:.6f}", "-i", str(s.path))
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
                f"{label}{zoom.lstrip(',') + ',' if zoom else ''}format=yuv420p,trim=duration={d:.6f},"
                f"setpts=PTS-STARTPTS,{same}[s{i}]"
            )
        elif isinstance(s, TitleScene):
            idx = add_input("-f", "lavfi", "-i", f"color=c={s.background}:s={W}x{H}:r={fps}:d={d:.6f}")
            # The text goes through a file, so quotes and colons in it need no escaping.
            text_file = workdir / f"title_{i}.txt"
            size, lines = title_layout(s.text, W, H)
            files[text_file] = "\n".join(lines)
            graph.append(
                f"[{idx}:v]drawtext=fontfile={escape_filter_value(str(font))}"
                f":textfile={escape_filter_value(str(text_file))}:fontcolor={s.color}:fontsize={size}"
                f":line_spacing={size // 4}:expansion=none:text_align=C:x=(w-text_w)/2:y=(h-text_h)/2"
                f",{same}[s{i}]"
            )

        if s.lower_third:
            # A caption low on the left that fades in, on a dark box so it reads on any picture.
            text_file = workdir / f"lower_third_{i}.txt"
            size = max(18, min(W, H) // 24)
            # Wrapped to stay inside the frame: 5% on the left, the box's own border, and a margin.
            per_line = max(8, int((W * 0.9 - size) / (CHAR_WIDTH * size)))
            files[text_file] = "\n".join(textwrap.wrap(" ".join(s.lower_third.split()), per_line))
            graph.append(
                f"[s{i}]drawtext=fontfile={escape_filter_value(str(font))}"
                f":textfile={escape_filter_value(str(text_file))}:expansion=none:fontcolor=white:fontsize={size}"
                f":line_spacing={size // 5}:box=1:boxcolor=black@0.6:boxborderw={size // 2}"
                f":x=w*0.05:y=h*0.68-text_h"
                f":alpha='if(lt(t,0.4),t/0.4,1)'[v{i}]"
            )
        else:
            graph.append(f"[s{i}]null[v{i}]")

        if s.voiceover:
            idx = add_input("-i", str(s.voiceover))
            sound.append(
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
                f"{joined}[v{slot.index}]xfade=transition={t.type}:duration={t.duration:.6f}"
                f":offset={slot.start:.6f}[j{slot.index}]"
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
            family = font_family(font) if font != DEFAULT_FONT else None
            graph.append(
                f"[vcat]subtitles=filename={escape_filter_value(str(subs_file))}"
                + (f":fontsdir={escape_filter_value(str(font.parent))}" if family else "")
                + f":force_style='{f'FontName={family},' if family else ''}Fontsize={subtitle_size(W, H)}"
                f",Outline=1.2,Shadow=0'[vsub]"
            )
            video_out = "[vsub]"

    # Voice track: every voice-over and kept clip sound, at their scene's start time.
    if voice_labels:
        sound.append(
            f"{''.join(voice_labels)}amix=inputs={len(voice_labels)}:normalize=0:duration=longest,"
            f"apad=whole_dur={video_length:.6f}[voice]"
        )
    else:
        idx = add_input("-f", "lavfi", "-t", f"{video_length:.6f}", "-i", "anullsrc=r=48000:cl=stereo")
        sound.append(f"[{idx}:a]anull[voice]")

    if board.music:
        idx = add_input("-stream_loop", "-1", "-i", str(board.music.path))
        sound.append(
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={video_length:.6f},"
            f"volume={board.music.volume}[music]"
        )
        if board.music.duck and voice_labels:
            sound.append("[voice]asplit=2[voice_mix][voice_key]")
            sound.append(
                "[music][voice_key]sidechaincompress=threshold=0.03:ratio=10:attack=20:release=500[ducked]"
            )
            sound.append("[voice_mix][ducked]amix=inputs=2:normalize=0:duration=first[mixed]")
        else:
            sound.append("[voice][music]amix=inputs=2:normalize=0:duration=first[mixed]")
        mixed = "[mixed]"
    else:
        mixed = "[voice]"
    target = f"loudnorm=I={board.loudness}:TP={TRUE_PEAK}:LRA=11"
    listen = [
        ffmpeg, "-hide_banner", "-nostats", *inputs,
        "-filter_complex", ";".join([*sound, f"{mixed}{target}:print_format=json[heard]"]),
        "-map", "[heard]", "-t", f"{video_length:.6f}", "-f", "null", "-",
    ]  # fmt: skip
    if mix:
        target += (
            f":measured_I={mix.integrated}:measured_TP={mix.true_peak}:measured_LRA={mix.range}"
            f":measured_thresh={mix.threshold}:offset={mix.offset}:linear=true"
        )
    if silent or not (voice_labels or board.music):
        target = "anull"
    sound.append(f"{mixed}{target},aresample=48000[aout]")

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
        sub_args = ["-c:s", "mov_text", "-metadata:s:s:0", f"language={board.subtitle_language}"]

    argv = [
        ffmpeg, "-hide_banner", "-y", *inputs,
        "-filter_complex", ";".join([*graph, *sound]),
        *maps,
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "192k", *sub_args,
        "-t", f"{video_length:.6f}", "-movflags", "+faststart",
        str(output),
    ]  # fmt: skip
    return Command(argv=argv, total=video_length, files=files, listen=listen)


# Linux takes at most 128 KB in one argument, which a few hundred scenes go past.
LONGEST_ARGUMENT = 100_000


def through_file(argv: list[str], path: Path, major_version: int) -> list[str]:
    """The same command with a very long filter graph moved to a file. FFmpeg 7 changed how."""
    at = argv.index("-filter_complex")
    if len(argv[at + 1].encode()) <= LONGEST_ARGUMENT:
        return argv
    path.write_text(argv[at + 1], encoding="utf-8")
    option = "-/filter_complex" if major_version >= 7 else "-filter_complex_script"
    return [*argv[:at], option, str(path), *argv[at + 2 :]]
