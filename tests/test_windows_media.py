from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import sys
import zipfile

import pytest

from app.services import video_preview_probe, video_thumbnails

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "toolbox_windows_media_test", ROOT / "scripts/windows_ffmpeg.py"
)
MEDIA = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MEDIA)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def test_license_gate_accepts_wrapped_lgpl_and_rejects_gpl_or_nonfree():
    report = "configuration: --disable-gpl --disable-nonfree\nGNU Lesser General Public\nLicense version 2.1"
    assert MEDIA.valid_license_report(report)
    assert not MEDIA.valid_license_report(report.replace("--disable-gpl", "--enable-gpl"))
    assert not MEDIA.valid_license_report(report.replace("--disable-nonfree", "--enable-nonfree"))
    assert not MEDIA.valid_license_report(report + "\nGNU General Public License")


@pytest.fixture
def media_fixture(tmp_path, monkeypatch):
    files = {
        "ffmpeg.exe": b"MZ-ffmpeg-fixture",
        "ffprobe.exe": b"MZ-ffprobe-fixture",
        "LICENSE.txt": b"license",
    }
    info = {
        "build_id": "test-media",
        "binaries": {name: sha(data) for name, data in files.items() if name.endswith(".exe")},
        "notices": {"LICENSE.txt": sha(files["LICENSE.txt"])},
    }
    monkeypatch.setattr(MEDIA, "profile", lambda: info)
    runtime_zip, source_name = MEDIA.archive_names()
    archive = tmp_path / runtime_zip
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, data in {**files, "FFMPEG-SOURCE.md": b"build instructions"}.items():
            bundle.writestr(name, data)
    source = tmp_path / source_name
    source.write_bytes(b"known corresponding source fixture")
    pins = tmp_path / "archives.sha256"
    pins.write_text(
        f"{sha(archive.read_bytes())}  {archive.name}\n{sha(source.read_bytes())}  {source.name}\n"
    )
    monkeypatch.setattr(MEDIA, "ARCHIVES", pins)
    return archive, source, pins


def test_verified_offline_runtime_installs_with_notices(tmp_path, media_fixture):
    archive, source, _ = media_fixture
    runtime = tmp_path / "installed"
    assert MEDIA.prepare_runtime(runtime, archive, source) == source
    MEDIA.verify_runtime(runtime)
    assert (runtime / "LICENSE.txt").read_bytes() == b"license"


def test_tampered_runtime_archive_is_rejected_before_install(tmp_path, media_fixture):
    archive, source, _ = media_fixture
    archive.write_bytes(archive.read_bytes() + b"tampered")
    with pytest.raises(ValueError, match="archive checksum mismatch"):
        MEDIA.prepare_runtime(tmp_path / "installed", archive, source)
    assert not (tmp_path / "installed").exists()


def test_runtime_zip_cannot_write_outside_staging(tmp_path, media_fixture):
    archive, source, pins = media_fixture
    with zipfile.ZipFile(archive, "a") as bundle:
        bundle.writestr("../escaped.exe", b"escape")
    pins.write_text(
        f"{sha(archive.read_bytes())}  {archive.name}\n{sha(source.read_bytes())}  {source.name}\n"
    )
    with pytest.raises(ValueError, match="Unexpected Windows media ZIP members"):
        MEDIA.prepare_runtime(tmp_path / "installed", archive, source)
    assert not (tmp_path / "escaped.exe").exists()
    assert not (tmp_path / "installed").exists()


def test_corrupted_existing_runtime_is_preserved_and_rejected(tmp_path, media_fixture):
    archive, source, _ = media_fixture
    runtime = tmp_path / "installed"
    MEDIA.prepare_runtime(runtime, archive, source)
    (runtime / "ffmpeg.exe").write_bytes(b"changed existing binary")
    with pytest.raises(ValueError, match="input checksum mismatch"):
        MEDIA.prepare_runtime(runtime, archive, source)
    assert (runtime / "ffmpeg.exe").read_bytes() == b"changed existing binary"


def test_frozen_decoder_precedes_project_and_user_candidates(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "frozen"), raising=False)
    monkeypatch.setenv("APPDIR", str(tmp_path / "other-appdir"))
    binary = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    assert video_thumbnails._bundled_ffmpeg_candidates()[0] == tmp_path / "frozen" / binary


def test_frozen_acceptance_probe_rejects_external_decoder(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "frozen"), raising=False)
    monkeypatch.setattr(
        video_preview_probe,
        "resolve_ffmpeg_path",
        lambda: video_thumbnails.FfmpegResolution(str(tmp_path / "external/ffmpeg.exe"), "system"),
    )
    with pytest.raises(RuntimeError, match="selected an external FFmpeg"):
        video_preview_probe.check_packaged_previews(tmp_path, tmp_path / "results")
