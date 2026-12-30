"""Writes the demo film's music: a slow chord loop with a plucked line. Needs numpy and FFmpeg.

Usage: python demo/draw/music.py demo/media/music.mp3
"""

import subprocess
import sys

import numpy as np

RATE, BEAT = 44100, 60 / 84
CHORDS = [(50, 57, 62, 65, 69), (46, 53, 62, 65, 70), (53, 57, 60, 65, 72), (48, 55, 60, 64, 67)]
rng = np.random.default_rng(3)


def hz(note: float) -> float:
    return 440 * 2 ** ((note - 69) / 12)


def add(track: np.ndarray, sound: np.ndarray, at: float) -> None:
    """Adds a sound at a time; what runs past the end wraps round, so the loop has no seam."""
    start = int(at * RATE)
    index = (start + np.arange(len(sound))) % len(track)
    np.add.at(track, index, sound)


def pad(note: float, seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    tone = sum(np.sin(2 * np.pi * hz(note + cents) * t) for cents in (-0.05, 0.04))
    tone += 0.3 * np.sin(4 * np.pi * hz(note) * t)
    return tone * np.minimum(1, t / 0.9) * np.minimum(1, (seconds - t) / 1.2)


def pluck(note: float) -> np.ndarray:
    t = np.arange(int(1.6 * RATE)) / RATE
    tone = sum(np.sin(2 * np.pi * hz(note) * k * t) * np.exp(-t * (3 + 2.2 * k)) / k for k in (1, 2, 3))
    return tone * np.minimum(1, t / 0.004)


bar = 4 * BEAT
left, right = np.zeros(int(8 * bar * RATE)), np.zeros(int(8 * bar * RATE))
for b in range(8):
    chord = CHORDS[b % 4]
    for i, note in enumerate(chord):
        sound = pad(note, bar + 1.2) * 0.045
        add(left, sound * (1 - 0.12 * i), b * bar)
        add(right, sound * (0.5 + 0.12 * i), b * bar)
    for step, k in enumerate((0, 2, 3, 4, 3, 2, 4, 3)):
        level = 0.085 * (1 if step % 2 == 0 else 0.7) * rng.uniform(0.85, 1.1)
        sound, at = pluck(chord[k] + 12) * level, b * bar + step * BEAT / 2
        for echo in range(3):
            add(left if (step + echo) % 2 else right, sound * 0.45**echo, at + echo * BEAT * 0.75)
            add(right if (step + echo) % 2 else left, sound * 0.35 * 0.45**echo, at + echo * BEAT * 0.75)

mix = np.stack([left, right], axis=1)
mix = (mix / np.abs(mix).max() * 0.7 * 32767).astype("<i2")
subprocess.run(  # noqa: S603
    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(RATE), "-ac", "2",  # noqa: S607
     "-i", "-", "-c:a", "libmp3lame", "-b:a", "160k", sys.argv[1]],
    input=mix.tobytes(), check=True,
)  # fmt: skip
