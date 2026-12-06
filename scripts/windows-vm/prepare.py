"""Create an explicit, hashed source snapshot and optional offline Windows bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile


SOURCE_DIRS = ("app", "tests", "scripts", "packaging", ".github", "docs")
SOURCE_FILES = (
    "main.py",
    "pyproject.toml",
    "README.md",
    "CHANGELOG.md",
    "AGENTS.md",
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "toolbox_lightweight.spec",
    "requirements.txt",
    "requirements-dev.txt",
    "requirements-build-windows.txt",
)
EXCLUDED_PARTS = {"__pycache__", ".git", ".venv", ".pytest_cache", ".ruff_cache"}


def source_files(project: Path) -> list[Path]:
    files = []
    for directory in SOURCE_DIRS:
        for path in (project / directory).rglob("*"):
            if (
                not path.is_file()
                or path.is_symlink()
                or EXCLUDED_PARTS.intersection(path.relative_to(project).parts)
                or path.suffix.lower() in {".pyc", ".log", ".exe", ".pem", ".key", ".pfx"}
                or path.name.startswith(".env")
            ):
                continue
            files.append(path)
    files.extend(
        project / name
        for name in SOURCE_FILES
        if (project / name).is_file() and not (project / name).is_symlink()
    )
    return sorted(set(files))


def safe_member(name: str) -> bool:
    normalized = name.replace("\\", "/")
    return (
        bool(normalized)
        and not normalized.startswith("/")
        and all(part not in {".."} and ":" not in part for part in normalized.split("/"))
    )


def license_locks(project: Path) -> dict[str, str]:
    script = (project / "scripts" / "build-windows-release.ps1").read_text(encoding="utf-8")
    locks = dict(
        re.findall(r'Name = "([^"]+)"\s+Url = "[^"]+"\s+Sha256 = "([0-9a-f]{64})"', script)
    )
    if not {"QT-LGPL-3.0.txt", "QT-GPL-3.0.txt"}.issubset(locks):
        raise ValueError("Reviewed Qt license hashes were not found in the Windows build script")
    return locks


def prepare(
    project: Path,
    output: Path,
    *,
    wheels=None,
    python_sdk=None,
    licenses=None,
    guest_folder="toolbox-vm",
    run_id="run",
    guest_python=None,
    desktop_x=None,
    desktop_y=None,
    windows_ffmpeg=None,
    windows_ffmpeg_source=None,
) -> dict:
    project = project.resolve()
    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("Use a new, empty output directory.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", guest_folder) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,48}", run_id
    ):
        raise ValueError("guest-folder and run-id must be short alphanumeric identifiers.")
    if not (project / "main.py").is_file():
        raise ValueError("project is not a Toolbox source directory")
    if python_sdk is not None and wheels is None:
        raise ValueError("An offline Python bundle also needs --wheels.")
    if (windows_ffmpeg is None) != (windows_ffmpeg_source is None):
        raise ValueError(
            "Windows media runtime and corresponding source must be supplied together"
        )
    if guest_python and any(char in guest_python for char in '\r\n\0"'):
        raise ValueError("guest-python must be one Windows executable path")
    output.mkdir(parents=True, exist_ok=True)
    selected = source_files(project)
    with zipfile.ZipFile(output / "source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in selected:
            archive.write(path, path.relative_to(project))
    try:
        commit = subprocess.check_output(
            ["git", "-C", str(project), "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    manifest = {
        "schema": 1,
        "run_id": run_id,
        "base_commit": commit,
        "snapshot": "working tree, including uncommitted and untracked source files",
        "source_sha256": hashlib.sha256((output / "source.zip").read_bytes()).hexdigest(),
        "files": {
            str(path.relative_to(project)).replace("\\", "/"): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in selected
        },
    }
    (output / "source-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    if wheels is not None:
        wheel_files = sorted(wheels.glob("*.whl"))
        if not wheel_files:
            raise ValueError("No offline wheels found")
        with zipfile.ZipFile(output / "bundle.zip", "w", zipfile.ZIP_STORED) as bundle:
            for name in ("source.zip", "source-manifest.json"):
                bundle.write(output / name, name)
            for wheel in wheel_files:
                bundle.write(wheel, "wheels/" + wheel.name)
            if windows_ffmpeg is not None:
                pins = dict(
                    (line.split()[1], line.split()[0])
                    for line in (project / "packaging/windows/ffmpeg-archives.sha256")
                    .read_text()
                    .splitlines()
                    if line.strip()
                )
                for media, destination in (
                    (windows_ffmpeg, "media/windows-ffmpeg.zip"),
                    (windows_ffmpeg_source, "media/windows-ffmpeg-source.tar.xz"),
                ):
                    if hashlib.sha256(media.read_bytes()).hexdigest() != pins[media.name]:
                        raise ValueError("Windows media archive checksum mismatch")
                    bundle.write(media, destination)
            if licenses is not None:
                expected_licenses = license_locks(project)
                for name in ("QT-LGPL-3.0.txt", "QT-GPL-3.0.txt"):
                    if (
                        hashlib.sha256((licenses / name).read_bytes()).hexdigest()
                        != expected_licenses[name]
                    ):
                        raise ValueError("Qt license checksum mismatch: " + name)
                    bundle.write(licenses / name, "licenses/" + name)
            if python_sdk is not None:
                with zipfile.ZipFile(python_sdk) as sdk:
                    names = sdk.namelist()
                    if "tools/python.exe" not in names or not any(
                        "ensurepip/__init__.py" in name for name in names
                    ):
                        raise ValueError(
                            "Expected a CPython NuGet SDK with python.exe and ensurepip"
                        )
                    for name in names:
                        if not safe_member(name):
                            raise ValueError("Unsafe SDK member name")
                        if name.startswith("tools/") and not name.endswith("/"):
                            bundle.writestr("python/" + name, sdk.read(name))
        # All substituted fields are constrained identifiers, not executable input.
        bundle_name = f"toolbox-{run_id}-bundle.zip"
        (output / "bundle.zip").rename(output / bundle_name)
        python_expression = (
            "'" + guest_python.replace("'", "''") + "'"
            if guest_python
            else "Join-Path $r 'python\\tools\\python.exe'"
        )
        command = (
            "$ErrorActionPreference='Stop'; $d=[Environment]::GetFolderPath('Desktop'); "
            f"$r=Join-Path $env:USERPROFILE '{guest_folder}'; "
            "if(Test-Path -LiteralPath $r){throw 'Choose a fresh guest folder'}; "
            f"Expand-Archive -LiteralPath (Join-Path $d '{bundle_name}') -DestinationPath $r; "
            "Expand-Archive -LiteralPath (Join-Path $r 'source.zip') -DestinationPath (Join-Path $r 'source'); "
            f"$p={python_expression}; "
            "if(!(Test-Path -LiteralPath $p)){throw 'Bundle has no Python SDK; use the documented existing Python path'}; "
            "& $p (Join-Path $r 'source\\scripts\\windows-vm\\guest_tests.py') "
            f"--project (Join-Path $r 'source') --work-dir $r --run-id '{run_id}' "
            f"--wheels (Join-Path $r 'wheels') --marker 'TOOLBOX_TEST_{run_id}:' "
            f"--progress-marker 'TOOLBOX_PROGRESS_{run_id}:'; exit $LASTEXITCODE"
        )
        bootstrap_name = f"toolbox-{run_id}-source.cmd"
        (output / bootstrap_name).write_bytes(
            (
                '@echo off\r\npowershell.exe -NoLogo -NoProfile -NonInteractive -Command "'
                + command
                + '"\r\n'
            ).encode("utf-8")
        )
        (output / "source-command.txt").write_text(
            f'cmd /c "%USERPROFILE%\\Desktop\\{bootstrap_name}"\n', encoding="utf-8"
        )
        tasks = {
            "outgoing": ("native_outgoing.py", ""),
            "incoming": ("native_incoming.py", ""),
            "build": (
                "build_exe.py",
                " --source-archive (Join-Path $r 'source.zip') --licenses (Join-Path $r 'licenses')",
            ),
        }
        if desktop_x is not None and desktop_y is not None:
            tasks["desktop"] = (
                "native_desktop.py",
                f" --desktop-x {int(desktop_x)} --desktop-y {int(desktop_y)}",
            )
        for task, (script, extra) in tasks.items():
            name = f"toolbox-{run_id}-{task}.cmd"
            body = (
                "$ErrorActionPreference='Stop'; "
                f"$r=Join-Path $env:USERPROFILE '{guest_folder}'; "
                f"& (Join-Path $r 'venv\\Scripts\\python.exe') (Join-Path $r 'source\\scripts\\windows-vm\\{script}') "
                f"--project (Join-Path $r 'source') --work-dir $r --run-id '{run_id}' "
                f"--marker 'TOOLBOX_{task.upper()}_{run_id}:' "
                f"--progress-marker 'TOOLBOX_PROGRESS_{run_id}:'{extra}; exit $LASTEXITCODE"
            )
            (output / name).write_bytes(
                (
                    '@echo off\r\npowershell.exe -NoLogo -NoProfile -NonInteractive -Command "'
                    + body
                    + '"\r\n'
                ).encode("utf-8")
            )
            (output / f"{task}-command.txt").write_text(
                f'cmd /c "%USERPROFILE%\\Desktop\\{name}"\n', encoding="utf-8"
            )
    hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in output.iterdir()
        if path.is_file()
    }
    (output / "transfer-hashes.json").write_text(
        json.dumps(hashes, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[2])
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--wheels", type=Path)
    cli.add_argument("--python-sdk", type=Path, help="Explicit official CPython NuGet package")
    cli.add_argument("--windows-ffmpeg", type=Path, help="Pinned Windows FFmpeg runtime ZIP")
    cli.add_argument("--windows-ffmpeg-source", type=Path, help="Matching source archive")
    cli.add_argument(
        "--licenses", type=Path, help="Reviewed Qt license files from the build script"
    )
    cli.add_argument("--guest-folder", default="toolbox-vm")
    cli.add_argument(
        "--guest-python", help="Existing guest Python instead of the optional portable SDK"
    )
    cli.add_argument(
        "--desktop-x",
        type=int,
        help="Observed empty Desktop point; both coordinates enable its launcher",
    )
    cli.add_argument("--desktop-y", type=int)
    cli.add_argument("--run-id", required=True)
    args = cli.parse_args()
    manifest = prepare(
        args.project,
        args.output,
        wheels=args.wheels,
        python_sdk=args.python_sdk,
        licenses=args.licenses,
        guest_folder=args.guest_folder,
        run_id=args.run_id,
        guest_python=args.guest_python,
        desktop_x=args.desktop_x,
        desktop_y=args.desktop_y,
        windows_ffmpeg=args.windows_ffmpeg,
        windows_ffmpeg_source=args.windows_ffmpeg_source,
    )
    print(
        json.dumps({"files": len(manifest["files"]), "source_sha256": manifest["source_sha256"]})
    )


if __name__ == "__main__":
    main()
