"""Pinned Windows FFmpeg inputs, offline packaging and real codec acceptance gate."""

from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
import os
import runpy
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "packaging/windows/ffmpeg-profile.json"
ARCHIVES = ROOT / "packaging/windows/ffmpeg-archives.sha256"
EPOCH = 1722646525


def profile() -> dict:
    return json.loads(PROFILE.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive_names() -> tuple[str, str]:
    name = "Toolbox-" + profile()["build_id"]
    return name + ".zip", name + "-source.tar.xz"


def download(url: str, target: Path, expected: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        partial = Path(tmp.name)
    try:
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as output:
            count = 0
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > 200 * 1024 * 1024:
                    raise ValueError("Download exceeds media runtime size limit")
                output.write(chunk)
        if digest(partial) != expected:
            raise ValueError("Download checksum mismatch: " + target.name)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def fetch_sources(cache: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for source in profile()["sources"]:
        path = cache / source["file"]
        if not path.is_file():
            download(source["url"], path, source["sha256"])
        if digest(path) != source["sha256"]:
            raise ValueError("Source checksum mismatch: " + path.name)


def verify_runtime(runtime: Path) -> dict:
    pinned = profile()
    for name, expected in {**pinned["binaries"], **pinned["notices"]}.items():
        path = runtime / name
        if not path.is_file() or path.is_symlink() or digest(path) != expected:
            raise ValueError("Windows FFmpeg input checksum mismatch: " + name)
        if name.endswith(".exe") and path.read_bytes()[:2] != b"MZ":
            raise ValueError("Not a Windows executable: " + name)
    return pinned


def verify_archive(path: Path, expected_name: str) -> None:
    pins = {
        line.split()[1]: line.split()[0]
        for line in ARCHIVES.read_text().splitlines()
        if line.strip()
    }
    if digest(path) != pins[expected_name]:
        raise ValueError("Windows FFmpeg archive checksum mismatch: " + path.name)


def prepare_runtime(
    runtime: Path, archive: Path | None = None, source_archive: Path | None = None
) -> Path:
    zip_name, source_name = archive_names()
    if archive is None or source_archive is None:
        version = runpy.run_path(str(ROOT / "app/constants.py"))["VERSION"]

        cache = ROOT / ".bin/windows-ffmpeg"
        cache.mkdir(parents=True, exist_ok=True)
        pins = {
            line.split()[1]: line.split()[0]
            for line in ARCHIVES.read_text().splitlines()
            if line.strip()
        }
        for name in (zip_name, source_name):
            path = cache / name
            if not path.is_file():
                download(
                    f"https://github.com/mm92ff/toolbox/releases/download/v{version}/{name}",
                    path,
                    pins[name],
                )
        archive = archive or cache / zip_name
        source_archive = source_archive or cache / source_name
    verify_archive(archive, zip_name)
    verify_archive(source_archive, source_name)
    if runtime.exists():
        verify_runtime(runtime)
        return source_archive
    runtime.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".windows-ffmpeg-", dir=runtime.parent) as tmp:
        stage = Path(tmp) / "runtime"
        stage.mkdir()
        expected = {*profile()["binaries"], *profile()["notices"], "FFMPEG-SOURCE.md"}
        with zipfile.ZipFile(archive) as bundle:
            if len(bundle.namelist()) != len(expected) or set(bundle.namelist()) != expected:
                raise ValueError("Unexpected Windows media ZIP members")
            for name in expected:
                info = bundle.getinfo(name)
                if info.file_size > 120 * 1024 * 1024:
                    raise ValueError("Media ZIP member exceeds size limit")
                (stage / name).write_bytes(bundle.read(name))
        verify_runtime(stage)
        shutil.move(str(stage), runtime)
    return source_archive


def check_runtime(runtime: Path) -> list[dict]:
    verify_runtime(runtime)
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        command = [str((runtime / name).resolve()), "-L"]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode or not valid_license_report(result.stdout + result.stderr):
            raise ValueError("Windows media binary failed LGPL/start check: " + name)
    spec = importlib.util.spec_from_file_location(
        "toolbox_video_gate", ROOT / "scripts/check-video-formats.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check_formats(
        (runtime / "ffmpeg.exe").resolve(), (runtime / "ffprobe.exe").resolve()
    )


def valid_license_report(text: str) -> bool:
    normalized = " ".join(text.split())
    return (
        "GNU Lesser General Public License" in normalized
        and "--disable-gpl" in normalized
        and "--disable-nonfree" in normalized
        and "GNU General Public License" not in normalized
    )


def package_assets(runtime: Path, cache: Path, output: Path) -> tuple[Path, Path]:
    pinned = verify_runtime(runtime)
    fetch_sources(cache)
    output.mkdir(parents=True, exist_ok=True)
    zip_name, source_name = archive_names()
    with zipfile.ZipFile(
        output / zip_name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as bundle:
        for name in sorted({*pinned["binaries"], *pinned["notices"], "FFMPEG-SOURCE.md"}):
            data = (
                (ROOT / "packaging/windows/FFMPEG-SOURCE.md")
                if name == "FFMPEG-SOURCE.md"
                else runtime / name
            )
            info = zipfile.ZipInfo(name, (2024, 8, 3, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith(".exe") else 0o100644) << 16
            bundle.writestr(info, data.read_bytes(), compresslevel=9)
    with tempfile.TemporaryDirectory(prefix="toolbox-windows-sources-") as td:
        parent = Path(td)
        stage = parent / source_name.removesuffix(".tar.xz")
        stage.mkdir()
        paths = [
            Path("scripts/build-windows-ffmpeg.sh"),
            Path("scripts/windows_ffmpeg.py"),
            Path("scripts/check-video-formats.py"),
            Path("packaging/windows/ffmpeg-profile.json"),
            Path("packaging/windows/FFMPEG-SOURCE.md"),
        ]
        paths += list((ROOT / "tests/fixtures/video").glob("*"))
        paths += list((ROOT / "packaging/windows/licenses").glob("*"))
        for path in paths:
            path = path if path.is_absolute() else ROOT / path
            destination = stage / path.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        for component in pinned["sources"]:
            shutil.copy2(cache / component["file"], stage / component["file"])
        for name in pinned["notices"]:
            shutil.copy2(runtime / name, stage / name)
        files = sorted(p for p in stage.rglob("*") if p.is_file())
        (stage / "SHA256SUMS").write_text(
            "".join(f"{digest(p)}  {p.relative_to(stage)}\n" for p in files)
        )
        stage.chmod(0o755)
        for path in stage.rglob("*"):
            path.chmod(0o755 if path.is_dir() or path.suffix == ".sh" else 0o644)
        subprocess.run(
            [
                "tar",
                "--sort=name",
                f"--mtime=@{EPOCH}",
                "--owner=0",
                "--group=0",
                "--numeric-owner",
                "-C",
                str(parent),
                "-cJf",
                str((output / source_name).resolve()),
                stage.name,
            ],
            check=True,
            env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
        )
    for name in (zip_name, source_name):
        (output / (name + ".sha256")).write_text(f"{digest(output / name)}  {name}\n")
        print(f"{digest(output / name)}  {name}", flush=True)
    return output / zip_name, output / source_name


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["fetch-sources", "verify", "package", "prepare", "check"]
    )
    parser.add_argument("--cache", type=Path, default=ROOT / ".bin/ffmpeg-source")
    parser.add_argument("--runtime", type=Path, default=ROOT / "thirdparty/windows-ffmpeg")
    parser.add_argument("--output", type=Path, default=ROOT / "dist-source")
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--source-archive", type=Path)
    args = parser.parse_args()
    if args.action == "fetch-sources":
        fetch_sources(args.cache)
    elif args.action == "verify":
        verify_runtime(args.runtime)
    elif args.action == "package":
        package_assets(args.runtime, args.cache, args.output)
    elif args.action == "prepare":
        prepare_runtime(args.runtime, args.archive, args.source_archive)
    elif args.action == "check":
        check_runtime(args.runtime)


if __name__ == "__main__":
    main()
