"""Opt-in release acceptance probe using the actual application thumbnail code."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

from PySide6 import QtCore, QtGui

from app import constants
from app.services.system_utils import external_process_environment
from app.services.video_thumbnails import load_or_create_video_thumbnail, resolve_ffmpeg_path


def check_packaged_previews(fixtures: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    resolution = resolve_ffmpeg_path()
    if resolution.path is None:
        raise RuntimeError("Video acceptance probe has no FFmpeg")
    executable = Path(resolution.path).resolve()
    if getattr(sys, "frozen", False):
        if not executable.is_relative_to(Path(sys._MEIPASS).resolve()):
            raise RuntimeError("Frozen EXE selected an external FFmpeg")
    ffprobe = executable.with_name("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
    process = subprocess.run(
        [str(ffprobe), "-version"],
        capture_output=True,
        timeout=12,
        env=external_process_environment(str(ffprobe)),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if process.returncode:
        raise RuntimeError("Bundled FFprobe failed to start")
    manifest = json.loads((fixtures / "manifest.json").read_text(encoding="utf-8"))
    cases = manifest["cases"]
    required = {"h264", "hevc", "hevc-10bit", "vp9", "av1", "av1-10bit"}
    if len(cases) != 6 or {case["name"] for case in cases} != required:
        raise ValueError("Incomplete video acceptance fixtures")
    sheet = QtGui.QImage(840, 620, QtGui.QImage.Format.Format_RGB32)
    sheet.fill(QtGui.QColor("#35353b"))
    painter = QtGui.QPainter(sheet)
    painter.setPen(QtGui.QColor("white"))
    results = []
    try:
        for index, case in enumerate(cases):
            source = fixtures / case["file"]
            if hashlib.sha256(source.read_bytes()).hexdigest() != case["sha256"]:
                raise ValueError("Video fixture changed: " + case["name"])
            image = load_or_create_video_thumbnail(
                str(source),
                256,
                constants.IMAGE_PREVIEW_MODE_FIT,
                output / "cache",
                manual_ffmpeg_path=str(executable),
            )
            if image is None or image.isNull() or image.size() != QtCore.QSize(256, 256):
                raise RuntimeError("Frozen video preview failed: " + case["name"])
            image_path = output / (case["name"] + ".png")
            if not image.save(str(image_path)):
                raise RuntimeError("Cannot save acceptance preview")
            x, y = (index % 3) * 280, (index // 3) * 310
            painter.drawPixmap(x + 12, y + 24, image)
            painter.drawText(x + 12, y + 20, case["name"])
            results.append({"name": case["name"], "passed": True, "thumbnail": str(image_path)})
    finally:
        painter.end()
    screenshot = output / "video-previews.png"
    if not sheet.save(str(screenshot)):
        raise RuntimeError("Cannot save acceptance preview sheet")
    return {
        "passed": True,
        "source": resolution.source,
        "ffmpeg": str(executable),
        "ffmpeg_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "ffprobe_sha256": hashlib.sha256(ffprobe.read_bytes()).hexdigest(),
        "cases": results,
        "screenshot": str(screenshot),
    }
