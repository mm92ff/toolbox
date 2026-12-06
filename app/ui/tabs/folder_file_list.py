"""Outgoing file drags with explicit move semantics and no source-side deletion."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from PySide6 import QtCore, QtGui, QtWidgets

if TYPE_CHECKING:
    from app.ui.tabs.folder_tab import FolderTabView


class FolderFileListView(QtWidgets.QListView):
    def __init__(self, owner: FolderTabView, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        self.owner = owner
        self._drag_from_card = True
        self.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)
        self.setDragEnabled(True)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            index = self.indexAt(pos)
            self._drag_from_card = index.isValid() and self.owner.tile_delegate.card_rect(
                self.visualRect(index)
            ).contains(pos)
        super().mousePressEvent(event)

    def drag_mime_data(self) -> QtCore.QMimeData | None:
        """Export only selected visible rows, including multiple local files."""
        if (
            self.owner._closed or self.owner._move_job is not None
            or self.owner.current_directory() is None or self.selectionModel() is None
        ):
            return None
        urls = []
        for index in sorted(self.selectionModel().selectedIndexes(), key=lambda item: item.row()):
            if (
                index.isValid() and index.column() == 0 and index.parent() == self.rootIndex()
                and self.model().flags(index) & QtCore.Qt.ItemFlag.ItemIsDragEnabled
            ):
                path = self.model().filePath(index)
                if path:
                    urls.append(QtCore.QUrl.fromLocalFile(os.path.abspath(path)))
        if not urls:
            return None
        mime = QtCore.QMimeData()
        mime.setUrls(urls)
        return mime

    def selected_paths(self) -> list[str]:
        if self.selectionModel() is None or self.model() is None:
            return []
        return [self.model().filePath(index) for index in self.selectionModel().selectedIndexes()
                if index.column() == 0 and index.parent() == self.rootIndex()]

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key.Key_Delete:
            # Handle this locally so text fields and the toolbox's shortcut
            # removal keep their own key behavior. Holding Delete cannot trash
            # the next selection after a completed operation.
            if (
                self.hasFocus() and self.owner.delete_to_trash_enabled
                and not self.owner._closed and not event.isAutoRepeat()
                and event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier
            ):
                paths = self.selected_paths()
                if paths:
                    self.owner.start_trash(paths)
            event.accept()
            return
        super().keyPressEvent(event)

    def startDrag(self, supported_actions: QtCore.Qt.DropAction) -> None:
        if not self._drag_from_card:
            return
        actions = supported_actions & (
            QtCore.Qt.DropAction.CopyAction | QtCore.Qt.DropAction.MoveAction
        )
        if not actions:
            return
        mime = self.drag_mime_data()
        if mime is None:
            return
        drag = QtGui.QDrag(self)
        drag.setMimeData(mime)
        first = self.model().index(mime.urls()[0].toLocalFile())
        if first.isValid():
            size = min(80, self.owner.tile_delegate.metrics.icon_size)
            pixmap = self.owner.tile_pixmap(first, size, self.devicePixelRatioF())
            if not pixmap.isNull():
                drag.setPixmap(pixmap)
                drag.setHotSpot(QtCore.QPoint(size // 2, size // 2))
        default = (
            QtCore.Qt.DropAction.MoveAction if actions & QtCore.Qt.DropAction.MoveAction
            else QtCore.Qt.DropAction.CopyAction
        )
        # File-manager targets act on the URLs themselves. In particular, do
        # not call QAbstractItemView's post-MoveAction removal: a normal toolbox
        # may only create references, and a folder-tab target moves asynchronously.
        # Cancellation and CopyAction therefore never delete an original here.
        # Qt owns the native drag lifetime. On X11 an external target can ask
        # for the MIME data after exec() returns; the backend keeps it until
        # XdndFinished. Calling deleteLater() here destroys that pending data.
        drag.exec(actions, default)
        if not self.owner._closed:
            self.owner._check_availability()
            self.viewport().update()
