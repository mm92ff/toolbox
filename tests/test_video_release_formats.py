from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil

import pytest

from app import constants
from app.services import video_thumbnails


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("video_format_gate", ROOT / "scripts/check-video-formats.py")
assert SPEC and SPEC.loader
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)


def test_real_codec_fixtures_decode_and_produce_valid_images() -> None:
    ffmpeg = os.environ.get("TOOLBOX_TEST_FFMPEG") or shutil.which("ffmpeg")
    ffprobe = os.environ.get("TOOLBOX_TEST_FFPROBE") or shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Host FFmpeg unavailable; packaged binaries are mandatory in the release gate")
    results = GATE.check_formats(Path(ffmpeg), Path(ffprobe))
    assert {item["name"] for item in results} == set(GATE.REQUIRED_CASES)
    assert all(item["passed"] for item in results)


def test_format_gate_rejects_a_missing_codec_case(tmp_path: Path) -> None:
    manifest = json.loads((GATE.FIXTURES / "manifest.json").read_text())
    manifest["cases"] = [case for case in manifest["cases"] if case["name"] != "av1"]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="all six required"):
        GATE.check_formats(Path("unused-ffmpeg"), Path("unused-ffprobe"), tmp_path)


def test_format_gate_rejects_corrupted_fixture_before_running_tools(tmp_path: Path) -> None:
    manifest = json.loads((GATE.FIXTURES / "manifest.json").read_text())
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / manifest["cases"][0]["file"]).write_bytes(b"corrupt video")
    with pytest.raises(ValueError, match="checksum mismatch"):
        GATE.check_formats(Path("unused-ffmpeg"), Path("unused-ffprobe"), tmp_path)


def test_format_gate_rejects_an_av1_case_replaced_with_another_codec(tmp_path: Path) -> None:
    manifest = json.loads((GATE.FIXTURES / "manifest.json").read_text())
    av1 = next(case for case in manifest["cases"] if case["name"] == "av1")
    av1["codec_name"] = "h264"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Incorrect required codec"):
        GATE.check_formats(Path("unused-ffmpeg"), Path("unused-ffprobe"), tmp_path)


def test_format_gate_rejects_empty_or_truncated_png_output() -> None:
    for data in (b"", b"\x89PNG\r\n\x1a\n", b"not an image"):
        with pytest.raises(ValueError):
            GATE.png_dimensions(data)


def test_appimage_decoder_wins_over_downloaded_build_and_ignores_legacy_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APPDIR", str(tmp_path / "AppDir"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    binary = "ffmpeg.exe" if video_thumbnails.os.name == "nt" else "ffmpeg"
    bundled = tmp_path / "AppDir/usr/bin" / binary
    downloaded = tmp_path / "data/toolbox/ffmpeg" / constants.FFMPEG_INTERNAL_BUILD_ID / binary
    legacy = tmp_path / "data/toolbox/ffmpeg/7.0.2" / binary
    for path in (bundled, downloaded, legacy):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    candidates = video_thumbnails._bundled_ffmpeg_candidates()
    assert candidates.index(bundled) < candidates.index(downloaded)
    assert legacy not in candidates
