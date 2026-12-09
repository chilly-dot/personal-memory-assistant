"""Render restrained product-film interaction sounds with Python's standard library.

Usage: python synthesize_sfx.py timeline.json interaction-sfx.wav --gain 0.8
Input: {"duration": 73.4, "cues": [{"time": 2.0, "type": "click"}, ...]}
Optional cue fields: gain, duration, pan (-1 left, +1 right).
Whoosh peaks land on the cue time; click and impact attacks begin at that time.
No network requests, sampled effects, or music files are embedded in this script.
"""
from __future__ import annotations

import argparse
from array import array
import json
import math
from pathlib import Path
import random
import sys
import wave

SAMPLE_RATE = 48000


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def normalize_cues(value):
    """Accept an explicit cue list and legacy dictionaries of click times."""
    if isinstance(value, list):
        return [dict(c) for c in value if isinstance(c, dict)]
    result = []
    if isinstance(value, dict):
        for name, item in value.items():
            items = item if isinstance(item, list) else [item]
            for cue in items:
                if isinstance(cue, (int, float)):
                    result.append({"time": cue, "type": name if name in ("click", "whoosh", "impact") else "click"})
                elif isinstance(cue, dict):
                    copied = dict(cue)
                    copied.setdefault("time", copied.get("at", 0))
                    copied.setdefault("type", name if name in ("click", "whoosh", "impact") else "click")
                    result.append(copied)
    return sorted(result, key=lambda cue: float(cue.get("time", 0)))


def click(seconds: float, rng: random.Random):
    """A short tactile attack and a quiet, rounded switch body."""
    previous = 0.0
    for index in range(int(seconds * SAMPLE_RATE)):
        time = index / SAMPLE_RATE
        attack = min(1.0, time / 0.0008)
        noise = rng.uniform(-1, 1)
        high = noise - previous
        previous = noise
        tick = high * math.exp(-time / 0.0031) * 0.10
        body = math.sin(2 * math.pi * 1320 * time) * math.exp(-time / 0.013) * 0.105
        body += math.sin(2 * math.pi * 360 * time) * math.exp(-time / 0.018) * 0.065
        yield attack * (tick + body) * min(1.0, (seconds - time) / 0.012)


def whoosh(seconds: float, rng: random.Random):
    """A compact filtered air sweep; no sharp whistle or long reverberation."""
    low_fast = 0.0
    low_slow = 0.0
    count = int(seconds * SAMPLE_RATE)
    for index in range(count):
        position = index / max(1, count - 1)
        noise = rng.uniform(-1, 1)
        center = 340 + 2400 * position ** 1.25
        fast = 1 - math.exp(-2 * math.pi * center * 1.8 / SAMPLE_RATE)
        slow = 1 - math.exp(-2 * math.pi * center * 0.45 / SAMPLE_RATE)
        low_fast += fast * (noise - low_fast)
        low_slow += slow * (noise - low_slow)
        envelope = math.sin(math.pi * position) ** 2.1
        yield (low_fast - low_slow) * envelope * 0.22


def impact(seconds: float, rng: random.Random):
    """A soft low-frequency landing to support a major reveal."""
    phase = 0.0
    for index in range(int(seconds * SAMPLE_RATE)):
        time = index / SAMPLE_RATE
        frequency = 43 + 65 * math.exp(-time / 0.021)
        phase += 2 * math.pi * frequency / SAMPLE_RATE
        attack = min(1.0, time / 0.003)
        body = math.sin(phase) * math.exp(-time / 0.091) * 0.15
        air = rng.uniform(-1, 1) * math.exp(-time / 0.004) * 0.04
        tail = min(1.0, (seconds - time) / 0.03)
        yield attack * tail * (body + air)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--gain", type=float, default=0.8)
    args = parser.parse_args()
    timeline = json.loads(args.timeline.read_text(encoding="utf-8-sig"))
    seconds = float(timeline["duration"])
    if not 0 < seconds <= 600:
        raise ValueError("duration must be between 0 and 600 seconds")
    frames = round(seconds * SAMPLE_RATE)
    left, right = array("f", [0]) * frames, array("f", [0]) * frames
    defaults = {"click": 0.075, "whoosh": 0.44, "impact": 0.31}
    generators = {"click": click, "whoosh": whoosh, "impact": impact}
    cues = normalize_cues(timeline.get("cues", []))
    rendered = []
    for number, cue in enumerate(cues):
        kind = str(cue.get("type", "click"))
        if kind not in generators:
            raise ValueError(f"Unknown sound type: {kind}")
        at = float(cue.get("time", 0))
        duration = clamp(float(cue.get("duration", defaults[kind])), 0.018, 1.2)
        offset = duration / 2 if kind == "whoosh" else 0
        start = round((at - offset) * SAMPLE_RATE)
        pan = clamp(float(cue.get("pan", 0)), -1, 1)
        gain = clamp(float(cue.get("gain", 1)), 0, 3) * args.gain
        angle = (pan + 1) * math.pi / 4
        gains = (math.cos(angle) * gain, math.sin(angle) * gain)
        rng = random.Random(20261010 + number * 977 + sum(map(ord, kind)))
        for index, sample in enumerate(generators[kind](duration, rng)):
            target = start + index
            if 0 <= target < frames:
                left[target] += sample * gains[0]
                right[target] += sample * gains[1]
        rendered.append({"time": round(at, 4), "type": kind, "duration": duration, "pan": pan})
    peak = max(max(map(abs, left), default=0), max(map(abs, right), default=0))
    ceiling_gain = 0.8 / peak if peak > 0.8 else 1.0
    pcm = array("h", [0]) * (frames * 2)
    for index, (l_value, r_value) in enumerate(zip(left, right)):
        pcm[index * 2] = round(clamp(l_value * ceiling_gain, -1, 1) * 32767)
        pcm[index * 2 + 1] = round(clamp(r_value * ceiling_gain, -1, 1) * 32767)
    if sys.byteorder != "little":
        pcm.byteswap()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(args.output), "wb") as output:
        output.setnchannels(2)
        output.setsampwidth(2)
        output.setframerate(SAMPLE_RATE)
        output.writeframes(pcm.tobytes())
    print(json.dumps({"output": str(args.output), "duration": seconds, "sample_rate": SAMPLE_RATE,
                      "channels": 2, "peak_dbfs": round(20 * math.log10(max(peak * ceiling_gain, 1e-9)), 2),
                      "cue_count": len(rendered), "cues": rendered}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
