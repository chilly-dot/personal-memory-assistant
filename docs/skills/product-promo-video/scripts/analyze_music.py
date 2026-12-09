"""Detect candidate musical transients in a selected segment (NumPy + FFmpeg).

Outputs times relative to segment start. This does not estimate BPM or confirm beats.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess

import numpy as np


def analyze(audio: Path, start: float, duration: float, ffmpeg: str):
    if not audio.is_file():
        raise ValueError(f"Audio file not found: {audio}")
    if not math.isfinite(start) or start < 0 or not math.isfinite(duration) or not 0.1 <= duration <= 600:
        raise ValueError("start must be nonnegative; duration must be 0.1–600 seconds")
    sample_rate, size, hop = 22050, 1024, 256
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-v", "error", "-ss", str(start), "-i", str(audio),
         "-t", str(duration), "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "pipe:1"],
        capture_output=True, timeout=max(30, duration),
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
    samples = np.frombuffer(result.stdout, dtype="<f4")
    actual_duration = len(samples) / sample_rate
    if actual_duration < duration - 0.05:
        raise ValueError(f"Requested segment exceeds available audio: {actual_duration:.3f}s decoded")
    samples = np.pad(samples, (size // 2, size // 2))
    windows = np.lib.stride_tricks.sliding_window_view(samples, size)[::hop]
    frequencies = np.fft.rfftfreq(size, 1 / sample_rate)
    bass_mask = (frequencies >= 40) & (frequencies <= 240)
    wide_mask = (frequencies >= 40) & (frequencies <= 5000)
    previous = np.zeros(size // 2 + 1)
    chunks = []
    for offset in range(0, len(windows), 512):
        magnitude = np.abs(np.fft.rfft(windows[offset:offset + 512] * np.hanning(size), axis=1))
        delta = np.maximum(np.diff(magnitude, axis=0, prepend=previous[None, :]), 0)
        chunks.append(delta[:, bass_mask].sum(axis=1) + .15 * delta[:, wide_mask].sum(axis=1))
        previous = magnitude[-1]
    score = np.concatenate(chunks)
    score /= max(float(score.max()), 1e-9)
    threshold = max(.12, float(np.median(score)) + 2 * float(np.median(np.abs(score - np.median(score)))))
    candidates = np.flatnonzero((score[1:-1] > score[:-2]) & (score[1:-1] >= score[2:]) & (score[1:-1] >= threshold)) + 1
    # Pick the strongest local peak, suppressing neighboring peaks within 180 ms.
    selected = []
    for index in sorted(candidates, key=lambda n: float(score[n]), reverse=True):
        at = index * hop / sample_rate
        if at >= duration:
            continue
        if all(abs(at - other * hop / sample_rate) >= .18 for other in selected):
            selected.append(int(index))
    selected.sort()
    return {
        "audio_name": audio.name, "music_start": start, "duration": duration,
        "decoded_duration": round(actual_duration, 4), "sample_rate": sample_rate,
        "time_reference": "relative_to_selected_segment_start", "bpm": None,
        "candidate_onsets": [round(index * hop / sample_rate, 4) for index in selected],
        "strengths": [round(float(score[index]), 4) for index in selected],
        "note": "Candidate transients only; listen to confirm beat and phrase boundaries.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ffmpeg", default=os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg"))
    args = parser.parse_args()
    if not args.ffmpeg:
        parser.error("Pass --ffmpeg or set FFMPEG_BIN")
    report = analyze(args.audio, args.start, args.duration, args.ffmpeg)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
