"""Create a guest venv, install pinned offline wheels, run the Windows selection and lint."""

from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import traceback
import xml.etree.ElementTree as ET

from runtime import configure, finish, parser, require_fresh_report, run

cli = parser(__doc__)
cli.add_argument("--wheels", type=Path, required=True, help="Offline Windows wheel directory")
cli.add_argument("--venv", type=Path, help="Guest virtual environment (default: WORK/venv)")
args = cli.parse_args()
context = configure(args)
ROOT, REPORTS = context.work, context.reports


def main():
    report = {
        "schema": 1,
        "test": "toolbox-windows-source-tests",
        "passed": False,
        "windows": platform.platform(),
        "python_bootstrap": sys.version,
        "root": str(ROOT),
        "qt_platform": "windows",
    }
    try:
        require_fresh_report(context, "source-results.json")
        source = context.project
        venv = args.venv.resolve() if args.venv else ROOT / "venv"
        python = venv / "Scripts" / "python.exe"
        if not python.exists():
            result = run("create-venv", [sys.executable, "-m", "venv", str(venv)])
            if result["exit_code"]:
                raise RuntimeError("Could not create Windows venv")
        result = run(
            "install-pins",
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--find-links",
                str(args.wheels.resolve()),
                "-r",
                str(source / "requirements-build-windows.txt"),
            ],
        )
        if result["exit_code"]:
            raise RuntimeError("Offline dependency installation failed")
        report["pip_check"] = run("pip-check", [str(python), "-m", "pip", "check"])
        media = source / "thirdparty/windows-ffmpeg"
        report["media_prepare"] = run(
            "media-prepare",
            [
                str(python),
                str(source / "scripts/windows_ffmpeg.py"),
                "prepare",
                "--archive",
                str(ROOT / "media/windows-ffmpeg.zip"),
                "--source-archive",
                str(ROOT / "media/windows-ffmpeg-source.tar.xz"),
            ],
        )
        if report["media_prepare"]["exit_code"]:
            raise RuntimeError("Pinned Windows media runtime preparation failed")
        report["media_formats"] = run(
            "media-formats",
            [
                str(python),
                str(source / "scripts/windows_ffmpeg.py"),
                "check",
            ],
        )
        if report["media_formats"]["exit_code"]:
            raise RuntimeError("Real Windows media format checks failed")
        os.environ["TOOLBOX_TEST_FFMPEG"] = str(media / "ffmpeg.exe")
        os.environ["TOOLBOX_TEST_FFPROBE"] = str(media / "ffprobe.exe")
        report["versions"] = json.loads(
            subprocess.check_output(
                [
                    str(python),
                    "-c",
                    "import sys,json,PySide6;from importlib.metadata import version;print(json.dumps({'python':sys.version,'pyside':PySide6.__version__,'pyinstaller':version('pyinstaller'),'pytest':version('pytest')}))",
                ],
                text=True,
            )
        )
        selection = (source / "scripts" / "test-windows-release.ps1").read_text(encoding="utf-8")
        ignored = re.findall(r'"(tests/[^"\n]+\.py)"', selection)
        report["ignored_linux_modules"] = ignored
        test_args = [
            str(python),
            "-m",
            "pytest",
            "-q",
            "tests",
            "-ra",
            "--junitxml=" + str(REPORTS / "pytest.xml"),
        ]
        test_args.extend("--ignore=" + path for path in ignored)
        report["pytest"] = run("pytest", test_args, cwd=source, timeout=1200)
        tree = ET.parse(REPORTS / "pytest.xml")
        suites = tree.findall("testsuite")
        report["counts"] = {
            key: sum(int(suite.get(key, "0")) for suite in suites)
            for key in ("tests", "failures", "errors", "skipped")
        }
        report["failures"] = []
        for case in tree.iter("testcase"):
            for kind in ("failure", "error"):
                failure = case.find(kind)
                if failure is not None:
                    report["failures"].append(
                        {
                            "test": case.get("classname", "") + "::" + case.get("name", ""),
                            "message": failure.get("message", "")[:1500],
                            "trace": (failure.text or "")[-4500:],
                        }
                    )
        report["ruff"] = run("ruff", [str(python), "-m", "ruff", "check", "."], cwd=source)
        report["passed"] = all(
            report[key]["exit_code"] == 0 for key in ("pip_check", "pytest", "ruff")
        )
    except Exception:
        report["error"] = traceback.format_exc()
    return finish(report, "source-results.json")


if __name__ == "__main__":
    raise SystemExit(main())
