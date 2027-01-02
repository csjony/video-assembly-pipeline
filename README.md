<div align="center">

# Video assembly pipeline

**A JSON storyboard in, a finished video out: clips, stills, transitions, captions, voice-over with ducked music, subtitles, chapters and broadcast loudness, in one FFmpeg run.**

<p><a href="https://csjony.github.io/video-assembly-pipeline/"><img alt="Watch what CI rendered" src="https://img.shields.io/badge/Watch%20what%20CI%20rendered-with%20its%20timeline-1e293b?style=for-the-badge"></a></p>

<p><a href="https://github.com/csjony/video-assembly-pipeline/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/csjony/video-assembly-pipeline/actions/workflows/ci.yml/badge.svg"></a>
<a href="https://github.com/csjony/video-assembly-pipeline/actions/workflows/pages.yml"><img alt="Demo site build" src="https://github.com/csjony/video-assembly-pipeline/actions/workflows/pages.yml/badge.svg"></a><br>
<img alt="Python 3.12" src="https://img.shields.io/badge/Python%203.12-3776AB?style=flat-square&logo=python&logoColor=white">
<img alt="FFmpeg" src="https://img.shields.io/badge/FFmpeg-007808?style=flat-square&logo=ffmpeg&logoColor=white">
<img alt="pydantic" src="https://img.shields.io/badge/pydantic-E92063?style=flat-square&logo=pydantic&logoColor=white">
<img alt="pytest" src="https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white">
<img alt="mypy strict" src="https://img.shields.io/badge/mypy%20strict-2A6DB2?style=flat-square">
<img alt="license MIT" src="https://img.shields.io/badge/license%20MIT-64748b?style=flat-square"></p>

</div>

> Portfolio project, built with AI-assisted engineering.

![The short film about a lighthouse that CI rendered from the sample storyboard](docs/walkthrough.gif)

Above: the wide cut CI rendered from the sample storyboard; the same file also gives a vertical one. CI makes its own source media, renders the storyboard twice and measures the result; the demo page plays it with the tool's own timeline report.

## For reviewers

**What it shows, in 30 seconds**

- FFmpeg filter graphs built in code: fitting every scene to one shape, xfade transitions, lower thirds, burned-in subtitles and chapter metadata.
- Audio done properly: music ducked under the voice with a sidechain compressor and loudness normalised to a target with EBU R128.
- A validated input format (pydantic) and a timeline counted in whole frames before anything renders, so the voice stays with the picture however many scenes there are.
- Tests that render real videos, then look at the pixels, the streams and the loudness; mypy in strict mode.

**Code worth reading**

| File | Why |
| --- | --- |
| [`src/video_assembly/ffmpeg.py`](src/video_assembly/ffmpeg.py) | Building the filter graph: joins, transitions, captions, mixing |
| [`src/video_assembly/timeline.py`](src/video_assembly/timeline.py) | Scene timings with overlapping transitions, and chapters |
| [`src/video_assembly/storyboard.py`](src/video_assembly/storyboard.py) | The storyboard format and its validation |
| [`src/video_assembly/measure.py`](src/video_assembly/measure.py) | Reading loudness and true peak from FFmpeg's meter |
| [`tests/test_render.py`](tests/test_render.py) | Tests that render and measure real output |

## What it shows

