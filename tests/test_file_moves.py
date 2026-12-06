"""Actual filesystem moves, including failed/cancelled cross-device copies."""

from __future__ import annotations

import errno
import os
import stat
import threading
import tempfile
from pathlib import Path

import pytest
from PySide6 import QtCore

from app.services import file_moves
from app.services.file_moves import FileMoveService, move_paths
from test_folder_tabs import wait_until


@pytest.fixture
def locations(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    target.mkdir()
    return source, target


@pytest.fixture
def cross_device(locations, monkeypatch):
    source, _target = locations
    native = file_moves._rename_noreplace

    def different_device(src, dst):
        if Path(src).is_relative_to(source):
            raise OSError(errno.EXDEV, "Simulated cross-device move")
        return native(src, dst)

    monkeypatch.setattr(file_moves, "_rename_noreplace", different_device)


@pytest.mark.parametrize("cross", [False, True])
def test_moves_executable_with_permissions_and_content(locations, cross, request):
    if cross:
        request.getfixturevalue("cross_device")
    source, target = locations
    program = source / "Test Programm.AppImage"
    program.write_bytes(b"program bytes")
    program.chmod(0o751)
    mode = stat.S_IMODE(program.stat().st_mode)
    result = move_paths([str(program)], str(target))
    assert not result.errors
    assert result.moved == [(str(program), str(target / program.name))]
    assert not program.exists()
    assert (target / program.name).read_bytes() == b"program bytes"
    assert stat.S_IMODE((target / program.name).stat().st_mode) == mode
    assert not list(target.glob(".toolbox-move-*"))


@pytest.mark.parametrize("cross", [False, True])
def test_moves_complete_folder_and_deduplicates_nested_sources(locations, cross, request):
    if cross:
        request.getfixturevalue("cross_device")
    source, target = locations
    folder = source / "Ordner.mit.Punkt"
    child = folder / "nested" / "file.txt"
    child.parent.mkdir(parents=True)
    child.write_text("inside")
    (folder / ".hidden").write_text("hidden")
    result = move_paths([str(child), str(folder), str(folder)], str(target))
    assert not result.errors
    assert len(result.moved) == 1
    assert result.skipped == [str(child)]
    assert (target / folder.name / "nested" / child.name).read_text() == "inside"
    assert (target / folder.name / ".hidden").read_text() == "hidden"
    assert not folder.exists()


def test_existing_names_are_never_overwritten(locations):
    source, target = locations
    first = source / "program.AppImage"
    first.write_text("new")
    (target / first.name).write_text("existing")
    (target / "program (2).AppImage").write_text("also existing")
    result = move_paths([str(first)], str(target))
    assert not result.errors
    assert (target / first.name).read_text() == "existing"
    assert (target / "program (2).AppImage").read_text() == "also existing"
    assert (target / "program (3).AppImage").read_text() == "new"


def test_destination_created_during_move_is_preserved(locations, monkeypatch):
    source, target = locations
    file = source / "race.txt"
    file.write_text("source")
    native = file_moves._rename_noreplace

    def competing_destination(src, dst):
        if dst == target / "race.txt":
            dst.write_text("concurrent content")
        return native(src, dst)

    monkeypatch.setattr(file_moves, "_rename_noreplace", competing_destination)
    result = move_paths([str(file)], str(target))
    assert not result.errors
    assert (target / "race.txt").read_text() == "concurrent content"
    assert (target / "race (2).txt").read_text() == "source"


def test_existing_folder_is_not_merged_or_replaced(locations):
    source, target = locations
    folder = source / "folder.with.dots"
    folder.mkdir()
    (folder / "new.txt").touch()
    (target / folder.name).mkdir()
    (target / folder.name / "existing.txt").write_text("keep")
    result = move_paths([str(folder)], str(target))
    assert not result.errors
    assert (target / folder.name / "existing.txt").read_text() == "keep"
    assert (target / "folder.with.dots (2)" / "new.txt").is_file()


def test_same_directory_is_skipped(locations):
    _source, target = locations
    file = target / "already-here.txt"
    file.write_text("keep")
    result = move_paths([str(file)], str(target))
    assert not result.moved and not result.errors
    assert result.skipped == [str(file)]
    assert list(target.iterdir()) == [file]


def test_rejects_directory_into_itself_or_its_descendant(locations):
    source, _target = locations
    child = source / "child"
    child.mkdir()
    result = move_paths([str(source)], str(child))
    assert not result.moved and result.errors
    assert source.is_dir() and child.is_dir()


@pytest.mark.skipif(os.name == "nt", reason="Creating symlinks may require Windows developer mode")
def test_rejects_recursive_destination_through_symlink(locations, tmp_path):
    source, _target = locations
    child = source / "child"
    child.mkdir()
    link = tmp_path / "link"
    link.symlink_to(child, target_is_directory=True)
    result = move_paths([str(source)], str(link))
    assert result.errors and source.is_dir()


@pytest.mark.skipif(os.name == "nt", reason="Creating symlinks may require Windows developer mode")
def test_cross_device_moves_symlink_without_moving_its_target(locations, cross_device, tmp_path):
    source, target = locations
    real = tmp_path / "real.txt"
    real.write_text("keep target")
    link = source / "link"
    link.symlink_to(real)
    result = move_paths([str(link)], str(target))
    assert not result.errors
    assert not link.is_symlink()
    assert (target / "link").is_symlink()
    assert os.readlink(target / "link") == str(real)
    assert real.read_text() == "keep target"


def test_copy_failure_preserves_original_and_removes_staging(locations, cross_device, monkeypatch):
    source, target = locations
    file = source / "original.txt"
    file.write_text("original")

    def fail(_src, destination, *_args):
        destination.write_text("partial")
        raise OSError(errno.ENOSPC, "No space left")

    monkeypatch.setattr(file_moves, "_copy_tree", fail)
    result = move_paths([str(file)], str(target))
    assert result.errors and not result.moved
    assert file.read_text() == "original"
    assert list(target.iterdir()) == []


def test_cancel_mid_copy_preserves_original(locations, cross_device):
    source, target = locations
    file = source / "large.bin"
    file.write_bytes(b"x" * (3 * 1024 * 1024))
    cancel = threading.Event()

    def stop(value):
        if value.bytes_done:
            cancel.set()

    result = move_paths([str(file)], str(target), cancelled=cancel, progress=stop)
    assert result.cancelled and not result.moved
    assert file.stat().st_size == 3 * 1024 * 1024
    assert list(target.iterdir()) == []


def test_changed_source_is_preserved(locations, cross_device, monkeypatch):
    source, target = locations
    file = source / "changes.txt"
    file.write_text("before")
    native = file_moves._copy_tree

    def change_after_copy(*args):
        native(*args)
        file.write_text("changed during copy")

    monkeypatch.setattr(file_moves, "_copy_tree", change_after_copy)
    result = move_paths([str(file)], str(target))
    assert result.errors and not result.moved
    assert file.read_text() == "changed during copy"
    assert not list(target.iterdir())


def test_new_file_during_source_removal_is_not_deleted(locations, cross_device, monkeypatch):
    source, target = locations
    folder = source / "active-folder"
    folder.mkdir()
    (folder / "old.txt").write_text("copied")
    remove = file_moves._remove_copied_source

    def new_file(src, manifest):
        (src / "new.txt").write_text("must survive")
        remove(src, manifest)

    monkeypatch.setattr(file_moves, "_remove_copied_source", new_file)
    result = move_paths([str(folder)], str(target))
    assert result.errors
    assert (folder / "new.txt").read_text() == "must survive"
    assert (target / folder.name / "old.txt").read_text() == "copied"
    assert "Vollständige Kopie" in result.errors[0][1]


def test_failed_source_removal_keeps_complete_destination(locations, cross_device, monkeypatch):
    source, target = locations
    file = source / "file.txt"
    file.write_text("data")

    def no_permission(*_args):
        raise PermissionError("Source is read-only")

    monkeypatch.setattr(file_moves, "_remove_copied_source", no_permission)
    result = move_paths([str(file)], str(target))
    assert result.errors
    assert file.read_text() == (target / file.name).read_text() == "data"


def test_one_invalid_source_does_not_block_valid_sources(locations):
    source, target = locations
    file = source / "valid.txt"
    file.write_text("valid")
    result = move_paths([str(source / "missing.txt"), str(file)], str(target))
    assert len(result.errors) == 1 and len(result.moved) == 1
    assert (target / file.name).read_text() == "valid"


def test_empty_or_unavailable_destination_is_rejected(locations):
    source, target = locations
    file = source / "file.txt"
    file.touch()
    assert move_paths([str(file)], "").errors
    assert move_paths([str(file)], str(target / "missing")).errors
    assert file.exists()


def test_portable_fallback_preserves_conflicts_and_moves_folder(locations, monkeypatch):
    source, target = locations
    folder = source / "portable"
    folder.mkdir()
    (folder / "file.txt").write_text("portable content")
    (target / folder.name).mkdir()
    (target / folder.name / "existing.txt").write_text("keep")

    def unsupported(*_args):
        raise OSError(errno.ENOTSUP, "Exclusive rename unavailable")

    monkeypatch.setattr(file_moves, "_rename_noreplace", unsupported)
    result = move_paths([str(folder)], str(target))
    assert not result.errors and not folder.exists()
    assert (target / folder.name / "existing.txt").read_text() == "keep"
    assert (target / "portable (2)" / "file.txt").read_text() == "portable content"


@pytest.mark.parametrize("directory", [False, True])
def test_portable_fallback_removes_partial_target_when_cancelled(locations, monkeypatch, directory):
    source, target = locations
    item = source / "payload"
    if directory:
        item.mkdir()
    data_file = item / "file.txt" if directory else item
    data_file.write_text("complete payload")
    destination = target / item.name

    def unsupported(*_args):
        raise OSError(errno.ENOTSUP, "Exclusive rename unavailable")

    monkeypatch.setattr(file_moves, "_rename_noreplace", unsupported)
    cancel = threading.Event()

    def cancel_after_final_copy_starts(progress):
        if progress.bytes_done and destination.exists():
            cancel.set()

    result = move_paths(
        [str(item)], str(target), cancelled=cancel, progress=cancel_after_final_copy_starts,
    )
    assert result.cancelled and not result.moved and not result.errors
    assert data_file.read_text() == "complete payload"
    assert not list(target.iterdir())

    retry = move_paths([str(item)], str(target))
    assert retry.moved == [(str(item), str(destination))]


def test_portable_fallback_removes_partial_target_on_write_error(locations, monkeypatch):
    source, target = locations
    item = source / "payload"
    item.write_text("complete payload")
    destination = target / item.name
    fsync = os.fsync

    def unsupported(*_args):
        raise OSError(errno.ENOTSUP, "Exclusive rename unavailable")

    def fail_final_copy(fd):
        if destination.exists():
            raise OSError(errno.ENOSPC, "Test write error")
        return fsync(fd)

    monkeypatch.setattr(file_moves, "_rename_noreplace", unsupported)
    monkeypatch.setattr(file_moves.os, "fsync", fail_final_copy)
    result = move_paths([str(item)], str(target))

    assert not result.moved and "Test write error" in result.errors[0][1]
    assert item.read_text() == "complete payload"
    assert not list(target.iterdir())


def test_portable_fallback_keeps_externally_modified_target(locations, monkeypatch):
    source, target = locations
    item = source / "payload"
    item.write_text("original payload")
    destination = target / item.name

    def unsupported(*_args):
        raise OSError(errno.ENOTSUP, "Exclusive rename unavailable")

    monkeypatch.setattr(file_moves, "_rename_noreplace", unsupported)
    cancel = threading.Event()

    def modify_final_copy(progress):
        if progress.bytes_done and destination.exists():
            destination.write_text("changed by another process")
            cancel.set()

    result = move_paths([str(item)], str(target), cancelled=cancel, progress=modify_final_copy)

    assert result.cancelled and not result.moved
    assert "nicht vollständig aufgeräumt" in result.errors[0][1]
    assert item.read_text() == "original payload"
    assert destination.read_text() == "changed by another process"


def test_portable_fallback_keeps_foreign_children_but_removes_our_copy(locations, monkeypatch):
    source, target = locations
    item = source / "folder"
    item.mkdir()
    (item / "ours.txt").write_text("original file")
    destination = target / item.name

    def unsupported(*_args):
        raise OSError(errno.ENOTSUP, "Exclusive rename unavailable")

    monkeypatch.setattr(file_moves, "_rename_noreplace", unsupported)
    cancel = threading.Event()

    def add_foreign_child(progress):
        if progress.bytes_done and destination.is_dir():
            (destination / "foreign.txt").write_text("keep this")
            cancel.set()

    result = move_paths([str(item)], str(target), cancelled=cancel, progress=add_foreign_child)

    assert result.cancelled and not result.moved
    assert "nicht vollständig aufgeräumt" in result.errors[0][1]
    assert (item / "ours.txt").read_text() == "original file"
    assert list(destination.iterdir()) == [destination / "foreign.txt"]
    assert (destination / "foreign.txt").read_text() == "keep this"


@pytest.mark.skipif(os.name == "nt", reason="POSIX read-only directory permissions")
def test_failed_read_only_folder_copy_cleans_staging(locations, cross_device, monkeypatch):
    source, target = locations
    folder = source / "readonly"
    folder.mkdir()
    file = folder / "data.txt"
    file.write_text("before")
    folder.chmod(0o555)
    copy = file_moves._copy_tree

    def modified(*args):
        copy(*args)
        file.write_text("modified")

    monkeypatch.setattr(file_moves, "_copy_tree", modified)
    try:
        result = move_paths([str(folder)], str(target))
        assert result.errors and file.read_text() == "modified"
        assert not list(target.iterdir())
    finally:
        folder.chmod(0o755)


def test_service_is_asynchronous_and_reports_on_gui_thread(locations, qapp, monkeypatch):
    source, target = locations
    file = source / "async.txt"
    file.write_text("data")
    entered, release = threading.Event(), threading.Event()
    native = file_moves._move_one

    def slow_move(*args):
        entered.set()
        assert release.wait(5)
        return native(*args)

    monkeypatch.setattr(file_moves, "_move_one", slow_move)
    service = FileMoveService()
    results, heartbeat = [], []
    service.finished.connect(lambda job, result: results.append((job, result, QtCore.QThread.currentThread())))
    timer = QtCore.QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: heartbeat.append(True))
    timer.start()
    try:
        job = service.request([str(file)], str(target))
        wait_until(lambda: entered.is_set() and bool(heartbeat))
        assert not results
        release.set()
        wait_until(lambda: bool(results))
        assert results[0][0] == job and results[0][2] == qapp.thread()
        assert len(results[0][1].moved) == 1
        assert service._pool.maxThreadCount() == 1
    finally:
        release.set()
        timer.stop()
        service.shutdown()


@pytest.mark.skipif(os.name == "nt", reason="Uses a second Linux filesystem")
def test_real_cross_filesystem_move(locations):
    source, target = locations
    shared = Path("/dev/shm")
    if not shared.is_dir() or shared.stat().st_dev == source.stat().st_dev:
        pytest.skip("No separate writable tmpfs is available")
    with tempfile.TemporaryDirectory(prefix="toolbox-move-test-", dir=shared) as scratch:
        file = source / "cross-device.AppImage"
        file.write_bytes(b"real cross-device content")
        file.chmod(0o755)
        result = move_paths([str(file)], scratch)
        assert not result.errors
        assert not file.exists()
        copied = Path(scratch) / file.name
        assert copied.read_bytes() == b"real cross-device content"
        result = move_paths([str(copied)], str(target))
        assert not result.errors
        assert not copied.exists()
        assert (target / file.name).read_bytes() == b"real cross-device content"
