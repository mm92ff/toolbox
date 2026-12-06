"""Folder-tab persistence, real filesystem notifications, and drop semantics."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from app.domain.models import ToolboxTabData
from app.main_window import MainWindow
from app.services.storage import load_toolbox_tabs
from app.ui.tabs.folder_tab import FolderTabView
from app.window_manager import WindowManager


def wait_until(predicate, timeout_ms: int = 5000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        QtWidgets.QApplication.processEvents()
        if predicate():
            return
        QtTest.QTest.qWait(20)
    assert predicate(), "Timed out waiting for the filesystem model"


def names(view: FolderTabView) -> set[str]:
    parent = view.list_view.rootIndex()
    return {
        view.model.fileName(view.model.index(row, 0, parent))
        for row in range(view.model.rowCount(parent))
    }


@pytest.fixture
def window(tmp_path):
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        instance = MainWindow("FolderTabTest", config_dir=tmp_path / "config")
        yield instance
        instance._begin_shutdown()
        instance.close()
        instance.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def drop_folder(view: FolderTabView, path: Path, actions=None):
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(str(path))])
    if actions is None:
        actions = QtCore.Qt.DropAction.CopyAction | QtCore.Qt.DropAction.MoveAction
    enter = QtGui.QDragEnterEvent(
        QtCore.QPoint(30, 30), actions, mime,
        QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(view, enter)
    event = QtGui.QDropEvent(
        QtCore.QPointF(30, 30), actions, mime,
        QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(view, event)
    return event


def test_folder_button_creates_empty_folder_tab_without_changing_plus(window):
    plus_index = window.tab_widget.indexOf(window._new_toolbox_tab_action_page)
    folder_index = window.tab_widget.indexOf(window._new_folder_tab_action_page)
    assert folder_index == plus_index + 1
    assert not window._new_folder_tab_button.icon().isNull()
    assert window._new_folder_tab_button.size() == window._new_toolbox_tab_button.size()
    window._new_folder_tab_button.click()
    ctx = window.current_toolbox_context()
    assert ctx.tab_kind == "folder"
    assert ctx.folder_path == ""
    assert ctx.folder_view.placeholder.text() == "Ordner hierher ziehen"
    assert not ctx.folder_view.watcher.directories()
    window._new_toolbox_tab_button.click()
    assert window.current_toolbox_context().tab_kind == "toolbox"


def test_folder_drop_links_and_persists_path_without_importing_files(window, tmp_path):
    folder = tmp_path / "Dateien mit Leerzeichen"
    folder.mkdir()
    (folder / "one.txt").write_text("one")
    ctx = window._create_new_folder_tab()
    event = drop_folder(ctx.folder_view, folder)
    assert event.isAccepted()
    assert event.dropAction() == QtCore.Qt.DropAction.CopyAction
    assert folder.is_dir()
    assert ctx.title == folder.name
    assert ctx.folder_path == str(folder)
    wait_until(lambda: names(ctx.folder_view) == {"one.txt"})
    assert not ctx.folder_view.model.fileIcon(
        ctx.folder_view.model.index(str(folder / "one.txt"))
    ).isNull()
    stored = load_toolbox_tabs(window.config_dir)[-1]
    assert stored.tab_kind == "folder"
    assert stored.folder_path == str(folder)
    assert stored.entries == []
    payload = json.loads((window.config_dir / "tools.json").read_text())
    assert payload["tabs"][-1]["entries"] == []


def test_model_receives_add_rename_delete_without_manual_refresh(window, tmp_path):
    folder = tmp_path / "watched"
    folder.mkdir()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    view = ctx.folder_view
    wait_until(lambda: view.model.index(str(folder)).isValid())
    model = view.model
    first = folder / "new.txt"
    first.write_text("added externally")
    wait_until(lambda: names(view) == {"new.txt"})
    renamed = first.with_name("renamed.txt")
    first.rename(renamed)
    wait_until(lambda: names(view) == {"renamed.txt"})
    renamed.unlink()
    wait_until(lambda: names(view) == set())
    assert view.model is model
    assert ctx.entries == []


def test_restores_folder_after_restart(window, tmp_path):
    folder = tmp_path / "restore"
    folder.mkdir()
    (folder / "before.txt").touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    tab_id = ctx.tab_id
    window._begin_shutdown()
    (folder / "after.txt").touch()
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        restored = MainWindow("FolderTabRestoreTest", config_dir=window.config_dir)
    try:
        ctx = next(ctx for ctx in restored.toolbox_tabs if ctx.tab_id == tab_id)
        assert ctx.tab_kind == "folder"
        assert ctx.folder_path == str(folder)
        wait_until(lambda: names(ctx.folder_view) == {"before.txt", "after.txt"})
    finally:
        restored._begin_shutdown()
        restored.close()
        restored.deleteLater()


def test_large_folder_uses_model_items_instead_of_a_widget_for_each_file(window, tmp_path):
    folder = tmp_path / "large"
    folder.mkdir()
    for number in range(2000):
        (folder / f"item-{number:04}.txt").touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    view = ctx.folder_view
    wait_until(lambda: view.model.rowCount(view.list_view.rootIndex()) == 2000)
    assert len(view.findChildren(QtWidgets.QWidget)) < 30
    assert view.list_view.layoutMode() == QtWidgets.QListView.LayoutMode.Batched
    assert ctx.canvas.surface._widgets == {}
    assert window._pending_size_request is None


def test_navigation_keeps_linked_root_and_opens_files(window, tmp_path):
    folder = tmp_path / "root"
    child = folder / "child"
    child.mkdir(parents=True)
    file = child / "inside.txt"
    file.touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    view = ctx.folder_view
    wait_until(lambda: names(view) == {"child"})
    view._activate(view.model.index(str(child)))
    wait_until(lambda: names(view) == {"inside.txt"})
    assert ctx.folder_path == str(folder)
    with patch.object(window, "_launch_entry") as launch:
        view._activate(view.model.index(str(file)))
        assert Path(launch.call_args.args[1].path) == file
    view.back_button.click()
    wait_until(lambda: names(view) == {"child"})
    assert not view.back_button.isEnabled()


def test_missing_folder_is_preserved_and_reappears_automatically(window, tmp_path):
    folder = tmp_path / "temporarily-missing"
    ctx = window._create_new_folder_tab()
    # Simulate restoring a link to an unplugged device / deleted folder.
    ctx.folder_path = str(folder)
    window._configure_folder_tab(ctx)
    view = ctx.folder_view
    assert view.stack.currentWidget() is view.placeholder
    assert "nicht verfügbar" in view.placeholder.text()
    folder.mkdir()
    (folder / "back.txt").touch()
    wait_until(lambda: view.stack.currentWidget() is view.list_view)
    wait_until(lambda: names(view) == {"back.txt"})
    (folder / "back.txt").unlink()
    folder.rmdir()
    wait_until(lambda: view.stack.currentWidget() is view.placeholder)
    assert ctx.folder_path == str(folder)
    folder.mkdir()
    (folder / "again.txt").touch()
    wait_until(lambda: view.stack.currentWidget() is view.list_view)
    wait_until(lambda: names(view) == {"again.txt"})


@pytest.mark.parametrize("nested", [False, True])
def test_folder_replaced_at_same_path_loads_new_contents(window, tmp_path, nested):
    root = tmp_path / "root"
    folder = root / "parent" / "linked" if nested else root
    folder.mkdir(parents=True)
    (folder / "old.txt").touch()
    replacement = folder.with_name("replacement")
    replacement.mkdir()
    (replacement / "current.txt").touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(root))
    view = ctx.folder_view
    if nested:
        view.show_directory(str(folder))
    wait_until(lambda: names(view) == {"old.txt"})

    folder.rename(folder.with_name("previous"))
    replacement.rename(folder)
    wait_until(lambda: names(view) == {"current.txt"})

    (folder / "added.txt").touch()
    wait_until(lambda: names(view) == {"current.txt", "added.txt"})
    assert view.current_path == str(folder)


def test_rejects_move_only_and_file_drops(window, tmp_path):
    folder = tmp_path / "no-move"
    folder.mkdir()
    ctx = window._create_new_folder_tab()
    event = drop_folder(ctx.folder_view, folder, QtCore.Qt.DropAction.MoveAction)
    assert not event.isAccepted()
    assert ctx.folder_path == ""
    file = tmp_path / "not-a-folder.txt"
    file.touch()
    event = drop_folder(ctx.folder_view, file)
    assert not event.isAccepted()
    assert ctx.folder_path == ""


def test_deleting_folder_tab_stops_watches_and_undo_restores_link(window, tmp_path):
    folder = tmp_path / "delete-tab"
    folder.mkdir()
    (folder / "kept.txt").touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    view = ctx.folder_view
    with patch.object(
        QtWidgets.QMessageBox, "question", return_value=QtWidgets.QMessageBox.StandardButton.Yes
    ):
        window._delete_toolbox_tab(ctx)
    assert view.watcher.directories() == []
    assert folder.is_dir()
    window._undo_last_toolbox_change()
    restored = next(c for c in window.toolbox_tabs if c.tab_id == ctx.tab_id)
    assert restored.folder_path == str(folder)
    wait_until(lambda: names(restored.folder_view) == {"kept.txt"})


def test_link_sync_and_undo_across_windows(qapp, tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        manager = WindowManager("SharedFolderTabsTest", tmp_path / "config", parent=qapp)
        first = manager.create_window()
        second = manager.create_window()
    try:
        ctx = first._create_new_folder_tab()
        peer = next(c for c in second.toolbox_tabs if c.tab_id == ctx.tab_id)
        assert peer.tab_kind == "folder"
        first._bind_folder_tab(ctx, str(folder))
        assert peer.folder_path == str(folder)
        (folder / "shared.txt").touch()
        wait_until(lambda: names(ctx.folder_view) == {"shared.txt"})
        wait_until(lambda: names(peer.folder_view) == {"shared.txt"})
        second._undo_last_toolbox_change()
        assert ctx.folder_path == peer.folder_path == ""
        assert not ctx.folder_view.watcher.directories()
        assert not peer.folder_view.watcher.directories()
        first._redo_last_toolbox_change()
        assert ctx.folder_path == peer.folder_path == str(folder)
        wait_until(lambda: names(ctx.folder_view) == {"shared.txt"})
    finally:
        manager.shutdown()
        for window in (first, second):
            window.close()
            window.deleteLater()


def test_old_tabs_keep_default_type_and_unknown_types_are_rejected():
    normal = ToolboxTabData.from_dict({"title": "Old tab", "entries": []})
    assert normal.tab_kind == "toolbox"
    assert "tab_kind" not in normal.to_dict()
    with pytest.raises(ValueError, match="Unsupported tab kind"):
        ToolboxTabData.from_dict({"title": "Invalid", "tab_kind": "unknown"})


def test_cards_share_toolbox_metrics_and_appearance_settings(window, tmp_path):
    from app.canvas.layout_engine import build_tile_metrics

    file = tmp_path / "Tool.txt"
    file.touch()
    normal = window.toolbox_tabs[0]
    window.add_tool_paths(normal, [str(file)])
    ctx = window._create_new_folder_tab()
    delegate = ctx.folder_view.tile_delegate
    normal_tile = next(iter(normal.canvas.surface._widgets.values()))
    assert delegate.metrics == normal_tile._metrics
    with (
        patch.object(window, "current_icon_size", return_value=96),
        patch.object(window, "current_tile_font_auto", return_value=False),
        patch.object(window, "current_tile_font_size", return_value=15),
        patch.object(window, "current_grid_spacing_x", return_value=37),
        patch.object(window, "current_grid_spacing_y", return_value=29),
        patch.object(window, "current_tile_frame_enabled", return_value=False),
        patch.object(window, "current_tile_frame_color", return_value="#112233"),
        patch.object(window, "current_tile_highlight_color", return_value="#bb4455"),
        patch.object(window, "current_folder_show_file_count", return_value=False),
    ):
        window.refresh_all_canvases(apply_layout_only=True)
    assert delegate.metrics == build_tile_metrics(96, 15)
    assert ctx.folder_view.list_view.gridSize() == QtCore.QSize(
        delegate.metrics.tile_width + 37, delegate.metrics.tile_height + 29
    )
    assert not delegate.frame_enabled
    assert delegate.frame_color.name() == "#112233"
    assert delegate.highlight_color.name() == "#bb4455"
    assert not delegate.show_folder_count


def test_folder_cards_extract_embedded_appimage_icon_in_background(window, tmp_path):
    from test_appimage_icons import _build_appimage_fixture

    appimage, marker, _offset = _build_appimage_fixture(tmp_path)
    window._appimage_icon_service._cache_dir = tmp_path / "icon-cache"
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(tmp_path))
    view = ctx.folder_view
    window.resize(720, 640)
    window.show()
    wait_until(lambda: view.model.index(str(appimage)).isValid())
    index = view.model.index(str(appimage))
    view.tile_pixmap(index, 72, 1.0)
    wait_until(lambda: str(appimage) in view._tile_icons and (
        view._tile_icons[str(appimage)].pixmap(32, 32).toImage().pixelColor(16, 16)
        == QtGui.QColor("#2678d4")
    ))
    assert view.tile_pixmap(index, 72, 1.0).toImage().pixelColor(36, 36) == QtGui.QColor("#2678d4")
    assert view.tile_title(index) == "Static Fixture"
    assert not marker.exists()


def test_visible_folder_count_updates_and_unwatched_tabs_release_watches(window, tmp_path):
    folder = tmp_path / "root"
    child = folder / "child"
    child.mkdir(parents=True)
    (child / "one.txt").touch()
    (child / ".hidden").touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    window.resize(720, 640)
    window.show()
    view = ctx.folder_view
    wait_until(lambda: names(view) == {"child"})
    index = view.model.index(str(child))
    wait_until(lambda: view.tile_folder_count(index) == "1 Element")
    wait_until(lambda: str(child) in view.count_watcher.directories())
    (child / "two.txt").touch()
    wait_until(lambda: view.tile_folder_count(index) == "2 Elemente")
    window.tab_widget.setCurrentWidget(window.toolbox_tabs[0].page)
    wait_until(lambda: not view.count_watcher.directories())
    (child / "three.txt").touch()
    window.tab_widget.setCurrentWidget(ctx.page)
    wait_until(lambda: view.tile_folder_count(index) == "3 Elemente")


def test_visible_links_share_target_watch_and_refresh_counts(window, tmp_path, create_symlink):
    folder = tmp_path / "linked"
    folder.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    first = target / "first.txt"
    first.touch()
    aliases = [folder / "alias-a", folder / "alias-b"]
    for alias in aliases:
        create_symlink(alias, target, target_is_directory=True)

    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    window.resize(720, 640)
    window.show()
    view = ctx.folder_view
    wait_until(lambda: names(view) == {p.name for p in aliases})
    indexes = [view.model.index(str(alias)) for alias in aliases]

    def counts():
        return [view.tile_folder_count(index) for index in indexes]

    wait_until(lambda: counts() == ["1 Element", "1 Element"])
    wait_until(lambda: {Path(path) for path in view.count_watcher.directories()} == {target})
    (target / "second.txt").touch()
    wait_until(lambda: counts() == ["2 Elemente", "2 Elemente"])
    first.unlink()
    wait_until(lambda: counts() == ["1 Element", "1 Element"])


def test_small_system_icons_scale_to_card_size_and_hidpi(window, tmp_path):
    folder = tmp_path / "icons"
    folder.mkdir()
    file = folder / "file.bin"
    file.touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    view = ctx.folder_view
    wait_until(lambda: view.model.index(str(file)).isValid())
    source = QtGui.QPixmap(16, 16)
    source.fill(QtGui.QColor("#ee2211"))
    with patch("app.ui.tabs.folder_tab.desktop_icon_for_path", return_value=QtGui.QIcon(source)):
        pixmap = view.tile_pixmap(view.model.index(str(file)), 72, 2.0)
    assert pixmap.size() == QtCore.QSize(144, 144)
    assert pixmap.devicePixelRatio() == 2.0
    assert pixmap.deviceIndependentSize() == QtCore.QSizeF(72, 72)


def test_card_selection_changes_background_without_creating_file_widgets(window, tmp_path):
    folder = tmp_path / "selection"
    folder.mkdir()
    file = folder / "file.txt"
    file.touch()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    window.resize(720, 640)
    window.show()
    view = ctx.folder_view
    wait_until(lambda: names(view) == {"file.txt"})
    index = view.model.index(str(file))
    QtTest.QTest.qWait(30)
    rect = view.list_view.visualRect(index)
    point = rect.topLeft() + QtCore.QPoint(10, 10)
    before = view.list_view.viewport().grab().toImage().pixelColor(point)
    view.list_view.selectionModel().select(
        index, QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect
    )
    QtWidgets.QApplication.processEvents()
    after = view.list_view.viewport().grab().toImage().pixelColor(point)
    assert before != after
    assert len(view.findChildren(QtWidgets.QWidget)) < 30
