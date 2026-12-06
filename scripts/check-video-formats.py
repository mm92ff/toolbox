#!/usr/bin/env python3
"""Release gate: decode fixed video fixtures using the supplied FFmpeg payload."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "video"
REQUIRED_CASES = {
    "h264": ("h264", "yuv420p"),
    "hevc": ("hevc", "yuv420p"),
    "hevc-10bit": ("hevc", "yuv420p10le"),
    "vp9": ("vp9", "yuv420p"),
    "av1": ("av1", "yuv420p"),
    "av1-10bit": ("av1", "yuv420p10le"),
}


def run(command: list[str]) -> bytes:
    result = subprocess.run(
        command, capture_output=True, timeout=12, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace")[-2000:])
    return result.stdout


def png_dimensions(data: bytes) -> tuple[int, int]:
    """Reject truncated/corrupt PNG output, including corrupt compressed image data."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Output is not a PNG")
    offset = 8
    dimensions = None
    compressed = bytearray()
    ended = False
    while offset + 12 <= len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        tag = data[offset + 4:offset + 8]
        payload = data[offset + 8:offset + 8 + length]
        if offset + 12 + length > len(data):
            raise ValueError("Truncated PNG chunk")
        crc = struct.unpack_from(">I", data, offset + 8 + length)[0]
        if zlib.crc32(tag + payload) & 0xFFFFFFFF != crc:
            raise ValueError("Invalid PNG checksum")
        if tag == b"IHDR":
            dimensions = struct.unpack_from(">II", payload)
        elif tag == b"IDAT":
            compressed.extend(payload)
        elif tag == b"IEND":
            ended = True
            break
        offset += length + 12
    if not ended or dimensions is None or not compressed or not zlib.decompress(compressed):
        raise ValueError("Incomplete PNG image")
    return dimensions


def check_formats(ffmpeg: Path, ffprobe: Path, fixtures: Path = FIXTURES) -> list[dict]:
    manifest = json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))
    cases = manifest["cases"]
    if len(cases) != len(REQUIRED_CASES) or {case["name"] for case in cases} != set(REQUIRED_CASES):
        raise ValueError("Video fixture manifest must contain all six required codec cases")
    for case in cases:
        if (case["codec_name"], case["pix_fmt"]) != REQUIRED_CASES[case["name"]]:
            raise ValueError(f"Incorrect required codec/bit depth: {case['name']}")
    results = []
    with tempfile.TemporaryDirectory(prefix="toolbox-video-formats-") as tmp:
        for case in cases:
            source = fixtures / case["file"]
            if hashlib.sha256(source.read_bytes()).hexdigest() != case["sha256"]:
                raise ValueError(f"Video fixture checksum mismatch: {source.name}")
            metadata = json.loads(run([
                str(ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries",
                "stream=codec_name,pix_fmt,width,height", "-of", "json", str(source),
            ]))["streams"][0]
            expected = {key: case[key] for key in ("codec_name", "pix_fmt", "width", "height")}
            if metadata != expected:
                raise ValueError(f"Unexpected video fixture metadata: {case['name']}: {metadata}")
            frame = Path(tmp) / f"{case['name']}.png"
            # Same seek, PNG output and timeout as the application's preview extractor.
            try:
                run([
                    str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-ss", "1.000",
                    "-i", str(source), "-frames:v", "1", str(frame),
                ])
                dimensions = png_dimensions(frame.read_bytes())
                if dimensions != (case["width"], case["height"]):
                    raise ValueError(f"Unexpected PNG dimensions: {dimensions}")
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(f"Video preview failed for {case['name']}: {error}") from error
            results.append({"name": case["name"], "passed": True, **metadata})
            print(f"Video preview PASS: {case['name']}", flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", required=True, type=Path)
    parser.add_argument("--ffprobe", required=True, type=Path)
    parser.add_argument("--fixtures", type=Path, default=FIXTURES)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        results = check_formats(args.ffmpeg.resolve(), args.ffprobe.resolve(), args.fixtures)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"ERROR: {error}\n")
    if args.report:
        args.report.write_text(json.dumps({"passed": True, "cases": results}, indent=2) + "\n")


if __name__ == "__main__":
    main()
