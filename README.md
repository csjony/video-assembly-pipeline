# video-assembly-pipeline

Builds a finished video from a JSON storyboard with **FFmpeg**: video clips, still images with a slow zoom, title cards, voice-over, background music that dips under the voice, subtitles and loudness normalisation, in one FFmpeg run.

> Portfolio project, built with AI-assisted engineering.

**[Watch a video it rendered](https://csjony.github.io/video-assembly-pipeline/)**: CI makes the source media with FFmpeg and espeak-ng (`demo/make_media.sh`), renders `demo/storyboard.json`, and publishes the video with the exact FFmpeg command it ran.

## What it shows

- **One filter graph.** The storyboard becomes a single `filter_complex`: every scene is scaled and padded to the output size, given a steady frame rate and concatenated; audio is placed with `adelay`, mixed with `amix`, and the music is ducked with `sidechaincompress` keyed by the voice track. One encode, no intermediate files.
- **Timing that follows the voice.** A scene lasts as long as its clip or image, or its voice-over if that's longer (clips hold their last frame). Subtitle cues come from the same timeline, so they always line up.
- **Broadcast-style audio.** The final mix goes through `loudnorm` (EBU R128) to a target loudness, -16 LUFS by default.
- **Subtitles two ways.** Soft (`mov_text`, the viewer can turn them off) or burned in with libass.
- **Safe by construction.** Storyboards are validated with pydantic before anything runs (types, ranges, even dimensions for H.264, unknown keys rejected). FFmpeg runs from an argument list, never a shell string; title text is passed through a file so quotes and colons can't break the filter graph; paths are escaped for filter options.
- **Tested on real renders.** Tests generate test media with FFmpeg, render small videos, and check duration and streams with `ffprobe`. CI installs FFmpeg and runs them all, with Ruff and strict mypy.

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

Scene types: `clip` (with `start`, `end`, `keep_audio`), `image` (with `duration`, `zoom`) and `title` (with `text`, `background`, `color`). Any scene can have a `voiceover` and a `subtitle`. Top level: `width`, `height`, `fps`, `music`, `burn_subtitles`, `loudness`. Media paths are relative to the storyboard file. A full example is in `examples/storyboard.json`.

## Use it

Needs Python 3.12+ and FFmpeg (with libx264, libass and libfreetype, as in most distributions).

```bash
pip install git+https://github.com/csjony/video-assembly-pipeline
assemble examples/storyboard.json -o video.mp4
assemble examples/storyboard.json --dry-run      # print the FFmpeg command instead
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
