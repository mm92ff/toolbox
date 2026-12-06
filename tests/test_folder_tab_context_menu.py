"""Background menus for linked folders, including real context-menu events."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from app.features.entries.controller_context_menu import show_canvas_background_context_menu
from app.main_window import MainWindow
from app.services.storage import load_toolbox_tabs
from test_folder_tabs import wait_until


@pytest.fixture
def window(tmp_path):
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        instance = MainWindow("FolderMenuTest", config_dir=tmp_path / "config")
        yield instance
        instance._begin_shutdown()
        instance.close()
        instance.deleteLater()
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def capture_menu(menus, action_text=None):
    native_menu = QtWidgets.QMenu

    class CapturedMenu:
        def __init__(self, parent):
            self.menu = native_menu(parent)

        def __getattr__(self, name):
            return getattr(self.menu, name)

        def exec(self, _pos):
            menus.append(self.menu)
            return next((a for a in self.menu.actions() if a.text() == action_text), None)

    return patch.object(QtWidgets, "QMenu", new=CapturedMenu)


def open_menu(window, ctx, action=None):
    menus = []
    with capture_menu(menus, action):
        show_canvas_background_context_menu(window, ctx, QtCore.QPoint(), QtCore.QPoint())
    return {a.text(): a for a in menus[-1].actions() if not a.isSeparator()}


def linked_tab(window, tmp_path):
    folder = tmp_path / "linked"
    folder.mkdir()
    ctx = window._create_new_folder_tab()
    window._bind_folder_tab(ctx, str(folder))
    return ctx, folder


def test_menu_keeps_toolbox_actions_and_disables_manual_layout_actions(window, tmp_path):
    normal = open_menu(window, window.toolbox_tabs[0])
    ctx, _folder = linked_tab(window, tmp_path)
    actions = open_menu(window, ctx)
    assert set(actions) == set(normal) | {"Ordner im Dateimanager öffnen"}
    for name in ("Add Section", "Insert Row Below", "Insert Row Above"):
        assert normal[name].isEnabled()
        assert not actions[name].isEnabled()
    for name in ("Alphabetisch sortieren (A-Z)", "Nach Typ sortieren", "Set Tab Background Color..."):
        assert actions[name].isEnabled()
    assert actions["Ordner im Dateimanager öffnen"].isEnabled()
    assert not actions["Reset Tab Background Color"].isEnabled()


def test_open_folder_uses_current_subfolder_in_system_file_manager(window, tmp_path):
    ctx, folder = linked_tab(window, tmp_path)
    child = folder / "unterordner"
    child.mkdir()
    ctx.folder_view.show_directory(str(child))
    with patch(
        "app.features.entries.controller_context_menu.open_directory_in_os", return_value=True
    ) as opener:
        open_menu(window, ctx, "Ordner im Dateimanager öffnen")
    opener.assert_called_once_with(str(child))
    assert ctx.folder_path == str(folder)


def test_open_folder_disabled_without_link_or_when_folder_disappears(window, tmp_path):
    ctx = window._create_new_folder_tab()
    assert not open_menu(window, ctx)["Ordner im Dateimanager öffnen"].isEnabled()
    folder = tmp_path / "disappears"
    folder.mkdir()
    window._bind_folder_tab(ctx, str(folder))
    folder.rmdir()
    with patch("app.features.entries.controller_context_menu.open_directory_in_os") as opener:
        actions = open_menu(window, ctx, "Ordner im Dateimanager öffnen")
    assert not actions["Ordner im Dateimanager öffnen"].isEnabled()
    opener.assert_not_called()


def test_open_folder_failure_is_reported(window, tmp_path):
    ctx, _folder = linked_tab(window, tmp_path)
    with patch(
        "app.features.entries.controller_context_menu.open_directory_in_os", return_value=False
    ):
        open_menu(window, ctx, "Ordner im Dateimanager öffnen")
    assert "konnte nicht" in window.status.currentMessage()


def test_sort_mode_persists_and_does_not_modify_directory_contents(window, tmp_path):
    ctx, folder = linked_tab(window, tmp_path)
    (folder / "z.csv").write_text("csv")
    (folder / "a.txt").write_text("text")
    view = ctx.folder_view
    wait_until(lambda: view.model.rowCount(view.list_view.rootIndex()) == 2)
    with patch.object(view.model, "sort", wraps=view.model.sort) as sort:
        open_menu(window, ctx, "Nach Typ sortieren")
    sort.assert_called_once_with(2, QtCore.Qt.SortOrder.AscendingOrder)
    assert ctx.folder_sort_mode == view.sort_mode == "type"
    assert load_toolbox_tabs(window.config_dir)[-1].folder_sort_mode == "type"
    with patch.object(QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
        restored = MainWindow("FolderMenuRestoreTest", config_dir=window.config_dir)
    try:
        assert restored.toolbox_tabs[-1].folder_sort_mode == "type"
        assert restored.toolbox_tabs[-1].folder_view.sort_mode == "type"
    finally:
        restored._begin_shutdown()
        restored.close()
        restored.deleteLater()
    # Reconcile a restored snapshot through the normal undo/import/sync path.
    window._apply_toolbox_state_dicts(window._collect_toolbox_state_dicts())
    assert window.toolbox_tabs[-1].folder_view.sort_mode == "type"
    open_menu(window, ctx, "Alphabetisch sortieren (A-Z)")
    assert ctx.folder_sort_mode == view.sort_mode == "name"
    wait_until(lambda: view.model.fileName(view.model.index(0, 0, view.list_view.rootIndex())) == "a.txt")
    assert {p.name: p.read_text() for p in folder.iterdir()} == {"z.csv": "csv", "a.txt": "text"}


def test_background_color_can_be_set_and_reset_from_folder_menu(window, tmp_path):
    ctx, _folder = linked_tab(window, tmp_path)
    with patch.object(QtWidgets.QColorDialog, "getColor", return_value=QtGui.QColor("#224466")):
        open_menu(window, ctx, "Set Tab Background Color...")
    assert ctx.background_color == "#224466"
    assert ctx.folder_view.list_view.viewport().autoFillBackground()
    assert ctx.folder_view.list_view.palette().color(QtGui.QPalette.ColorRole.Base).name() == "#224466"
    assert load_toolbox_tabs(window.config_dir)[-1].background_color == "#224466"
    assert open_menu(window, ctx)["Reset Tab Background Color"].isEnabled()
    open_menu(window, ctx, "Reset Tab Background Color")
    assert ctx.background_color == ""
    assert not ctx.folder_view.list_view.viewport().autoFillBackground()
    assert load_toolbox_tabs(window.config_dir)[-1].background_color == ""


def test_context_menu_distinguishes_background_gap_and_card(window, tmp_path):
    ctx, folder = linked_tab(window, tmp_path)
    file = folder / "entry.txt"
    file.touch()
    window.resize(720, 640)
    window.show()
    view = ctx.folder_view
    wait_until(lambda: view.model.index(str(file)).isValid())
    wait_until(lambda: not view.list_view.visualRect(view.model.index(str(file))).isEmpty())
    viewport = view.list_view.viewport()
    menus = []

    def click(pos):
        event = QtGui.QContextMenuEvent(
            QtGui.QContextMenuEvent.Reason.Mouse, pos, viewport.mapToGlobal(pos)
        )
        QtWidgets.QApplication.sendEvent(viewport, event)

    with capture_menu(menus):
        click(viewport.rect().bottomRight() - QtCore.QPoint(5, 5))
        assert len(menus) == 1
        rect = view.tile_delegate.card_rect(view.list_view.visualRect(view.model.index(str(file))))
        click(rect.center())
        assert len(menus) == 2
        assert "Umbenennen …" in {a.text() for a in menus[-1].actions()}
        click(QtCore.QPoint(rect.right() + 5, rect.center().y()))
        assert len(menus) == 3
        assert "Set Tab Background Color..." in {a.text() for a in menus[-1].actions()}


def test_context_menu_also_opens_in_unlinked_folder_tab(window):
    ctx = window._create_new_folder_tab()
    window.show()
    view = ctx.folder_view
    QtWidgets.QApplication.processEvents()
    point = view.stack.rect().center()
    event = QtGui.QContextMenuEvent(
        QtGui.QContextMenuEvent.Reason.Mouse, point, view.stack.mapToGlobal(point)
    )
    menus = []
    with capture_menu(menus):
        QtWidgets.QApplication.sendEvent(view.stack, event)
    assert len(menus) == 1
