"""Shared configuration, reports and clipboard transport for Windows VM helpers."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid


@dataclass
class Context:
    project: Path
    work: Path
    reports: Path
    run_id: str
    marker: str | None = None
    progress_marker: str | None = None


CONTEXT: Context | None = None


def parser(description: str) -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=description)
    result.add_argument(
        "--project", type=Path, required=True, help="Extracted Toolbox source root"
    )
    result.add_argument(
        "--work-dir", type=Path, required=True, help="Own Windows VM test directory"
    )
    result.add_argument(
        "--reports", type=Path, help="Result directory (default: WORK/reports/RUN_ID)"
    )
    result.add_argument("--run-id", default=uuid.uuid4().hex[:12])
    result.add_argument("--marker", help="Optional unique clipboard result prefix, ending in ':'")
    result.add_argument("--progress-marker", help="Optional distinct clipboard progress prefix")
    return result


def configure(arguments: argparse.Namespace) -> Context:
    global CONTEXT
    if os.name != "nt":
        raise ValueError("This guest helper must run on Windows; --help also works on the host.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", arguments.run_id):
        raise ValueError("run-id must contain 1–48 letters, digits, '-' or '_'.")
    for marker in (arguments.marker, arguments.progress_marker):
        if marker is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,100}:", marker):
            raise ValueError("Markers must be bounded alphanumeric prefixes ending in ':'.")
    if (
        arguments.marker
        and arguments.progress_marker
        and (
            arguments.marker.startswith(arguments.progress_marker)
            or arguments.progress_marker.startswith(arguments.marker)
        )
    ):
        raise ValueError("Result and progress markers must not overlap.")
    project, work = arguments.project.resolve(), arguments.work_dir.resolve()
    if not (project / "main.py").is_file() or not (project / "app").is_dir():
        raise ValueError("project must point to the extracted Toolbox sources.")
    work.mkdir(parents=True, exist_ok=True)
    reports = (
        arguments.reports.resolve() if arguments.reports else work / "reports" / arguments.run_id
    )
    reports.mkdir(parents=True, exist_ok=True)
    CONTEXT = Context(
        project, work, reports, arguments.run_id, arguments.marker, arguments.progress_marker
    )
    os.environ.update(QT_QPA_PLATFORM="windows", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    return CONTEXT


def clipboard(value: str) -> None:
    """Publish only an explicit report; no credential or general clipboard reads."""
    user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
    kernel.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel.GlobalAlloc.restype = ctypes.c_void_p
    kernel.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel.GlobalFree.argtypes = [ctypes.c_void_p]
    user.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user.SetClipboardData.restype = ctypes.c_void_p
    payload = (value + "\0").encode("utf-16-le")
    for _ in range(40):
        if user.OpenClipboard(None):
            handle = None
            try:
                if not user.EmptyClipboard():
                    raise ctypes.WinError()
                handle = kernel.GlobalAlloc(2, len(payload))
                if not handle:
                    raise MemoryError("Clipboard allocation failed")
                address = kernel.GlobalLock(handle)
                if not address:
                    raise ctypes.WinError()
                ctypes.memmove(address, payload, len(payload))
                kernel.GlobalUnlock(handle)
                if not user.SetClipboardData(13, handle):
                    raise ctypes.WinError()
                handle = None  # The OS now owns the allocation.
                return
            finally:
                if handle:
                    kernel.GlobalFree(handle)
                user.CloseClipboard()
        time.sleep(0.05)
    raise RuntimeError("Clipboard unavailable")


def progress(stage: str) -> None:
    print(stage, flush=True)
    if CONTEXT and CONTEXT.progress_marker:
        clipboard(CONTEXT.progress_marker + json.dumps({"stage": stage, "run_id": CONTEXT.run_id}))


def run(name: str, arguments: list[str], *, cwd=None, timeout=900, env=None) -> dict:
    if CONTEXT is None:
        raise RuntimeError("Configure the guest helper first")
    progress(name)
    started = time.monotonic()
    with (CONTEXT.reports / (name + ".log")).open("w", encoding="utf-8") as log:
        process = subprocess.run(
            arguments,
            cwd=cwd or CONTEXT.project,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            env=env or os.environ.copy(),
        )
    return {"exit_code": process.returncode, "seconds": round(time.monotonic() - started, 2)}


def finish(report: dict, filename: str) -> int:
    if CONTEXT is None:
        raise RuntimeError("Configure the guest helper first")
    report.update(schema=1, run_id=CONTEXT.run_id)
    # A previous successful report is never silently reused or overwritten.
    with (CONTEXT.reports / filename).open("x", encoding="utf-8") as writer:
        json.dump(report, writer, indent=2)
        writer.write("\n")
    if CONTEXT.marker:
        clipboard(CONTEXT.marker + json.dumps(report))
    print(
        json.dumps(
            {"passed": report.get("passed") is True, "report": str(CONTEXT.reports / filename)}
        ),
        flush=True,
    )
    return 0 if report.get("passed") is True else 1


def require_fresh_report(context: Context, filename: str) -> None:
    if (context.reports / filename).exists():
        raise FileExistsError("Use a fresh --run-id or --reports directory for this helper.")


def restore_test_trash(moved: list, fixture_root: Path) -> int:
    """Restore only explicitly recorded test items; never empty the Recycle Bin."""
    if CONTEXT is None:
        raise RuntimeError("Configure the guest helper first")
    entries, signatures = [], {}
    for original, destination in moved:
        if not destination or not Path(destination).is_absolute():
            raise ValueError("System did not return an absolute location for the own trash item")
        original, destination = Path(original), Path(destination)
        if not original.resolve().is_relative_to(fixture_root.resolve()):
            raise ValueError("Refusing to restore an item outside this probe's fixture directory")
        if not str(destination) or not destination.exists() or original.exists():
            raise ValueError("Own trash item is missing, ambiguous, or already restored")
        files = list(destination.rglob("*")) if destination.is_dir() else [destination]
        signatures[str(original)] = {
            str(path.relative_to(destination)) if destination.is_dir() else ".": hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in files
            if path.is_file()
        }
        entries.append({"original": str(original), "trash_path": str(destination)})
    if not entries:
        return 0
    targets = CONTEXT.work / ("recycle-restore-" + uuid.uuid4().hex + ".json")
    targets.write_text(json.dumps(entries), encoding="utf-8")
    quoted_path = str(targets).replace("'", "''")
    command = (
        "$ErrorActionPreference='Stop'; $shell=New-Object -ComObject Shell.Application; "
        "$ns=$shell.Namespace(10); $entries=Get-Content -Raw -Encoding UTF8 -LiteralPath '"
        + quoted_path
        + "' | ConvertFrom-Json; foreach($entry in $entries){"
        "$items=@($ns.Items() | Where-Object {$_.Path -eq $entry.trash_path}); "
        "if($items.Count -ne 1){throw 'Own recycle fixture not uniquely found'}; "
        "$items[0].InvokeVerb('undelete')}"
    )
    subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
        check=True,
        timeout=30,
    )
    end = time.monotonic() + 15
    while not all(Path(item["original"]).exists() for item in entries) and time.monotonic() < end:
        time.sleep(0.1)
    for item in entries:
        original = Path(item["original"])
        if not original.exists():
            raise OSError("Own test item was not restored from the Recycle Bin")
        for relative, digest in signatures[str(original)].items():
            path = original if relative == "." else original / relative
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise OSError(
                    "Restored test item does not match the verified Recycle Bin contents"
                )
    targets.unlink()
    return len(entries)
