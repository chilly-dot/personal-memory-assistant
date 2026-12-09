"""Decode the entire delivered video and compare requested properties using FFmpeg.

No ffprobe dependency. Metadata is parsed from FFmpeg's diagnostic stream; visual
review and actual browser playback are separate checks, not certified by this script.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess


def run(command):
    value = subprocess.run(command, capture_output=True)
    return value.returncode, value.stdout.decode("utf-8", errors="replace"), value.stderr.decode("utf-8", errors="replace")


def inspect(movie, ffmpeg):
    code, progress, diagnostics = run([
        ffmpeg, "-nostdin", "-v", "info", "-xerror", "-i", str(movie),
        "-map", "0:v:0", "-map", "0:a:0?", "-progress", "pipe:1", "-nostats", "-f", "null", "-",
    ])
    if code:
        return {"decode_ok": False, "errors": [diagnostics[-5000:]]}
    video = next((line for line in diagnostics.splitlines() if "Stream #0:" in line and "Video:" in line), "")
    audio = next((line for line in diagnostics.splitlines() if "Stream #0:" in line and "Audio:" in line), "")
    dimensions = re.search(r"(?:,|\s)(\d{2,5})x(\d{2,5})(?:[,\s\[])", video)
    fps = re.search(r"([\d.]+) fps", video)
    frames = re.findall(r"^frame=(\d+)\s*$", progress, re.M)
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", diagnostics)
    codec = re.search(r"Video:\s*([^,\s]+)", video)
    report = {
        "decode_ok": True,
        "width": int(dimensions[1]) if dimensions else None,
        "height": int(dimensions[2]) if dimensions else None,
        "fps": float(fps[1]) if fps else None,
        "frames": int(frames[-1]) if frames else None,
        "duration": int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3]) if duration else None,
        "video_codec": codec[1] if codec else None,
        "video_stream": video.strip(), "audio_stream": audio.strip() or None,
        "errors": [],
    }
    if audio:
        audio_code, _, log = run([ffmpeg, "-nostdin", "-v", "info", "-xerror", "-i", str(movie),
                                 "-map", "0:a:0", "-vn", "-af", "volumedetect", "-f", "null", "-"])
        if audio_code:
            report["errors"].append(log[-3000:])
        for metric in ("mean_volume", "max_volume"):
            found = re.search(metric + r":\s*(-?[\d.]+|inf|-inf) dB", log)
            report[metric + "_db"] = found[1] if found else None
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    parser.add_argument("--ffmpeg", default=os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--fps", type=float)
    parser.add_argument("--frames", type=int)
    parser.add_argument("--duration", type=float)
    parser.add_argument("--require-audio", action="store_true")
    args = parser.parse_args()
    if not args.ffmpeg or not args.movie.is_file():
        parser.error("An existing movie and --ffmpeg (or FFMPEG_BIN) are required")
    for key in ("width", "height", "fps", "frames", "duration"):
        expected = getattr(args, key)
        if expected is not None and (not math.isfinite(expected) or expected <= 0):
            parser.error(f"--{key} must be positive and finite")
    report = inspect(args.movie, args.ffmpeg)
    report["movie"] = str(args.movie.resolve())
    report["expected"] = {key: getattr(args, key) for key in ("width", "height", "fps", "frames", "duration")}
    for key, expected in report["expected"].items():
        if expected is None:
            continue
        actual = report.get(key)
        tolerance = .15 if key == "duration" else .02 if key == "fps" else 0
        if actual is None or abs(actual - expected) > tolerance:
            report["errors"].append(f"{key}: expected {expected}, decoded {actual}")
    if args.require_audio and not report.get("audio_stream"):
        report["errors"].append("Required audio stream is absent")
    report["pass"] = report["decode_ok"] and not report["errors"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
