"""Synthesize the call's cue sounds (original, generated here; no third-party samples).

Usage:
    uv run python scripts/voice_call_tones.py

Writes 16-bit mono 24 kHz WAV files to ``mobile/shared/voice-call-tones/``. Every cue uses the
same soft "glass" timbre (a sine with a quiet octave and a fifth, fast attack, exponential decay)
and the same pentatonic notes, so they sound like one family. Peaks stay at -14 dBFS: cues play
under the call audio and must never be harsh. The iOS, Android and web clients copy these files.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

RATE = 24_000
OUT = Path(__file__).resolve().parents[1] / "mobile" / "shared" / "voice-call-tones"
PEAK = 10 ** (-14 / 20)

# Pentatonic notes around A5 (Hz): soft and consonant in any order.
C6, D6, E6, G5, A5, E5, C5 = 1046.5, 1174.7, 1318.5, 784.0, 880.0, 659.3, 523.3


def _note(freq: float, start: float, length: float, decay: float, level: float = 1.0):
    def sample(t: float) -> float:
        dt = t - start
        if dt < 0 or dt > length:
            return 0.0
        attack = min(1.0, dt / 0.006)
        release = min(1.0, (length - dt) / 0.02)
        env = attack * release * math.exp(-dt / decay) * level
        tone = (
            math.sin(2 * math.pi * freq * dt)
            + 0.22 * math.sin(2 * math.pi * freq * 2 * dt)
            + 0.08 * math.sin(2 * math.pi * freq * 1.5 * dt)
        )
        return env * tone

    return sample


def _render(seconds: float, notes: list) -> list[float]:
    samples = [sum(n(i / RATE) for n in notes) for i in range(int(seconds * RATE))]
    top = max(abs(s) for s in samples) or 1.0
    return [s / top * PEAK for s in samples]


def _write(name: str, samples: list[float]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / f"{name}.wav"), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(b"".join(struct.pack("<h", int(s * 32767)) for s in samples))


CUES: dict[str, tuple[float, list]] = {
    # Loops while the call connects: a gentle two-note "purr", then quiet (3 s cycle).
    "dialing": (
        3.0,
        [
            _note(A5, 0.0, 0.9, 0.5, 0.7),
            _note(E6, 0.0, 0.9, 0.45, 0.35),
            _note(A5, 1.0, 0.9, 0.5, 0.7),
            _note(E6, 1.0, 0.9, 0.45, 0.35),
        ],
    ),
    # Rising: the Bot picked up.
    "connected": (0.5, [_note(E6, 0.0, 0.25, 0.12), _note(A5 * 2, 0.11, 0.38, 0.16)]),
    # Falling: the call ended normally.
    "ended": (
        0.55,
        [_note(A5 * 2, 0.0, 0.25, 0.12), _note(E6, 0.12, 0.25, 0.12), _note(A5, 0.24, 0.3, 0.16)],
    ),
    # One short low tick / one short high tick.
    "mute_on": (0.14, [_note(G5, 0.0, 0.12, 0.05)]),
    "mute_off": (0.14, [_note(D6, 0.0, 0.12, 0.05)]),
    # The line dropped and we're trying again: two soft pulses on one note.
    "reconnecting": (0.5, [_note(E5, 0.0, 0.16, 0.07), _note(E5, 0.22, 0.16, 0.07)]),
    # Back: the "connected" figure, shorter and quieter.
    "reconnected": (0.35, [_note(E6, 0.0, 0.16, 0.08, 0.8), _note(A5 * 2, 0.08, 0.25, 0.1, 0.8)]),
    # Low credits / call about to hit its limit: three notes, gently down.
    "warning": (
        0.7,
        [_note(E6, 0.0, 0.2, 0.1), _note(D6, 0.16, 0.2, 0.1), _note(A5, 0.32, 0.35, 0.16)],
    ),
    # Fatal error or dropped for good: two low notes, down.
    "failed": (0.6, [_note(E5, 0.0, 0.25, 0.12), _note(C5, 0.2, 0.35, 0.16)]),
}


def main() -> None:
    for name, (seconds, notes) in CUES.items():
        _write(name, _render(seconds, notes))
        print(f"{name}.wav  {seconds:.2f}s")


if __name__ == "__main__":
    main()
