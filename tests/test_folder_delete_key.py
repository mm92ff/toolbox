"""Opt-in folder-tab Delete handling, settings lifetime, and actual OS trash."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from unittest.mock import patch

import pytest
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from app import constants
from app.domain.models import ToolboxEntry
from app.main_window import MainWindow
from app.window_manager import WindowManager
from test_folder_tab_context_menu import linked_tab
from test_folder_tabs import wait_until

@pytest.fixture
def window(tmp_path):
    app_name = f"FolderDelete-{uuid.uuid4().hex}"
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        instance = MainWindow(app_name, config_dir=tmp_path / "config")
    try:
        yield instance
    finally:
        instance._begin_shutdown()
        instance.close()
        instance.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        QtCore.QSettings(app_name, app_name).clear()


def select_files(window, ctx, paths):
    window.resize(820, 700)
    window.show()
    window.activateWindow()
    window.tab_widget.setCurrentWidget(ctx.page)
    view = ctx.folder_view
    wait_until(lambda: all(view.model.index(str(path)).isValid() for path in paths))
    wait_until(lambda: not view.list_view.visualRect(view.model.index(str(paths[-1]))).isEmpty())
    for index, path in enumerate(paths):
        point = view.tile_delegate.card_rect(view.list_view.visualRect(view.model.index(str(path)))).center()
        QtTest.QTest.mouseClick(
            view.list_view.viewport(), QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.KeyboardModifier.ControlModifier if index else QtCore.Qt.KeyboardModifier.NoModifier,
            point,
        )
    view.list_view.setFocus()
    wait_until(view.list_view.hasFocus)
    return view


def set_enabled(window, enabled):
    window.widgets[constants.WIDGET_FOLDER_DELETE_TO_TRASH_CHECKBOX].setChecked(enabled)
    window._apply_pending_settings()


def test_checkbox_is_in_system_folder_tabs_group_and_defaults_off(window, tmp_path):
    checkbox = window.widgets[constants.WIDGET_FOLDER_DELETE_TO_TRASH_CHECKBOX]
    assert not checkbox.isChecked()
    assert not window.current_folder_delete_to_trash()
    assert checkbox.parentWidget().title() == "Ordner-Tabs"
    sub_tabs = window.settings_tab.findChild(QtWidgets.QTabWidget)
    system = next(sub_tabs.widget(i) for i in range(sub_tabs.count()) if sub_tabs.tabText(i) == "System")
    assert system.isAncestorOf(checkbox)
    ctx, _root = linked_tab(window, tmp_path)
    assert not ctx.folder_view.delete_to_trash_enabled


def test_apply_tab_switch_restart_and_profile_roundtrip(window, tmp_path):
    ctx, _root = linked_tab(window, tmp_path)
    checkbox = window.widgets[constants.WIDGET_FOLDER_DELETE_TO_TRASH_CHECKBOX]
    window.tab_widget.setCurrentWidget(window.settings_tab)
    checkbox.setChecked(True)
    assert window._settings_dirty
    assert not window.current_folder_delete_to_trash()
    assert not ctx.folder_view.delete_to_trash_enabled
    window.tab_widget.setCurrentWidget(ctx.page)
    assert window.current_folder_delete_to_trash()
    assert ctx.folder_view.delete_to_trash_enabled
    assert not window._settings_dirty
    snapshot = window._build_ui_settings_snapshot()
    assert snapshot["system"]["folder_delete_to_trash"] is True
    stored = json.loads((window.config_dir / constants.UI_SETTINGS_FILENAME).read_text())
    assert stored["ui_settings"]["system"]["folder_delete_to_trash"] is True
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        restored = MainWindow(window.app_name, config_dir=window.config_dir)
    try:
        assert restored.current_folder_delete_to_trash()
        assert restored.widgets[constants.WIDGET_FOLDER_DELETE_TO_TRASH_CHECKBOX].isChecked()
        assert restored.toolbox_tabs[-1].folder_view.delete_to_trash_enabled
    finally:
        restored._begin_shutdown()
        restored.close()
        restored.deleteLater()
    set_enabled(window, False)
    assert not ctx.folder_view.delete_to_trash_enabled
    window._apply_imported_ui_settings(snapshot)
    window._persist_imported_ui_settings_json(snapshot)
    window._load_settings()
    window.refresh_all_canvases(apply_layout_only=True)
    assert window.current_folder_delete_to_trash()
    assert ctx.folder_view.delete_to_trash_enabled
    # Older profiles missing this optional key keep the feature disabled.
    window._apply_imported_ui_settings({"system": {}})
    window._persist_imported_ui_settings_json({"system": {}})
    window._load_settings()
    assert not window.current_folder_delete_to_trash()


def test_delete_uses_only_selected_file_and_folder_and_can_be_disabled(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    file = root / "selected.txt"
    file.touch()
    folder = root / "selected-folder"
    folder.mkdir()
    (root / "untouched.txt").touch()
    view = select_files(window, ctx, [file, folder])
    assert {Path(path) for path in view.list_view.selected_paths()} == {file, folder}
    with patch.object(view, "start_trash") as trash:
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        trash.assert_not_called()
        set_enabled(window, True)
        view = select_files(window, ctx, [file, folder])
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        assert trash.call_count == 1
        assert {Path(path) for path in trash.call_args.args[0]} == {file, folder}
        set_enabled(window, False)
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        assert trash.call_count == 1


@pytest.mark.parametrize("modifiers", [
    QtCore.Qt.KeyboardModifier.ShiftModifier,
    QtCore.Qt.KeyboardModifier.ControlModifier,
    QtCore.Qt.KeyboardModifier.AltModifier,
])
def test_modified_delete_and_backspace_do_not_trash(window, tmp_path, modifiers):
    ctx, root = linked_tab(window, tmp_path)
    file = root / "keep.txt"
    file.touch()
    set_enabled(window, True)
    view = select_files(window, ctx, [file])
    with patch.object(view, "start_trash") as trash:
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete, modifiers)
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Backspace)
        event = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Delete,
                               QtCore.Qt.KeyboardModifier.NoModifier, "", True, 2)
        QtWidgets.QApplication.sendEvent(view.list_view, event)
        trash.assert_not_called()
    assert file.exists()


def test_empty_selection_missing_folder_and_busy_operation_do_nothing(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    file = root / "keep.txt"
    file.touch()
    set_enabled(window, True)
    view = select_files(window, ctx, [file])
    with patch.object(view._move_service, "request_trash") as trash:
        view.list_view.clearSelection()
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        trash.assert_not_called()
        view.list_view.selectionModel().select(view.model.index(str(file)), QtCore.QItemSelectionModel.SelectionFlag.Select)
        view._move_job = "busy"
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        trash.assert_not_called()
        view._move_job = None
        file.unlink()
        root.rmdir()
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        trash.assert_not_called()


def test_delete_in_text_input_or_another_tab_keeps_folder_selection(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    file = root / "keep.txt"
    file.touch()
    set_enabled(window, True)
    view = select_files(window, ctx, [file])
    window.tab_widget.setCurrentWidget(window.settings_tab)
    field = window.widgets[constants.WIDGET_TILE_FRAME_COLOR_INPUT]
    sub_tabs = window.settings_tab.findChild(QtWidgets.QTabWidget)
    sub_tabs.setCurrentIndex(0)
    field.setFocus()
    wait_until(field.hasFocus)
    field.selectAll()
    with patch.object(view, "start_trash") as trash:
        QtTest.QTest.keyClick(field, QtCore.Qt.Key.Key_Delete)
        trash.assert_not_called()
        assert field.text() == ""
        # Even a stale key delivered directly to the hidden list has no effect.
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        trash.assert_not_called()
    assert file.exists()


def test_toolbox_delete_still_removes_only_reference(window, tmp_path):
    file = tmp_path / "keep.txt"
    file.write_text("original")
    ctx = window.toolbox_tabs[0]
    entry = ToolboxEntry(title="Keep", path=str(file))
    ctx.entries.append(entry)
    ctx.selected_ids.add(entry.entry_id)
    set_enabled(window, True)
    window.tab_widget.setCurrentWidget(ctx.page)
    QtTest.QTest.keyClick(window, QtCore.Qt.Key.Key_Delete)
    assert entry not in ctx.entries
    assert file.read_text() == "original"


def test_setting_syncs_to_existing_and_new_folder_tabs_in_other_windows(tmp_path, qapp):
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        manager = WindowManager("FolderDeleteSync", tmp_path / "config", parent=qapp)
        first = manager.create_window()
        second = manager.create_window()
    try:
        first._create_new_folder_tab()
        existing = second.toolbox_tabs[-1]
        assert not existing.folder_view.delete_to_trash_enabled
        set_enabled(first, True)
        assert second.current_folder_delete_to_trash()
        assert existing.folder_view.delete_to_trash_enabled
        new = second._create_new_folder_tab()
        assert new.folder_view.delete_to_trash_enabled
        set_enabled(first, False)
        assert not new.folder_view.delete_to_trash_enabled
        assert not existing.folder_view.delete_to_trash_enabled
    finally:
        manager.shutdown()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Uses an isolated Linux XDG trash; Windows Recycle Bin is checked by the native VM probe")
def test_real_delete_key_moves_selection_to_isolated_system_trash(tmp_path):
    script = '''
import sys, time
from pathlib import Path
from unittest.mock import patch
from PySide6 import QtCore, QtTest, QtWidgets
from app import constants
from app.main_window import MainWindow
root = Path(sys.argv[1])
(root / "xdg-data").mkdir(mode=0o700)
app = QtWidgets.QApplication([])
def wait(condition):
    end = time.monotonic() + 8
    while not condition():
        assert time.monotonic() < end, "Timeout"
        app.processEvents()
        time.sleep(.005)
with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
    window = MainWindow("DeleteIntegration", config_dir=root / "config")
try:
    source = root / "linked"
    source.mkdir()
    file = source / "file.txt"
    file.write_text("payload")
    folder = source / "folder"
    folder.mkdir()
    (folder / "child").write_text("child payload")
    untouched = source / "untouched.txt"
    untouched.write_text("keep")
    window.widgets[constants.WIDGET_FOLDER_DELETE_TO_TRASH_CHECKBOX].setChecked(True)
    window._apply_pending_settings()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(source))
    view = ctx.folder_view
    window.resize(820, 700)
    window.show()
    window.activateWindow()
    window.tab_widget.setCurrentWidget(ctx.page)
    wait(lambda: view.model.rowCount(view.list_view.rootIndex()) == 3)
    wait(lambda: not view.list_view.visualRect(view.model.index(str(file))).isEmpty())
    for i, path in enumerate((file, folder)):
        point = view.tile_delegate.card_rect(view.list_view.visualRect(view.model.index(str(path)))).center()
        QtTest.QTest.mouseClick(view.list_view.viewport(), QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.KeyboardModifier.ControlModifier if i else QtCore.Qt.KeyboardModifier.NoModifier, point)
    view.list_view.setFocus()
    wait(view.list_view.hasFocus)
    assert set(view.list_view.selected_paths()) == {str(file), str(folder)}
    results = []
    view._move_service.finished.connect(lambda job, result: results.append(result))
    QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
    wait(lambda: bool(results))
    assert not results[0].errors, results[0].errors
    assert len(results[0].moved) == 2
    assert not file.exists() and not folder.exists()
    assert untouched.read_text() == "keep"
    wait(lambda: view.model.rowCount(view.list_view.rootIndex()) == 1)
    for original, destination in results[0].moved:
        assert destination.startswith(str(root / "xdg-data")), destination
        item = Path(destination)
        assert item.exists()
        if item.is_dir():
            assert (item / "child").read_text() == "child payload"
        else:
            assert item.read_text() == "payload"
finally:
    window._begin_shutdown()
    window.close()
'''
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", XDG_DATA_HOME=str(tmp_path / "xdg-data"),
               XDG_CONFIG_HOME=str(tmp_path / "xdg-config"), XDG_CACHE_HOME=str(tmp_path / "xdg-cache"))
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