- **One filter graph.** The storyboard becomes a single `filter_complex`: every scene is fitted to the output size, given a steady frame rate and joined with a cut or an `xfade` transition; audio is placed with `adelay`, mixed with `amix`, and the music is ducked with `sidechaincompress` keyed by the voice track. One encode, no intermediate files; a quick audio-only pass before it measures the loudness.
- **Transitions that keep the timing right.** A transition overlaps two scenes, so every later scene, voice-over and subtitle moves earlier by its length; it's capped at a third of either scene. Scene lengths are rounded up to whole frames first: left uncounted, those odd moments would put the picture seconds behind the voice in a long film.
- **Any shape.** `--size 1080x1920` makes a vertical cut from the same storyboard; `fit` pads with bars, crops to fill, or fills with a blurred copy of the picture. Title text wraps and subtitles resize to fit the frame.
- **Chapters and captions.** Scenes can start a chapter (written into the file, and as a list for a YouTube description with `--chapters`) and carry a lower-third caption that wraps to the frame and fades in. The tool says so when YouTube would ignore the list (fewer than three chapters, or one under ten seconds).
- **Checked after rendering.** `--report` writes the timeline and the loudness FFmpeg's EBU R128 meter measured in the finished file.
- **Timing that follows the voice.** A scene lasts as long as its clip or image, or its voice-over if that's longer (clips hold their last frame). A long subtitle is split at its sentences, and each piece stays up for its share of the voice-over.
- **Loudness that lands where you ask.** It listens to the mix first, then sets it in one even step to the target (EBU R128, -16 LUFS by default), with peaks held below the -1 dBTP that video sites ask for.
- **Subtitles two ways.** Soft (`mov_text`, the viewer can turn them off) or burned in with libass.
- **Safe by construction.** Storyboards are validated with pydantic before anything runs (types, ranges, even dimensions for H.264, unknown keys rejected). FFmpeg runs from an argument list, never a shell string; titles and captions are passed through files and shown as written, so quotes, colons and `%` are safe; paths are escaped for filter options. Mistakes are named before anything renders: a missing file, a clip shorter than asked, a voice-over with no sound in it. The video is written beside its final name and moved there when it's whole, so a failed render never replaces a good one.
- **Tested on real renders.** Tests generate test media with FFmpeg, render small videos, and check what came out. CI installs FFmpeg and runs them all, with Ruff and strict mypy.

## Storyboard

```json
{
  "width": 1920, "height": 1080, "fps": 30,
  "music": { "path": "media/music.mp3", "volume": 0.25, "duck": true },
  "scenes": [
    { "type": "title", "text": "Three tips for a tidy garden shed", "duration": 3 },
    { "type": "clip", "path": "media/shed.mp4", "start": 4, "end": 12,
      "voiceover": "media/vo-01.wav", "subtitle": "Start by clearing everything out." },
    { "type": "image", "path": "media/pegboard.jpg", "duration": 5, "zoom": 1.15,
      "voiceover": "media/vo-02.wav" }
  ]
}
```

Scene types: `clip` (with `start`, `end`, `keep_audio`), `image` (with `duration`, `zoom`) and `title` (with `text`, `background`, `color`). Any scene can have a `voiceover`, a `subtitle`, a `lower_third`, a `chapter` and a `transition` (`type` such as `fade`, `wipeleft`, `slideup` or `fadeblack`, and `duration`). Top level: `width`, `height`, `fps`, `fit`, `transition` (the default between scenes), `music`, `burn_subtitles`, `subtitle_language` (three letters, `eng` by default), `loudness`. Media paths are relative to the storyboard file. A full example is in `examples/storyboard.json`.

## Use it

Needs Python 3.12+ and FFmpeg 6.1 or newer (with libx264, libass and libfreetype, as in most distributions).

```bash
pip install git+https://github.com/csjony/video-assembly-pipeline
assemble examples/storyboard.json -o video.mp4
assemble examples/storyboard.json --dry-run --workdir work   # print the FFmpeg command, and keep the files it reads
assemble examples/storyboard.json -o short.mp4 --size 1080x1920 --fit blur   # a vertical cut
assemble examples/storyboard.json -o video.mp4 --chapters chapters.txt --report report.json
```

## Develop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest && ruff check . && mypy src
```

## Layout

```
src/video_assembly/storyboard.py   the storyboard format and validation
src/video_assembly/timeline.py     scene timing and SRT subtitles
src/video_assembly/ffmpeg.py       builds the FFmpeg command and filter graph
src/video_assembly/probe.py        durations and streams with ffprobe
src/video_assembly/cli.py          the assemble command
```
