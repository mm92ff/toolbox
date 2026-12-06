"""Actions on real files, separate from the toolbox shortcut menu."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6 import QtWidgets

from app.domain.models import ToolboxEntry
from app.services.system_utils import open_directory_in_os
from app.ui.dialogs.file_properties_dialog import FilePropertiesDialog


def can_launch_with_parameters(path: Path) -> bool:
    if not path.is_file():
        return False
    if sys.platform == "win32":
        return path.suffix.lower() in {".exe", ".com", ".bat", ".cmd", ".lnk"}
    return (
        sys.platform.startswith("linux")
        and path.suffix.lower() != ".desktop"
        and os.access(path, os.X_OK)
    )


def show_folder_item_context_menu(owner, ctx, paths: list[str], global_pos) -> None:
    view = ctx.folder_view
    if view is None or view._closed or not paths or view.current_directory() is None:
        return
    # A menu holds a snapshot; never substitute another item after a model update.
    items = list(dict.fromkeys(Path(path) for path in paths))
    if any(not os.path.lexists(path) or path.parent != Path(view.current_path) for path in items):
        return
    single = len(items) == 1
    first = items[0]
    try:
        selected_entry = first.lstat() if single else None
    except OSError:
        return
    directory = single and first.is_dir()
    menu = QtWidgets.QMenu(owner)
    actions = {}

    def add(key, label, enabled=True):
        action = menu.addAction(label)
        action.setEnabled(enabled)
        actions[key] = action

    add("open", "Im Tab öffnen" if directory else "Starten" if single and (
        can_launch_with_parameters(first) or first.suffix.lower() == ".desktop"
    ) else "Öffnen")
    if directory:
        add("system", "Im Dateimanager öffnen")
    if single and can_launch_with_parameters(first):
        add("parameters", "Mit Parametern starten …")
    add("location", "Speicherort öffnen" if single else "Speicherorte öffnen")
    menu.addSeparator()
    idle = view._move_job is None
    add("rename", "Umbenennen …", single and idle)
    add("trash", "In den Papierkorb verschieben", idle)
    menu.addSeparator()
    add("properties", "Eigenschaften …", single)
    chosen = menu.exec(global_pos)
    key = next((key for key, action in actions.items() if action == chosen and action.isEnabled()), None)
    menu.deleteLater()
    if key is None or view._closed:
        return

    def open_directory(path):
        if not open_directory_in_os(str(path)):
            owner.status.showMessage(f"Ordner konnte nicht geöffnet werden: {path}", 5000)

    if key == "open":
        if directory:
            view.show_directory(str(first))
        else:
            for path in items:
                if path.is_dir():
                    open_directory(path)
                else:
                    owner._launch_entry(ctx, ToolboxEntry(title=path.name, path=str(path)))
    elif key == "system":
        open_directory(first)
    elif key == "location":
        for parent in dict.fromkeys(path.parent for path in items):
            open_directory(parent)
    elif key == "parameters":
        owner._launch_entry_with_options(ctx, ToolboxEntry(title=first.name, path=str(first)))
    elif key == "rename" and selected_entry is not None:
        name, accepted = QtWidgets.QInputDialog.getText(
            owner, "Umbenennen", "Neuer Name:", text=first.name,
        )
        if accepted:
            view.start_rename(str(first), name, expected=selected_entry)
    elif key == "trash":
        view.start_trash([str(path) for path in items])
    elif key == "properties":
        try:
            dialog = FilePropertiesDialog(str(first), owner)
        except OSError as exc:
            owner.status.showMessage(f"Eigenschaften nicht verfügbar: {exc}", 5000)
        else:
            dialog.exec()
            dialog.deleteLater()
