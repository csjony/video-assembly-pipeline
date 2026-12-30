"""Speaks each scene's subtitle into the voice-over file it names.

Uses Piper with a public-domain voice if it's installed (pip install piper-tts), else espeak-ng.
Usage: python demo/voice.py demo/storyboard.json [piper-voice.onnx]
"""

import json
import subprocess
import sys
from pathlib import Path

board = Path(sys.argv[1])
model = sys.argv[2] if len(sys.argv) > 2 else None
for scene in json.loads(board.read_text())["scenes"]:
    if not scene.get("voiceover"):
        continue
    out = str(board.parent / scene["voiceover"])
    say = (
        [sys.executable, "-m", "piper", "-m", model, "-f", out, "--sentence-silence", "0.35"]
        if model
        else ["espeak-ng", "-v", "en-gb", "-s", "145", "-w", out, "--stdin"]
    )
    subprocess.run(say, input=scene["subtitle"], text=True, check=True)  # noqa: S603
