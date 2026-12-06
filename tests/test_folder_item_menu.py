"""Real file actions and selection behavior for folder-card context menus."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6 import QtCore, QtTest, QtWidgets

from app.features.entries.folder_context_menu import show_folder_item_context_menu
from app.services.file_moves import MoveResult, rename_path, trash_paths
from app.ui.dialogs.file_properties_dialog import FilePropertiesDialog
from test_folder_tab_context_menu import capture_menu, linked_tab, window as folder_window
from test_folder_tabs import wait_until

window = folder_window


def item_menu(window, ctx, paths, action=None):
    menus = []
    with capture_menu(menus, action):
        show_folder_item_context_menu(window, ctx, [str(path) for path in paths], QtCore.QPoint())
    return {a.text(): a for a in menus[-1].actions() if not a.isSeparator()}


def test_file_and_folder_actions_open_real_paths(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    file = root / "document.txt"
    file.write_text("test")
    child = root / "child"
    child.mkdir()
    with patch.object(window, "_launch_entry") as launch:
        actions = item_menu(window, ctx, [file], "Öffnen")
    assert launch.call_args.args[1].path == str(file)
    assert "Mit Parametern starten …" not in actions
    assert "Eigenschaften …" in actions
    with patch("app.features.entries.folder_context_menu.open_directory_in_os", return_value=True) as opener:
        item_menu(window, ctx, [child], "Im Dateimanager öffnen")
        opener.assert_called_once_with(str(child))
        opener.reset_mock()
        item_menu(window, ctx, [child], "Speicherort öffnen")
        opener.assert_called_once_with(str(root))
    item_menu(window, ctx, [child], "Im Tab öffnen")
    assert ctx.folder_view.current_path == str(child)
    assert ctx.entries == []


def test_executable_parameters_are_transient_and_desktop_shortcuts_excluded(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    program = root / ("test.exe" if os.name == "nt" else "test.AppImage")
    program.write_text("#!/bin/sh\nexit 0\n")
    program.chmod(0o755)
    shortcut = root / "app.desktop"
    shortcut.write_text("[Desktop Entry]\nType=Application\nExec=true\n")
    shortcut.chmod(0o755)
    with patch.object(window, "_launch_entry_with_options") as launch:
        actions = item_menu(window, ctx, [program], "Mit Parametern starten …")
    assert actions["Starten"].isEnabled()
    assert launch.call_args.args[1].path == str(program)
    assert ctx.entries == []
    assert "Mit Parametern starten …" not in item_menu(window, ctx, [shortcut])


def test_multiple_selection_disables_single_actions_and_opens_shared_location_once(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    files = [root / "a.txt", root / "b.txt"]
    for file in files:
        file.touch()
    with patch("app.features.entries.folder_context_menu.open_directory_in_os", return_value=True) as opener:
        actions = item_menu(window, ctx, files, "Speicherorte öffnen")
        opener.assert_called_once_with(str(root))
    assert not actions["Umbenennen …"].isEnabled()
    assert not actions["Eigenschaften …"].isEnabled()
    assert actions["In den Papierkorb verschieben"].isEnabled()
    with patch.object(ctx.folder_view, "start_trash") as trash:
        item_menu(window, ctx, files, "In den Papierkorb verschieben")
    trash.assert_called_once_with([str(file) for file in files])
    ctx.folder_view._move_job = "busy"
    assert not item_menu(window, ctx, files)["In den Papierkorb verschieben"].isEnabled()
    ctx.folder_view._move_job = None


def test_actual_rename_updates_listing_and_preserves_existing_destination(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    source = root / "before.txt"
    source.write_text("original")
    destination = root / "after.txt"
    view = ctx.folder_view
    wait_until(lambda: view.model.index(str(source)).isValid())
    with patch.object(QtWidgets.QInputDialog, "getText", return_value=(destination.name, True)):
        item_menu(window, ctx, [source], "Umbenennen …")
    wait_until(lambda: view._move_job is None)
    assert not source.exists()
    assert destination.read_text() == "original"
    wait_until(lambda: view.model.index(str(destination)).isValid())
    assert "umbenannt" in view.move_label.text()
    source.write_text("other")
    with patch.object(QtWidgets.QInputDialog, "getText", return_value=(destination.name, True)):
        item_menu(window, ctx, [source], "Umbenennen …")
    wait_until(lambda: view._move_job is None)
    assert source.read_text() == "other"
    assert destination.read_text() == "original"
    assert "fehlgeschlagen" in view.move_label.text()
    with patch.object(QtWidgets.QInputDialog, "getText", return_value=("cancel.txt", False)):
        item_menu(window, ctx, [source], "Umbenennen …")
    assert view._move_job is None and source.exists()


def test_rename_refuses_a_replacement_created_while_dialog_is_open(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    source = root / "selected.txt"
    original = root / "original.txt"
    destination = root / "renamed.txt"
    source.write_text("selected file")

    def replace_entry(*_args, **_kwargs):
        source.rename(original)
        source.write_text("replacement file")
        return destination.name, True

    with patch.object(QtWidgets.QInputDialog, "getText", side_effect=replace_entry):
        item_menu(window, ctx, [source], "Umbenennen …")
    wait_until(lambda: ctx.folder_view._move_job is None)

    assert original.read_text() == "selected file"
    assert source.read_text() == "replacement file"
    assert not destination.exists()
    assert "seit dem Öffnen des Menüs verändert" in ctx.folder_view.move_label.toolTip()


def test_native_right_click_preserves_multiselection_and_selects_new_item(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    files = [root / f"file{i}.txt" for i in range(3)]
    for file in files:
        file.touch()
    window.resize(760, 650)
    window.show()
    view = ctx.folder_view
    wait_until(lambda: all(view.model.index(str(file)).isValid() for file in files))
    wait_until(lambda: not view.list_view.visualRect(view.model.index(str(files[-1]))).isEmpty())
    selection = view.list_view.selectionModel()
    for file in files[:2]:
        selection.select(view.model.index(str(file)), QtCore.QItemSelectionModel.SelectionFlag.Select)
    captured = []
    view.item_context_requested.connect(lambda paths, _pos: captured.append(set(paths)))

    def right_click(file):
        point = view.tile_delegate.card_rect(view.list_view.visualRect(view.model.index(str(file)))).center()
        QtTest.QTest.mouseClick(view.list_view.viewport(), QtCore.Qt.MouseButton.RightButton, pos=point)
        view._on_list_context_menu(point)

    with capture_menu([]):
        right_click(files[0])
        assert {Path(path) for path in captured[-1]} == set(files[:2])
        right_click(files[2])
        assert {Path(path) for path in captured[-1]} == {files[2]}


@pytest.mark.parametrize("name", ["", " ", ".", "..", "../bad", "a/b", "a\\b", "a\0b"])
def test_invalid_rename_leaves_source_untouched(tmp_path, name):
    source = tmp_path / "original"
    source.write_text("data")
    assert rename_path(str(source), name).errors
    assert source.read_text() == "data"


def test_rename_directory_and_cancel(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "file").write_text("data")
    assert rename_path(str(folder), "renamed").moved
    target = tmp_path / "renamed"
    assert (target / "file").read_text() == "data"
    cancelled = threading.Event()
    cancelled.set()
    assert rename_path(str(target), "cancelled", cancelled=cancelled).cancelled
    assert target.exists()


def test_case_only_rename_updates_actual_spelling(tmp_path):
    source = tmp_path / "bericht.txt"
    source.write_text("text")

    result = rename_path(str(source), "Bericht.txt", expected=source.lstat())

    assert result.moved and not result.errors
    assert [path.name for path in tmp_path.iterdir()] == ["Bericht.txt"]
    assert (tmp_path / "Bericht.txt").read_text() == "text"


def test_rename_symlink_without_following_link(tmp_path, create_symlink):
    target = tmp_path / "target"
    target.mkdir()
    (target / "file").write_text("data")
    link = tmp_path / "link"
    create_symlink(link, target, target_is_directory=True)
    assert rename_path(str(link), "new-link").moved
    assert (target / "file").read_text() == "data"
    assert (tmp_path / "new-link").is_symlink()


def test_trash_failure_and_cancellation_never_delete_original(tmp_path):
    source = tmp_path / "file"
    source.write_text("keep")
    with patch("app.services.file_moves.QtCore.QFile") as file_type:
        file_type.return_value.moveToTrash.return_value = False
        file_type.return_value.errorString.return_value = "Kein Papierkorb"
        assert trash_paths([str(source)]).errors
    assert source.read_text() == "keep"
    cancel = threading.Event()
    cancel.set()
    assert trash_paths([str(source)], cancelled=cancel).cancelled
    assert source.exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Uses an isolated Linux XDG trash; Windows Recycle Bin is checked by the native VM probe")
def test_real_system_trash_in_isolated_process(tmp_path):
    # Qt caches its XDG directories: set these before importing Qt in a child.
    script = '''
import sys
from pathlib import Path
from app.services.file_moves import trash_paths
root = Path(sys.argv[1])
(root / "xdg-data").mkdir(mode=0o700)
file = root / "file.txt"
file.write_text("payload")
folder = root / "folder"
folder.mkdir()
(folder / "child").write_text("child data")
link = root / "link"
link.symlink_to(folder, target_is_directory=True)
result = trash_paths([str(file), str(link), str(folder)])
assert not result.errors, result.errors
assert len(result.moved) == 3
for source, destination in result.moved:
    assert not Path(source).exists() and not Path(source).is_symlink()
    assert destination.startswith(str(root / "xdg-data")), destination
    assert Path(destination).exists() or Path(destination).is_symlink()
assert Path(result.moved[0][1]).read_text() == "payload"
assert (Path(result.moved[2][1]) / "child").read_text() == "child data"
'''
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path / "xdg-data"),
               XDG_CONFIG_HOME=str(tmp_path / "config"), XDG_CACHE_HOME=str(tmp_path / "cache"))
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr


def test_trash_worker_error_is_shown_and_source_remains(window, tmp_path):
    ctx, root = linked_tab(window, tmp_path)
    source = root / "file"
    source.write_text("keep")
    with patch("app.services.file_moves.trash_paths", return_value=MoveResult(errors=[(str(source), "Kein Papierkorb")])):
        item_menu(window, ctx, [source], "In den Papierkorb verschieben")
        wait_until(lambda: ctx.folder_view._move_job is None)
    assert "fehlgeschlagen" in ctx.folder_view.move_label.text()
    assert "Kein Papierkorb" in ctx.folder_view.move_label.toolTip()
    assert source.exists()


def test_properties_are_readonly_and_directory_size_arrives_asynchronously(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "file").write_bytes(b"x" * 2048)
    dialog = FilePropertiesDialog(str(folder))
    try:
        assert dialog.fields["Pfad"].text() == str(folder)
        assert dialog.fields["Typ"].text() == "Ordner"
        assert "d" == dialog.fields["Berechtigungen"].text()[0]
        assert not dialog.findChildren(QtWidgets.QLineEdit)
        wait_until(lambda: dialog.size_label.text() != "Wird berechnet …")
        assert dialog.size_label.text() == "2.0 KiB"
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_properties_of_symlink_are_readonly_without_scanning_target(tmp_path, create_symlink):
    folder = tmp_path / "folder"
    folder.mkdir()
    link = tmp_path / "link"
    create_symlink(link, folder, target_is_directory=True)
    dialog = FilePropertiesDialog(str(link))
    assert dialog.fields["Typ"].text() == "Symbolischer Link"
    assert dialog.fields["Linkziel"].text() == str(folder)
    assert dialog.size_label.text() != "Wird berechnet …"
    dialog.reject()
    dialog.deleteLater()
