"""Outgoing URI drags exercised with real filesystem targets and drop receivers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from shiboken6 import isValid

from app.main_window import MainWindow
from test_folder_tabs import names, wait_until


@pytest.fixture
def window(tmp_path):
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        instance = MainWindow("FolderDragOutTest", config_dir=tmp_path / "config")
        yield instance
        instance._begin_shutdown()
        instance.close()
        instance.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def source(window, tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    file = root / "ä #50%.txt"
    file.write_text("file content")
    folder = root / "Unterordner"
    folder.mkdir()
    (folder / "inside.txt").write_text("folder content")
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(root))
    window.resize(720, 640)
    window.show()
    view = ctx.folder_view
    wait_until(lambda: names(view) == {file.name, folder.name})
    select(view, [file, folder])
    return view, root, file, folder


def select(view, paths):
    selection = view.list_view.selectionModel()
    selection.clearSelection()
    for path in paths:
        selection.select(view.model.index(str(path)), QtCore.QItemSelectionModel.SelectionFlag.Select)


def run_drag(view, monkeypatch, receive, supported=None, initiate=None):
    instances = []

    class Drag:
        def __init__(self, widget):
            self.source = widget
            self.mime = None
            self.disposed = False
            instances.append(self)

        def setMimeData(self, mime):
            self.mime = mime

        def setPixmap(self, pixmap):
            self.pixmap = pixmap

        def setHotSpot(self, point):
            self.hotspot = point

        def exec(self, actions, default):
            self.actions, self.default = actions, default
            return receive(self)

        def deleteLater(self):
            self.disposed = True

    monkeypatch.setattr(QtGui, "QDrag", Drag)
    if initiate is None:
        view.list_view.startDrag(supported if supported is not None else view.model.supportedDragActions())
    else:
        initiate()
    return instances


def deliver(mime, widget, actions):
    enter = QtGui.QDragEnterEvent(
        QtCore.QPoint(30, 30), actions, mime, QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.ShiftModifier,
    )
    QtWidgets.QApplication.sendEvent(widget, enter)
    event = QtGui.QDropEvent(
        QtCore.QPointF(30, 30), actions, mime, QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.ShiftModifier,
    )
    assert event.proposedAction() == QtCore.Qt.DropAction.MoveAction
    QtWidgets.QApplication.sendEvent(widget, event)
    return event


def test_drag_exports_multiple_urls_and_defaults_to_move(source, monkeypatch):
    view, _root, file, folder = source
    instances = run_drag(view, monkeypatch, lambda _drag: QtCore.Qt.DropAction.IgnoreAction)
    assert len(instances) == 1
    drag = instances[0]
    assert drag.source is view.list_view
    assert drag.default == QtCore.Qt.DropAction.MoveAction
    assert drag.actions == (QtCore.Qt.DropAction.CopyAction | QtCore.Qt.DropAction.MoveAction)
    assert drag.mime.hasFormat("text/uri-list")
    assert {Path(url.toLocalFile()) for url in drag.mime.urls()} == {file, folder}
    assert "%23" in bytes(drag.mime.data("text/uri-list")).decode()
    assert not drag.disposed


def test_external_file_model_moves_items_and_source_view_updates(source, tmp_path, monkeypatch):
    view, _root, file, folder = source
    target = tmp_path / "external-file-manager"
    target.mkdir()
    receiver = QtWidgets.QFileSystemModel()
    receiver.setReadOnly(False)
    parent = receiver.setRootPath(str(target))

    def receive(drag):
        assert receiver.dropMimeData(drag.mime, drag.default, -1, -1, parent)
        return drag.default

    run_drag(view, monkeypatch, receive)
    assert not file.exists() and not folder.exists()
    assert (target / file.name).read_text() == "file content"
    assert (target / folder.name / "inside.txt").read_text() == "folder content"
    wait_until(lambda: names(view) == set())


def test_explicit_external_copy_keeps_original(source, tmp_path, monkeypatch):
    view, _root, file, _folder = source
    select(view, [file])
    target = tmp_path / "copy-target"
    target.mkdir()
    receiver = QtWidgets.QFileSystemModel()
    receiver.setReadOnly(False)
    parent = receiver.setRootPath(str(target))

    def receive(drag):
        assert receiver.dropMimeData(drag.mime, QtCore.Qt.DropAction.CopyAction, -1, -1, parent)
        return QtCore.Qt.DropAction.CopyAction

    run_drag(view, monkeypatch, receive)
    assert file.read_text() == (target / file.name).read_text() == "file content"


@pytest.mark.parametrize("action", [
    QtCore.Qt.DropAction.IgnoreAction, QtCore.Qt.DropAction.CopyAction, QtCore.Qt.DropAction.MoveAction,
])
def test_drag_result_alone_never_removes_source(source, monkeypatch, action):
    view, _root, file, folder = source
    # A receiver owns filesystem operations. Its action return value is not
    # sufficient evidence for us to delete the originals a second time.
    run_drag(view, monkeypatch, lambda _drag: action)
    assert file.read_text() == "file content"
    assert (folder / "inside.txt").read_text() == "folder content"


def test_drag_into_another_folder_tab_moves_files(source, window, tmp_path, monkeypatch):
    view, _root, file, folder = source
    target = tmp_path / "target-tab"
    target.mkdir()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(target))

    def receive(drag):
        event = deliver(drag.mime, ctx.folder_view.list_view.viewport(), drag.actions)
        assert event.isAccepted()
        assert event.dropAction() == QtCore.Qt.DropAction.CopyAction
        return event.dropAction()

    run_drag(view, monkeypatch, receive)
    wait_until(lambda: ctx.folder_view._move_job is None)
    assert not file.exists() and not folder.exists()
    assert (target / file.name).read_text() == "file content"
    assert (target / folder.name / "inside.txt").read_text() == "folder content"
    wait_until(lambda: names(view) == set())


def test_drag_into_normal_toolbox_keeps_files_and_adds_references(source, window, monkeypatch):
    view, _root, file, folder = source
    target = window.toolbox_tabs[0]

    def receive(drag):
        event = deliver(drag.mime, target.canvas.viewport(), drag.actions)
        assert event.isAccepted()
        assert event.dropAction() == QtCore.Qt.DropAction.CopyAction
        return event.dropAction()

    run_drag(view, monkeypatch, receive)
    assert {entry.path for entry in target.entries} == {str(file), str(folder)}
    assert file.read_text() == "file content"
    assert (folder / "inside.txt").read_text() == "folder content"


def test_copy_only_source_falls_back_to_copy_and_link_only_is_ignored(source, monkeypatch):
    view, _root, _file, _folder = source
    instances = run_drag(
        view, monkeypatch, lambda _drag: QtCore.Qt.DropAction.IgnoreAction,
        supported=QtCore.Qt.DropAction.CopyAction,
    )
    assert instances[0].default == QtCore.Qt.DropAction.CopyAction
    assert not run_drag(
        view, monkeypatch, lambda _drag: QtCore.Qt.DropAction.IgnoreAction,
        supported=QtCore.Qt.DropAction.LinkAction,
    )


def test_busy_tab_does_not_start_an_outgoing_drag(source, monkeypatch):
    view, _root, _file, _folder = source
    view._move_job = "busy"
    try:
        assert not run_drag(view, monkeypatch, lambda _drag: QtCore.Qt.DropAction.IgnoreAction)
    finally:
        view._move_job = None


def test_invisible_selection_from_parent_folder_is_not_exported(source):
    view, _root, file, folder = source
    view.show_directory(str(folder))
    select(view, [file])
    assert view.list_view.drag_mime_data() is None


def test_drag_cannot_start_from_the_empty_gap_between_cards(source, monkeypatch):
    view, _root, file, _folder = source
    index = view.model.index(str(file))
    rect = view.tile_delegate.card_rect(view.list_view.visualRect(index))
    viewport = view.list_view.viewport()
    gap = QtCore.QPoint(rect.right() + 3, rect.center().y())
    QtTest.QTest.mousePress(viewport, QtCore.Qt.MouseButton.LeftButton, pos=gap)
    assert not run_drag(view, monkeypatch, lambda _drag: QtCore.Qt.DropAction.IgnoreAction)
    QtTest.QTest.mouseRelease(viewport, QtCore.Qt.MouseButton.LeftButton, pos=gap)
    QtTest.QTest.mousePress(viewport, QtCore.Qt.MouseButton.LeftButton, pos=rect.center())
    assert run_drag(view, monkeypatch, lambda _drag: QtCore.Qt.DropAction.IgnoreAction)
    QtTest.QTest.mouseRelease(viewport, QtCore.Qt.MouseButton.LeftButton, pos=rect.center())


def test_mouse_drag_uses_outgoing_move_implementation(source, monkeypatch):
    view, _root, file, _folder = source
    viewport = view.list_view.viewport()
    index = view.model.index(str(file))
    rect = view.tile_delegate.card_rect(view.list_view.visualRect(index))
    origin = rect.center()
    destination = origin + QtCore.QPoint(QtWidgets.QApplication.startDragDistance() + 20, 0)

    def gesture():
        QtTest.QTest.mousePress(viewport, QtCore.Qt.MouseButton.LeftButton, pos=origin)
        move = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseMove, QtCore.QPointF(destination),
            QtCore.QPointF(viewport.mapToGlobal(destination)), QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, move)
        QtTest.QTest.mouseRelease(viewport, QtCore.Qt.MouseButton.LeftButton, pos=destination)

    instances = run_drag(
        view, monkeypatch, lambda _drag: QtCore.Qt.DropAction.IgnoreAction, initiate=gesture
    )
    assert len(instances) == 1
    assert instances[0].default == QtCore.Qt.DropAction.MoveAction
    assert file.exists()


def test_real_payload_survives_until_delayed_external_receiver_reads_it(source, monkeypatch):
    view, _root, file, folder = source
    native_drag = QtGui.QDrag
    instances = []

    class DelayedDrag:
        def __init__(self, widget):
            self.native = native_drag(widget)
            instances.append(self)

        def __getattr__(self, name):
            return getattr(self.native, name)

        def exec(self, _actions, default):
            # On X11 the native loop can return before another process asks
            # for the URI list. Keep actual Qt-owned MIME data for that request.
            return default

    monkeypatch.setattr(QtGui, "QDrag", DelayedDrag)
    view.list_view.startDrag(view.model.supportedDragActions())
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert len(instances) == 1
    assert isValid(instances[0].native), "Drag was freed before an external data request"
    assert {Path(url.toLocalFile()) for url in instances[0].native.mimeData().urls()} == {file, folder}
