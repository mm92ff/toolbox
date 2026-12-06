"""Portable checks for VM packaging and bounded native input descriptions."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest


HELPERS = Path(__file__).resolve().parents[1] / "scripts" / "windows-vm"


def load_helper(name):
    spec = importlib.util.spec_from_file_location("toolbox_vm_" + name, HELPERS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "app").mkdir(parents=True)
    (root / "main.py").write_text("print('test')\n")
    (root / "app" / "new_untracked.py").write_text("VALUE = 1\n")
    return root


def test_snapshot_includes_working_files_and_excludes_runtime_and_secrets(project, tmp_path):
    prepare = load_helper("prepare")
    (project / "CHANGELOG.md").write_text("Version history\n")
    for name in ("__pycache__/cache.pyc", ".env.local", "private.key"):
        path = project / "app" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("not for transfer")
    output = tmp_path / "snapshot"
    manifest = prepare.prepare(project, output, run_id="sample")
    with zipfile.ZipFile(output / "source.zip") as archive:
        assert set(archive.namelist()) == {"main.py", "app/new_untracked.py", "CHANGELOG.md"}
        for name, digest in manifest["files"].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == digest
    assert (
        manifest["source_sha256"]
        == hashlib.sha256((output / "source.zip").read_bytes()).hexdigest()
    )
    assert (
        json.loads((output / "transfer-hashes.json").read_text())["source.zip"]
        == manifest["source_sha256"]
    )


def test_existing_output_is_preserved(project, tmp_path):
    output = tmp_path / "existing"
    output.mkdir()
    (output / "keep.txt").write_text("original")
    with pytest.raises(FileExistsError):
        load_helper("prepare").prepare(project, output)
    assert (output / "keep.txt").read_text() == "original"


def test_bundle_launchers_have_unique_names_short_commands_and_shared_markers(project, tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    (wheels / "example.whl").write_bytes(b"fixture only")
    sdk = tmp_path / "sdk.nupkg"
    with zipfile.ZipFile(sdk, "w") as archive:
        archive.writestr("tools/python.exe", b"fixture only")
        archive.writestr("tools/Lib/ensurepip/__init__.py", b"")
    output = tmp_path / "package"
    load_helper("prepare").prepare(
        project,
        output,
        wheels=wheels,
        python_sdk=sdk,
        guest_folder="tb-run1",
        run_id="run1",
        desktop_x=1550,
        desktop_y=850,
    )
    assert (output / "toolbox-run1-bundle.zip").exists()
    for task in ("source", "outgoing", "incoming", "desktop", "build"):
        command = (output / (task + "-command.txt")).read_text().strip()
        assert len(command) <= 240
        assert f"toolbox-run1-{task}.cmd" in command
        launcher = (output / f"toolbox-run1-{task}.cmd").read_text()
        marker = "TEST" if task == "source" else task.upper()
        assert f"TOOLBOX_{marker}_run1:" in launcher
        assert "TOOLBOX_PROGRESS_run1:" in launcher
    with zipfile.ZipFile(output / "toolbox-run1-bundle.zip") as archive:
        assert "source-manifest.json" in archive.namelist()
        assert "python/tools/python.exe" in archive.namelist()


def test_existing_guest_python_is_quoted_as_data(project, tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    (wheels / "example.whl").touch()
    output = tmp_path / "package"
    load_helper("prepare").prepare(
        project,
        output,
        wheels=wheels,
        run_id="quoted",
        guest_python=r"C:\Test User's Folder\python.exe",
    )
    launcher = (output / "toolbox-quoted-source.cmd").read_text()
    assert "$p='C:\\Test User''s Folder\\python.exe'" in launcher


@pytest.mark.parametrize(
    "name", ["../outside", "/absolute", "C:/absolute", "tools/../../outside", r"tools\..\outside"]
)
def test_unsafe_sdk_member_names_are_rejected(name):
    assert not load_helper("prepare").safe_member(name)


def test_malformed_sdk_is_not_extracted(project, tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    (wheels / "example.whl").touch()
    sdk = tmp_path / "bad.nupkg"
    with zipfile.ZipFile(sdk, "w") as archive:
        archive.writestr("tools/python.exe", b"fixture")
        archive.writestr("tools/Lib/ensurepip/__init__.py", b"")
        archive.writestr("tools/../../outside", b"must not escape")
    with pytest.raises(ValueError, match="Unsafe SDK"):
        load_helper("prepare").prepare(
            project, tmp_path / "package", wheels=wheels, python_sdk=sdk
        )
    assert not (tmp_path / "outside").exists()


@pytest.mark.parametrize("identifier", ["bad/name", "bad'quote", "bad;command", "", "x" * 49])
def test_launcher_identifiers_are_not_shell_code(project, tmp_path, identifier):
    with pytest.raises(ValueError):
        load_helper("prepare").prepare(project, tmp_path / "output", run_id=identifier)


def test_pointer_steps_are_validated_before_any_native_input():
    pointer = load_helper("pointer_steps")
    steps = [[250, "move", [100, 100]], [450, "button", [True]], [1700, "button", [False]]]
    assert pointer.validate_steps(steps) == steps
    for invalid in (
        [[50, "unknown", []]],
        [[30001, "move", [0, 0]]],
        [[100, "button", ["yes"]]],
        [[100, "key", [65, True]]],
        [[100, "move", [1, 1]], [50, "move", [2, 2]]],
    ):
        with pytest.raises(ValueError):
            pointer.validate_steps(invalid)


@pytest.mark.parametrize(
    "script",
    [
        "prepare.py",
        "guest_tests.py",
        "native_outgoing.py",
        "native_incoming.py",
        "native_desktop.py",
        "build_exe.py",
        "pointer_steps.py",
        "spice_run.py",
        "spice_transfer.py",
        "vm_click.py",
    ],
)
def test_cli_help_does_not_require_a_guest_or_send_input(script):
    result = subprocess.run(
        [sys.executable, str(HELPERS / script), "--help"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
