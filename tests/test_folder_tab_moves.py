"""Drop handling moves temporary files through the real background service."""

from __future__ import annotations

from unittest.mock import patch
import threading

import pytest
from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import isValid

from app.main_window import MainWindow
from app.services import file_moves
from app.window_manager import WindowManager
from test_folder_tabs import names, wait_until


@pytest.fixture
def window(tmp_path):
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        instance = MainWindow("FolderMoveTest", config_dir=tmp_path / "config")
        yield instance
        instance._begin_shutdown()
        instance.close()
        instance.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def drop(widget, paths, actions=None):
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(str(p)) for p in paths])
    if actions is None:
        actions = QtCore.Qt.DropAction.CopyAction | QtCore.Qt.DropAction.MoveAction
    enter = QtGui.QDragEnterEvent(
        QtCore.QPoint(30, 30), actions, mime,
        QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(widget, enter)
    event = QtGui.QDropEvent(
        QtCore.QPointF(30, 30), actions, mime,
        QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(widget, event)
    return event


def linked_view(window, tmp_path):
    folder = tmp_path / "destination"
    folder.mkdir()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    window.resize(720, 640)
    window.show()
    QtWidgets.QApplication.processEvents()
    return ctx.folder_view, folder


def test_first_folder_drop_only_links_existing_folder(window, tmp_path):
    folder = tmp_path / "first-drop"
    folder.mkdir()
    (folder / "stay.txt").write_text("stay")
    ctx = window._create_new_folder_tab()
    event = drop(ctx.folder_view, [folder])
    assert event.isAccepted()
    assert ctx.folder_path == str(folder)
    assert folder.is_dir() and (folder / "stay.txt").read_text() == "stay"
    assert ctx.folder_view._move_job is None


def test_program_and_folder_drop_moves_real_items_and_updates_view(window, tmp_path):
    view, destination = linked_view(window, tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    program = source / "Test Programm.AppImage"
    marker = tmp_path / "program-was-executed"
    program.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    program.chmod(0o755)
    folder = source / "Ordner"
    folder.mkdir()
    (folder / "child.txt").write_text("inside")
    event = drop(view.list_view.viewport(), [program, folder])
    assert event.isAccepted()
    # The receiver performs the move. The source must not delete its payload
    # when the native drag returns while the worker is still running.
    assert event.dropAction() == QtCore.Qt.DropAction.CopyAction
    wait_until(lambda: view._move_job is None)
    assert not program.exists() and not folder.exists()
    assert (destination / program.name).is_file()
    assert (destination / folder.name / "child.txt").read_text() == "inside"
    assert not marker.exists()
    wait_until(lambda: names(view) == {program.name, folder.name})
    assert "2 Einträge verschoben" in view.move_label.text()
    assert not view.move_cancel_button.isVisible()


def test_drop_targets_current_subfolder(window, tmp_path):
    view, root = linked_view(window, tmp_path)
    child = root / "child"
    child.mkdir()
    view.show_directory(str(child))
    file = tmp_path / "incoming.txt"
    file.write_text("incoming")
    assert drop(view.list_view.viewport(), [file]).isAccepted()
    wait_until(lambda: view._move_job is None)
    assert (child / file.name).read_text() == "incoming"
    assert not (root / file.name).exists()
    assert view.folder_path == str(root)


def test_drop_renames_collision_without_overwriting(window, tmp_path):
    view, root = linked_view(window, tmp_path)
    file = tmp_path / "same.txt"
    file.write_text("incoming")
    (root / file.name).write_text("existing")
    assert drop(view.list_view.viewport(), [file]).isAccepted()
    wait_until(lambda: view._move_job is None)
    assert (root / "same.txt").read_text() == "existing"
    assert (root / "same (2).txt").read_text() == "incoming"


def test_failed_move_keeps_source_and_shows_details(window, tmp_path):
    view, root = linked_view(window, tmp_path)
    child = root / "child"
    child.mkdir()
    view.show_directory(str(child))
    assert drop(view.list_view.viewport(), [root]).isAccepted()
    wait_until(lambda: view._move_job is None)
    assert root.is_dir() and child.is_dir()
    assert "fehlgeschlagen" in view.move_label.text()
    assert "in sich selbst" in view.move_label.toolTip()
    assert view.move_status.isVisible()


def test_move_only_drag_is_rejected_without_deleting_source(window, tmp_path):
    view, _root = linked_view(window, tmp_path)
    file = tmp_path / "file.txt"
    file.touch()
    event = drop(view.list_view.viewport(), [file], QtCore.Qt.DropAction.MoveAction)
    assert not event.isAccepted()
    assert file.exists() and view._move_job is None


def test_drop_is_rejected_if_destination_is_unavailable(window, tmp_path):
    view, root = linked_view(window, tmp_path)
    root.rmdir()
    file = tmp_path / "file.txt"
    file.touch()
    assert not drop(view, [file]).isAccepted()
    assert file.exists() and view._move_job is None


def test_cancel_button_aborts_background_job_without_moving_source(window, tmp_path, monkeypatch):
    view, root = linked_view(window, tmp_path)
    source = tmp_path / "cancel.txt"
    source.write_text("keep original")
    entered, release = threading.Event(), threading.Event()
    native = file_moves._move_one

    def waiting(*args):
        entered.set()
        assert release.wait(5)
        return native(*args)

    monkeypatch.setattr(file_moves, "_move_one", waiting)
    try:
        assert drop(view.list_view.viewport(), [source]).isAccepted()
        wait_until(entered.is_set)
        assert view.move_status.isVisible() and view.move_cancel_button.isEnabled()
        view.move_cancel_button.click()
        assert not view.move_cancel_button.isEnabled()
        release.set()
        wait_until(lambda: view._move_job is None)
        assert source.read_text() == "keep original"
        assert not (root / source.name).exists()
        assert "abgebrochen" in view.move_label.text()
    finally:
        release.set()


def test_closing_other_window_keeps_shared_move_worker_alive(qapp, tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    native = file_moves._move_one

    def waiting(*args):
        entered.set()
        assert release.wait(5)
        return native(*args)

    monkeypatch.setattr(file_moves, "_move_one", waiting)
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        manager = WindowManager("SharedFileMoveTest", tmp_path / "config", parent=qapp)
        first = manager.create_window()
        second = manager.create_window()
    root = tmp_path / "destination"
    root.mkdir()
    source = tmp_path / "file.txt"
    source.write_text("move")
    try:
        ctx = second._create_new_folder_tab()
        second._bind_folder_tab(ctx, str(root))
        view = ctx.folder_view
        assert view._move_service is manager.file_move_service
        assert view.start_move([str(source)])
        wait_until(entered.is_set)
        first.close()
        assert not manager.file_move_service._closed
        release.set()
        wait_until(lambda: view._move_job is None)
        assert (root / source.name).read_text() == "move"
        assert not source.exists()
    finally:
        release.set()
        manager.shutdown()
        for instance in (first, second):
            if isValid(instance):
                instance.close()
                instance.deleteLater()
