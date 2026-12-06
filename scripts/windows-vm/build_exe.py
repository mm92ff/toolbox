"""Build a local Windows onefile test EXE and verify isolated smoke/start/close."""

from __future__ import annotations
import ctypes
from ctypes import wintypes
import hashlib
from importlib.metadata import distribution, version
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import traceback
from runtime import configure, finish, parser, progress, require_fresh_report, run
from prepare import license_locks

cli = parser(__doc__)
cli.add_argument(
    "--licenses",
    type=Path,
    required=True,
    help="Reviewed Qt license files; runtime licenses are added here",
)
cli.add_argument("--source-archive", type=Path, required=True)
cli.add_argument("--manifest", type=Path)
cli.add_argument("--copy-to", type=Path, help="Optional explicit destination for the verified EXE")
args = cli.parse_args()
context = configure(args)
ROOT, REPORTS = context.work, context.reports


def main():
    require_fresh_report(context, "build-results.json")
    source = context.project
    report = {"schema": 1, "test": "windows-frozen-onefile", "passed": False}
    normal_process = None
    own_hwnd = None
    try:
        build_root = ROOT / ("exe-" + context.run_id)
        build_root.mkdir()  # Repeated runs need a new ID; preserve earlier artifacts.
        licenses = args.licenses.resolve()
        if sys.version_info[:3] != (3, 11, 9):
            raise ValueError(
                "This project's Windows release runtime is Python 3.11.9; check README/workflow before updating it"
            )
        pins = dict(
            line.strip().split("==", 1)
            for line in (source / "requirements-build-windows.txt").read_text().splitlines()
            if "==" in line
        )
        for package in ("PySide6", "pyinstaller"):
            if version(package) != pins[package]:
                raise ValueError("Installed version differs from the Windows lock: " + package)
        for name, digest in license_locks(source).items():
            if hashlib.sha256((licenses / name).read_bytes()).hexdigest() != digest:
                raise ValueError("Reviewed Qt license checksum mismatch: " + name)
        shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", licenses / "PYTHON-LICENSE.txt")
        package = distribution("pyinstaller")
        license_file = next(
            file
            for file in package.files
            if str(file).replace("\\", "/").endswith("licenses/COPYING.txt")
        )
        shutil.copy2(package.locate_file(license_file), licenses / "PYINSTALLER-COPYING.txt")
        manifest_path = args.manifest or args.source_archive.with_name("source-manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for name, digest in manifest["files"].items():
            if hashlib.sha256((source / name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"Source changed after snapshot: {name}")
        source_hash = hashlib.sha256(args.source_archive.read_bytes()).hexdigest()
        if source_hash != manifest["source_sha256"]:
            raise ValueError("Source archive does not match its manifest")
        sys.path.insert(0, str(source / "scripts"))
        from windows_ffmpeg import check_runtime, prepare_runtime, profile

        media = source / "thirdparty/windows-ffmpeg"
        media_source = prepare_runtime(
            media,
            ROOT / "media/windows-ffmpeg.zip",
            ROOT / "media/windows-ffmpeg-source.tar.xz",
        )
        report["media_formats"] = check_runtime(media)
        (licenses / "WINDOWS-BUILD-INFO.txt").write_text(
            f"Windows VM test build from uncommitted working snapshot\nBase commit: {manifest['base_commit']}\n"
            f"Source archive SHA256: {source_hash}\nPython: {sys.version}\n"
            f"PySide6: {version('PySide6')}\nPyInstaller: {version('pyinstaller')}\n"
            f"FFmpeg bundled: yes ({profile()['build_id']})\n"
            f"FFmpeg corresponding source SHA256: {hashlib.sha256(media_source.read_bytes()).hexdigest()}\n"
        )
        os.environ["TOOLBOX_WINDOWS_LICENSE_DIR"] = str(licenses)
        report["build"] = run(
            "pyinstaller",
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--clean",
                "--noconfirm",
                "--workpath",
                str(build_root / "frozen-work"),
                "--distpath",
                str(build_root / "frozen-dist"),
                str(source / "toolbox_lightweight.spec"),
            ],
            cwd=source,
            timeout=1200,
        )
        assert report["build"]["exit_code"] == 0, "PyInstaller build failed"
        fresh = build_root / "fresh-exe"
        fresh.mkdir(exist_ok=True)
        app_version = subprocess.check_output(
            [sys.executable, "-c", "from app.constants import VERSION; print(VERSION)"],
            cwd=source,
            text=True,
        ).strip()
        if not re.fullmatch(r"[A-Za-z0-9._+-]+", app_version):
            raise ValueError("Invalid Toolbox version")
        executable = fresh / f"Toolbox-{app_version}-windows-x86_64.exe"
        shutil.copy2(build_root / "frozen-dist/toolbox_lightweight.exe", executable)
        report.update(
            executable=str(executable),
            bytes=executable.stat().st_size,
            sha256=hashlib.sha256(executable.read_bytes()).hexdigest(),
            source_sha256=source_hash,
        )
        assert list(fresh.iterdir()) == [executable], "Fresh EXE directory has companions"
        temp = build_root / "frozen-temp"
        temp.mkdir(exist_ok=True)
        env = os.environ.copy()
        env.update(
            APPDATA=str(build_root / "frozen-profile"),
            LOCALAPPDATA=str(build_root / "frozen-local"),
            TEMP=str(temp),
            TMP=str(temp),
            TOOLBOX_INSTANCE_KEY="windows-vm-" + context.run_id,
            PATH=os.path.join(os.environ["SystemRoot"], "System32"),
            TOOLBOX_FFMPEG_PATH="",
        )
        smoke = env.copy()
        smoke.update(
            TOOLBOX_SMOKE_TEST="1",
            TOOLBOX_SMOKE_REPORT=str(REPORTS / "frozen-smoke.json"),
            TOOLBOX_SMOKE_SCREENSHOT=str(REPORTS / "frozen-smoke.png"),
            TOOLBOX_SMOKE_VIDEO_FIXTURES=str(source / "tests/fixtures/video"),
        )
        progress("frozen-smoke")
        process = subprocess.run(
            [str(executable), "--smoke-test"], cwd=fresh, env=smoke, timeout=120
        )
        data = json.loads((REPORTS / "frozen-smoke.json").read_text())
        report["smoke"] = data
        report["smoke_exit"] = process.returncode
        assert process.returncode == 0 and data["frozen"] and data["qt_platform"] == "windows"
        assert data["icon_available"] and data["screenshot_saved"]
        assert data["application_version"] == app_version
        assert data["video_previews"]["passed"]
        assert len(data["video_previews"]["cases"]) == 6
        assert data["video_previews"]["ffmpeg_sha256"] == profile()["binaries"]["ffmpeg.exe"]
        assert data["video_previews"]["ffprobe_sha256"] == profile()["binaries"]["ffprobe.exe"]
        progress("frozen-normal-window")
        process = subprocess.Popen([str(executable)], cwd=fresh, env=env)
        normal_process = process
        user = ctypes.windll.user32
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user.IsWindowVisible.argtypes = [wintypes.HWND]
        user.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        windows = []
        owned_pids = {process.pid}

        @callback_type
        def visit(hwnd, _data):
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            title = ctypes.create_unicode_buffer(1024)
            user.GetWindowTextW(hwnd, title, 1024)
            if (
                user.IsWindowVisible(hwnd)
                and pid.value in owned_pids
                and title.value.startswith("Toolbox")
            ):
                # The onefile child process has a different PID from its loader.
                windows.append((int(hwnd), pid.value, title.value))
            return True

        end = time.monotonic() + 45
        while time.monotonic() < end:
            windows.clear()
            ps = f"ConvertTo-Json -InputObject @((Get-CimInstance Win32_Process -Filter 'ParentProcessId = {process.pid}').ProcessId) -Compress"
            children = json.loads(
                subprocess.check_output(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], text=True
                )
            )
            owned_pids = {process.pid, *(pid for pid in children if pid is not None)}
            user.EnumWindows(visit, 0)
            if windows:
                break
            assert process.poll() is None, "EXE exited before its normal window appeared"
            time.sleep(0.1)
        assert len(windows) == 1, f"Expected one test window, found {windows}"
        hwnd, pid, title = windows[0]
        own_hwnd = hwnd
        from PySide6 import QtWidgets

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        for _ in range(10):
            app.processEvents()
            time.sleep(0.1)
        app.primaryScreen().grabWindow(0).save(str(REPORTS / "frozen-normal.png"))
        report["normal_window"] = {"title": title, "pid": pid, "handle": hwnd}
        report["extraction_during_run"] = [path.name for path in temp.glob("_MEI*")]
        assert report["extraction_during_run"], "Onefile extraction not observed"
        user.PostMessageW(hwnd, 0x10, 0, 0)
        report["normal_exit"] = process.wait(timeout=30)
        report["extraction_after_exit"] = [path.name for path in temp.glob("_MEI*")]
        assert report["normal_exit"] == 0 and not report["extraction_after_exit"]
        if args.copy_to is not None:
            destination = args.copy_to.resolve()
            destination.mkdir(parents=True, exist_ok=True)
            copy = destination / executable.name
            if copy.exists():
                raise FileExistsError(
                    "Choose a fresh --copy-to directory; existing EXEs are preserved"
                )
            shutil.copy2(executable, copy)
            report["copy_sha256"] = hashlib.sha256(copy.read_bytes()).hexdigest()
            if report["copy_sha256"] != report["sha256"]:
                raise OSError("Copied EXE checksum does not match")
            report["copied_executable"] = str(copy)
        report["passed"] = True
    except Exception:
        report["error"] = traceback.format_exc()
    finally:
        if normal_process is not None and normal_process.poll() is None:
            if own_hwnd is not None:
                ctypes.windll.user32.PostMessageW(own_hwnd, 0x10, 0, 0)
            try:
                normal_process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                subprocess.run(
                    ["taskkill.exe", "/PID", str(normal_process.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=15,
                )
                report["own_test_process_cleanup"] = "terminated after graceful close timed out"
            report["passed"] = False
    return finish(report, "build-results.json")


if __name__ == "__main__":
    raise SystemExit(main())
