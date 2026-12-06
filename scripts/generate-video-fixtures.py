#!/usr/bin/env python3
"""Regenerate our small, synthetic codec fixtures; never needed during a release build."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cases = [
        ("h264", "mp4", "libx264", "h264", "yuv420p", ["-preset", "ultrafast", "-crf", "24"]),
        ("hevc", "mp4", "libx265", "hevc", "yuv420p", ["-preset", "ultrafast", "-x265-params", "pools=1:frame-threads=1:log-level=error"]),
        ("hevc-10bit", "mp4", "libx265", "hevc", "yuv420p10le", ["-preset", "ultrafast", "-x265-params", "pools=1:frame-threads=1:log-level=error"]),
        ("vp9", "webm", "libvpx-vp9", "vp9", "yuv420p", ["-deadline", "realtime", "-cpu-used", "8"]),
        ("av1", "mkv", "libaom-av1", "av1", "yuv420p", ["-cpu-used", "8", "-crf", "35"]),
        ("av1-10bit", "mkv", "libaom-av1", "av1", "yuv420p10le", ["-cpu-used", "8", "-crf", "35"]),
    ]
    manifest = {"generator": subprocess.check_output([args.ffmpeg, "-version"], text=True).splitlines()[0], "cases": []}
    for name, extension, encoder, codec, pixel_format, options in cases:
        filename = f"{name}.{extension}"
        target = args.output / filename
        command = [
            args.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
            "testsrc2=size=160x90:rate=10", "-t", "2.4", "-an", "-c:v", encoder,
            "-threads", "2", *options, "-pix_fmt", pixel_format, "-fflags", "+bitexact",
            "-map_metadata", "-1", str(target),
        ]
        subprocess.run(command, check=True, timeout=120)
        manifest["cases"].append({
            "name": name, "file": filename, "codec_name": codec, "pix_fmt": pixel_format,
            "width": 160, "height": 90, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "generation_command": command,
        })
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
