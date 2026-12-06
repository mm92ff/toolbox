"""Persistent folder tabs with asynchronous listing and explicit background moves."""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from app import constants
from app.canvas.layout_engine import build_tile_metrics
from app.services.appimage_icons import AppImageIconService
from app.services.folder_count import FolderCountService
from app.services.file_moves import FileMoveService, MoveProgress, MoveResult
from app.services.linux_icon_theme import desktop_icon_for_path
from app.services.system_utils import display_name_from_path
from app.ui.tabs.folder_tiles import FolderTileDelegate
from app.ui.tabs.folder_file_list import FolderFileListView


class FolderIconProvider(QtWidgets.QFileIconProvider):
    """Keep usable file/folder symbols even without a platform icon theme."""

    def __init__(self, style: QtWidgets.QStyle) -> None:
        super().__init__()
        self._file_icon = style.standardIcon(QtWidgets.QStyle.StandardPixmap.SP_FileIcon)
        self._folder_icon = style.standardIcon(QtWidgets.QStyle.StandardPixmap.SP_DirIcon)

    def icon(self, info):
        icon = super().icon(info)
        if not icon.isNull():
            return icon
        is_folder = (
            info.isDir() if isinstance(info, QtCore.QFileInfo)
            else info == QtWidgets.QFileIconProvider.IconType.Folder
        )
        return self._folder_icon if is_folder else self._file_icon


class FolderTabView(QtWidgets.QWidget):
    """Show one linked folder without building a QWidget for every file.

    QFileSystemModel loads directories on its worker thread and maintains its
    cache using filesystem notifications. The extra, bounded directory watcher
    only handles the linked folder disappearing and becoming available again.
    """

    folder_dropped = QtCore.Signal(str)
    file_activated = QtCore.Signal(str)
    message = QtCore.Signal(str)
    background_context_requested = QtCore.Signal(QtCore.QPoint, QtCore.QPoint)
    item_context_requested = QtCore.Signal(object, QtCore.QPoint)

    def __init__(
        self, parent: QtWidgets.QWidget | None = None, *,
        appimage_icon_service: AppImageIconService | None = None,
        folder_count_service: FolderCountService | None = None,
        file_move_service: FileMoveService | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("folder_tab_view")
        self.setAcceptDrops(True)
        self.folder_path = ""
        self.current_path = ""
        self.sort_mode = "name"
        self.delete_to_trash_enabled = constants.DEFAULT_FOLDER_DELETE_TO_TRASH
        self._closed = False
        self._appimage_icon_service = appimage_icon_service
        self._folder_count_service = folder_count_service
        self._tile_icons = OrderedDict()
        self._tile_pixmaps = OrderedDict()
        self._tile_titles = OrderedDict()
        self._folder_counts = OrderedDict()
        self._pending_counts: set[str] = set()
        self._count_watch_targets: dict[str, str] = {}
        self._watched_directory_ids: dict[str, tuple[int, int]] = {}
        self._owns_move_service = file_move_service is None
        self._move_service = file_move_service or FileMoveService(self)
        self._move_job: str | None = None
        self._operation = "Verschieben"
        self._operation_result = "verschoben"
        self._move_service.progress.connect(self._on_move_progress)
        self._move_service.finished.connect(self._on_move_finished)
        if appimage_icon_service is not None:
            appimage_icon_service.result_ready.connect(self._on_appimage_icon_ready)
        if folder_count_service is not None:
            folder_count_service.result_ready.connect(self._on_folder_count_ready)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.header = QtWidgets.QWidget(self)
        header_layout = QtWidgets.QHBoxLayout(self.header)
        header_layout.setContentsMargins(8, 4, 8, 4)
        self.back_button = QtWidgets.QToolButton(self.header)
        self.back_button.setIcon(self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_ArrowBack))
        self.back_button.setToolTip("Übergeordneten Ordner anzeigen")
        self.back_button.setAccessibleName("Übergeordneten Ordner anzeigen")
        self.back_button.setAutoRaise(True)
        self.back_button.clicked.connect(self.go_back)
        header_layout.addWidget(self.back_button)
        self.home_button = QtWidgets.QToolButton(self.header)
        self.home_button.setIcon(self.style().standardIcon(QtWidgets.QStyle.StandardPixmap.SP_DirHomeIcon))
        self.home_button.setToolTip("Zum verknüpften Ordner zurückkehren")
        self.home_button.setAccessibleName("Zum verknüpften Ordner zurückkehren")
        self.home_button.setAutoRaise(True)
        self.home_button.clicked.connect(lambda: self.show_directory(self.folder_path))
        header_layout.addWidget(self.home_button)
        self.path_label = QtWidgets.QLabel(self.header)
        self.path_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.path_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred
        )
        header_layout.addWidget(self.path_label, 1)
        layout.addWidget(self.header)

        self.stack = QtWidgets.QStackedWidget(self)
        self.placeholder = QtWidgets.QLabel("Ordner hierher ziehen", self.stack)
        self.placeholder.setObjectName("folder_tab_placeholder")
        self.placeholder.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.placeholder.setWordWrap(True)
        self.placeholder.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setMargin(24)
        self.placeholder.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.stack.addWidget(self.placeholder)
        self.list_view = FolderFileListView(self, self.stack)
        self.list_view.setObjectName("folder_tab_files")
        self.list_view.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.list_view.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.list_view.setMovement(QtWidgets.QListView.Movement.Static)
        self.list_view.setLayoutMode(QtWidgets.QListView.LayoutMode.Batched)
        self.list_view.setBatchSize(128)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setWordWrap(True)
        self.list_view.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_view.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list_view.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragDrop)
        self.list_view.setAcceptDrops(True)
        self.list_view.viewport().setAcceptDrops(True)
        self.list_view.viewport().installEventFilter(self)
        self.list_view.setDropIndicatorShown(False)
        self.list_view.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.list_view.setMouseTracking(True)
        self.list_view.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list_view.setViewportMargins(*([constants.CANVAS_PADDING] * 4))
        self.tile_delegate = FolderTileDelegate(self, self.list_view)
        self.list_view.setItemDelegate(self.tile_delegate)
        self.list_view.activated.connect(self._activate)
        self.list_view.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_view.customContextMenuRequested.connect(self._on_list_context_menu)
        self.stack.addWidget(self.list_view)
        layout.addWidget(self.stack, 1)
        self.move_status = QtWidgets.QWidget(self)
        self.move_status.setObjectName("folder_move_status")
        move_layout = QtWidgets.QHBoxLayout(self.move_status)
        move_layout.setContentsMargins(8, 6, 8, 6)
        self.move_label = QtWidgets.QLabel(self.move_status)
        self.move_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.move_label.setWordWrap(True)
        move_layout.addWidget(self.move_label, 1)
        self.move_progress = QtWidgets.QProgressBar(self.move_status)
        self.move_progress.setRange(0, 100)
        self.move_progress.setFixedWidth(110)
        self.move_progress.setAccessibleName("Fortschritt beim Verschieben")
        move_layout.addWidget(self.move_progress)
        self.move_cancel_button = QtWidgets.QPushButton("Abbrechen", self.move_status)
        self.move_cancel_button.clicked.connect(self.cancel_move)
        move_layout.addWidget(self.move_cancel_button)
        layout.addWidget(self.move_status)
        self.move_status.hide()
        self._move_notice_timer = QtCore.QTimer(self)
        self._move_notice_timer.setSingleShot(True)
        self._move_notice_timer.setInterval(8000)
        self._move_notice_timer.timeout.connect(self.move_status.hide)
        self.header.hide()
        self.set_icon_size(72)

        # No model is populated until the user links a folder.
        self._icon_provider = FolderIconProvider(self.style())
        self._icon_provider.setOptions(QtWidgets.QFileIconProvider.Option.DontUseCustomDirectoryIcons)
        self.model: QtWidgets.QFileSystemModel | None = None
        self._model_has_root = False
        self._reset_model()
        self.watcher = QtCore.QFileSystemWatcher(self)
        self._availability_timer = QtCore.QTimer(self)
        self._availability_timer.setSingleShot(True)
        self._availability_timer.setInterval(150)
        self._availability_timer.timeout.connect(self._check_availability)
        self.watcher.directoryChanged.connect(lambda _path: self._availability_timer.start())
        self.watcher.directoryChanged.connect(self._on_directory_changed)
        self.count_watcher = QtCore.QFileSystemWatcher(self)
        self.count_watcher.directoryChanged.connect(self._on_count_directory_changed)
        self._count_watch_timer = QtCore.QTimer(self)
        self._count_watch_timer.setSingleShot(True)
        self._count_watch_timer.setInterval(40)
        self._count_watch_timer.timeout.connect(self._sync_count_watches)
        self.list_view.verticalScrollBar().valueChanged.connect(
            lambda _value: self._count_watch_timer.start()
        )

    def _reset_model(self) -> None:
        previous = self.model
        self.model = QtWidgets.QFileSystemModel(self)
        self.model.setIconProvider(self._icon_provider)
        self.model.setReadOnly(True)
        self.model.setOption(QtWidgets.QFileSystemModel.Option.DontUseCustomDirectoryIcons, True)
        self.model.setFilter(QtCore.QDir.Filter.AllEntries | QtCore.QDir.Filter.NoDotAndDotDot)
        self.model.sort(2 if self.sort_mode == "type" else 0, QtCore.Qt.SortOrder.AscendingOrder)
        self.list_view.setModel(self.model)
        self.model.dataChanged.connect(self._clear_tile_icons)
        self.model.rowsRemoved.connect(lambda *_args: self._count_watch_timer.start())
        self._model_has_root = False
        if previous is not None:
            self._clear_tile_icons()
            self._folder_counts.clear()
            self._pending_counts.clear()
            watched_counts = self.count_watcher.directories()
            if watched_counts:
                self.count_watcher.removePaths(watched_counts)
            self._count_watch_targets.clear()
            previous.deleteLater()

    def set_icon_size(self, size: int) -> None:
        self.tile_delegate.metrics = build_tile_metrics(size)
        self.list_view.setIconSize(QtCore.QSize(size, size))
        self.list_view.setGridSize(self.tile_delegate.sizeHint(None, None))
        self.list_view.viewport().update()

    def set_sort_mode(self, mode: str) -> None:
        normalized = "type" if mode == "type" else "name"
        if self._closed or normalized == self.sort_mode:
            return
        self.sort_mode = normalized
        self.model.sort(2 if normalized == "type" else 0, QtCore.Qt.SortOrder.AscendingOrder)

    def current_directory(self) -> str | None:
        if (
            self._closed or not self.folder_path or not self.current_path
            or not Path(self.folder_path).is_dir() or not Path(self.current_path).is_dir()
            or not os.access(self.current_path, os.R_OK | os.X_OK)
        ):
            return None
        return self.current_path

    def _on_list_context_menu(self, pos: QtCore.QPoint) -> None:
        if self._closed:
            return
        index = self.list_view.indexAt(pos)
        if index.isValid() and self.tile_delegate.card_rect(
            self.list_view.visualRect(index)
        ).contains(pos):
            selection = self.list_view.selectionModel()
            if not selection.isSelected(index):
                selection.setCurrentIndex(index, QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect)
            paths = self.list_view.selected_paths()
            self.item_context_requested.emit(paths, self.list_view.viewport().mapToGlobal(pos))
            return
        self.background_context_requested.emit(pos, self.list_view.viewport().mapToGlobal(pos))

    def contextMenuEvent(self, event: QtGui.QContextMenuEvent) -> None:
        if (
            not self._closed and self.stack.currentWidget() is self.placeholder
            and self.stack.geometry().contains(event.pos())
        ):
            self.background_context_requested.emit(event.pos(), event.globalPos())
            event.accept()
        else:
            event.ignore()

    def configure_appearance(
        self, *, icon_size: int, tile_font_size: int | None, spacing_x: int, spacing_y: int,
        frame_enabled: bool, frame_thickness: int, frame_color: str, highlight_color: str,
        show_folder_count: bool,
    ) -> None:
        delegate = self.tile_delegate
        delegate.metrics = build_tile_metrics(icon_size, tile_font_size)
        delegate.spacing_x = max(0, spacing_x)
        delegate.spacing_y = max(0, spacing_y)
        delegate.frame_enabled = frame_enabled
        delegate.frame_thickness = frame_thickness
        delegate.frame_color = QtGui.QColor(frame_color)
        delegate.highlight_color = QtGui.QColor(highlight_color)
        delegate.show_folder_count = show_folder_count
        self.list_view.setIconSize(QtCore.QSize(icon_size, icon_size))
        self.list_view.setGridSize(delegate.sizeHint(None, None))
        self.list_view.viewport().update()
        self._count_watch_timer.start()

    def set_background_color(self, color: str) -> None:
        palette = self.palette()
        if color:
            palette.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor(color))
            palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(color))
        else:
            palette = QtWidgets.QApplication.palette()
            # The toolbox canvas uses Window; native lists normally use Base.
            palette.setColor(QtGui.QPalette.ColorRole.Base, palette.color(QtGui.QPalette.ColorRole.Window))
        self.list_view.setPalette(palette)
        # Let the tab pane show through just like the regular toolbox canvas.
        self.list_view.setAutoFillBackground(bool(color))
        self.list_view.viewport().setAutoFillBackground(bool(color))
        self.placeholder.setPalette(palette)
        self.placeholder.setAutoFillBackground(bool(color))

    def set_folder(self, path: str) -> None:
        if self._closed or path == self.folder_path:
            return
        self.folder_path = os.path.abspath(os.path.expanduser(path)) if path else ""
        self.current_path = self.folder_path
        self._check_availability()

    @staticmethod
    def _cache_put(cache: OrderedDict, key, value, limit: int = 512) -> None:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)

    def tile_pixmap(self, index, size: int, ratio: float) -> QtGui.QPixmap:
        path = os.path.normpath(self.model.filePath(index))
        key = (path, size, ratio)
        cached = self._tile_pixmaps.get(key)
        if cached is not None:
            self._tile_pixmaps.move_to_end(key)
            return cached
        icon = self._tile_icons.get(path)
        if icon is None:
            icon = desktop_icon_for_path(
                path, self._icon_provider, self._icon_provider._file_icon,
                self._appimage_icon_service,
            )
            self._cache_put(self._tile_icons, path, icon)
        pixels = max(1, round(size * ratio))
        pixmap = icon.pixmap(pixels, pixels)
        if not pixmap.isNull():
            # Native executable icons can be only 16px; keep their displayed
            # dimensions consistent with full-resolution AppImage symbols.
            pixmap = pixmap.scaled(
                pixels, pixels, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation,
            )
            pixmap.setDevicePixelRatio(ratio)
        self._cache_put(self._tile_pixmaps, key, pixmap, limit=128)
        return pixmap

    def tile_title(self, index) -> str:
        path = os.path.normpath(self.model.filePath(index))
        title = self._tile_titles.get(path)
        if title is None:
            title = self.model.fileName(index) if self.model.isDir(index) else display_name_from_path(path)
            self._cache_put(self._tile_titles, path, title)
        return title

    def tile_folder_count(self, index) -> str:
        path = os.path.normpath(self.model.filePath(index))
        if path not in self._count_watch_targets:
            self._count_watch_timer.start()
        cached = self._folder_counts.get(path)
        if cached is not None:
            self._folder_counts.move_to_end(path)
            count, error = cached
            return "–" if error else ("1 Element" if count == 1 else f"{count} Elemente")
        if self._folder_count_service is None:
            return "–"
        if path not in self._pending_counts:
            self._pending_counts.add(path)
            self._folder_count_service.request(path)
        return "…"

    def _on_appimage_icon_ready(self, path: str, icon_path: str) -> None:
        path = os.path.normpath(path)
        if self._closed or path not in self._tile_icons:
            return
        icon = QtGui.QIcon(icon_path)
        if not icon.isNull():
            self._cache_put(self._tile_icons, path, icon)
            self._tile_pixmaps = OrderedDict(
                (key, value) for key, value in self._tile_pixmaps.items() if key[0] != path
            )
            self.list_view.viewport().update()

    def _on_folder_count_ready(self, path: str, count: int, error: str) -> None:
        path = os.path.normpath(path)
        if self._closed or path not in self._pending_counts:
            return
        self._pending_counts.discard(path)
        self._cache_put(self._folder_counts, path, (count, error))
        self.list_view.viewport().update()

    def _sync_count_watches(self) -> None:
        if self._closed:
            return
        wanted = {}
        if self.tile_delegate.show_folder_count and self.isVisible():
            for path in set(self._folder_counts) | self._pending_counts:
                if str(Path(path).parent) != self.current_path:
                    continue
                index = self.model.index(path)
                if index.isValid() and self.list_view.visualRect(index).intersects(self.list_view.viewport().rect()):
                    wanted[path] = os.path.realpath(path)
        watched = {os.path.normpath(p): p for p in self.count_watcher.directories()}
        targets = set(wanted.values())
        removed = watched.keys() - targets
        if removed:
            self.count_watcher.removePaths(sorted(watched[path] for path in removed))
        if targets - watched.keys():
            self.count_watcher.addPaths(sorted(targets - watched.keys()))
        for path, target in self._count_watch_targets.items():
            if wanted.get(path) != target:
                self._folder_counts.pop(path, None)
        self._count_watch_targets = wanted

    def _on_count_directory_changed(self, path: str) -> None:
        path = os.path.normpath(path)
        for entry, target in self._count_watch_targets.items():
            if target == path:
                self._folder_counts.pop(entry, None)
        self._count_watch_timer.start()
        self.list_view.viewport().update()

    def _clear_tile_icons(self, *_args) -> None:
        self._tile_icons.clear()
        self._tile_pixmaps.clear()
        self._tile_titles.clear()
        if not self._closed:
            self.list_view.viewport().update()

    def _on_directory_changed(self, path: str) -> None:
        if os.path.normpath(path) == os.path.normpath(self.current_path):
            self._clear_tile_icons()
            self._count_watch_timer.start()

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        if hasattr(self, "_count_watch_timer"):
            self._count_watch_timer.start()
        super().hideEvent(event)

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        if hasattr(self, "_count_watch_timer"):
            self._folder_counts.clear()
            self._count_watch_timer.start()
        super().showEvent(event)

    @staticmethod
    def dropped_folder(mime: QtCore.QMimeData) -> str | None:
        urls = mime.urls()
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = urls[0].toLocalFile()
        return os.path.abspath(path) if path and Path(path).is_dir() else None

    @staticmethod
    def dropped_paths(mime: QtCore.QMimeData) -> list[str]:
        urls = mime.urls()
        if not urls or any(not url.isLocalFile() or not url.toLocalFile() for url in urls):
            return []
        return list(dict.fromkeys(os.path.abspath(url.toLocalFile()) for url in urls))

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if watched is self.list_view.viewport():
            if event.type() == QtCore.QEvent.Type.DragEnter:
                self.dragEnterEvent(event)
                return True
            if event.type() == QtCore.QEvent.Type.DragMove:
                self.dragMoveEvent(event)
                return True
            if event.type() == QtCore.QEvent.Type.Drop:
                self.dropEvent(event)
                return True
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if self._closed or self._move_job is not None:
            event.ignore()
        elif not self.folder_path and self.dropped_folder(event.mimeData()):
            # Linking never moves the source folder, even for a proposed Move.
            self._accept_link_drop(event)
        elif self.folder_path and self.current_directory() and self.dropped_paths(event.mimeData()):
            self._accept_async_move(event, hover=True)
        else:
            event.ignore()

    def dragMoveEvent(self, event: QtGui.QDragMoveEvent) -> None:
        self.dragEnterEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        if self._closed or self._move_job is not None:
            event.ignore()
            return
        if self.folder_path:
            paths = self.dropped_paths(event.mimeData())
            if not paths or not self.current_directory() or not self._accept_async_move(event):
                event.ignore()
                return
            if not self.start_move(paths):
                event.ignore()
            return
        path = self.dropped_folder(event.mimeData()) if not self.folder_path else None
        if path is None:
            event.ignore()
            return
        if not self._accept_link_drop(event):
            return
        self.folder_dropped.emit(path)

    @staticmethod
    def _accept_async_move(event: QtGui.QDropEvent, *, hover: bool = False) -> bool:
        # A MoveAction can make the drag source remove its data as soon as the
        # drop returns (QAbstractItemView::startDrag). Our worker owns the actual
        # move, so acknowledge CopyAction and remove originals only on success.
        if event.possibleActions() & QtCore.Qt.DropAction.CopyAction:
            action = QtCore.Qt.DropAction.CopyAction
            if hover and event.possibleActions() & QtCore.Qt.DropAction.MoveAction:
                action = QtCore.Qt.DropAction.MoveAction
            event.setDropAction(action)
            event.accept()
            return True
        event.ignore()
        return False

    def start_move(self, paths: list[str]) -> bool:
        target = self.current_directory()
        if self._closed or self._move_job is not None or target is None:
            return False
        job = self._move_service.request(paths, target)
        return self._start_operation(job, "Verschieben", "verschoben", f"Ziel: {target}")

    def start_rename(self, path: str, name: str, *, expected: os.stat_result) -> bool:
        if self._closed or self._move_job is not None or self.current_directory() is None:
            return False
        return self._start_operation(
            self._move_service.request_rename(path, name, expected=expected),
            "Umbenennen", "umbenannt", path,
        )

    def start_trash(self, paths: list[str]) -> bool:
        if self._closed or self._move_job is not None or self.current_directory() is None:
            return False
        return self._start_operation(
            self._move_service.request_trash(paths), "Papierkorb", "in den Papierkorb verschoben",
            "\n".join(paths),
        )

    def _start_operation(self, job: str | None, operation: str, result: str, detail: str) -> bool:
        if job is None:
            return False
        self._move_job = job
        self._operation, self._operation_result = operation, result
        self._move_notice_timer.stop()
        self.move_label.setText(f"{operation} wird vorbereitet …")
        self.move_label.setToolTip(detail)
        self.move_progress.setAccessibleName(f"Fortschritt: {operation}")
        self.move_progress.setValue(0)
        self.move_progress.show()
        self.move_cancel_button.setEnabled(True)
        self.move_cancel_button.show()
        self.move_status.show()
        return True

    def cancel_move(self) -> None:
        if self._move_job is not None:
            self._move_service.cancel(self._move_job)
            self.move_cancel_button.setEnabled(False)
            self.move_label.setText(f"{self._operation} wird abgebrochen …")

    @QtCore.Slot(str, object)
    def _on_move_progress(self, job: str, value: MoveProgress) -> None:
        if self._closed or job != self._move_job:
            return
        fraction = min(1.0, value.bytes_done / value.bytes_total) if value.bytes_total else 0.0
        percent = round(100 * (value.completed + fraction) / max(1, value.total))
        self.move_progress.setValue(min(100, percent))
        self.move_label.setText(f"{value.phase}: {value.name} ({value.completed}/{value.total})")

    @QtCore.Slot(str, object)
    def _on_move_finished(self, job: str, result: MoveResult) -> None:
        if self._closed or job != self._move_job:
            return
        self._move_job = None
        summary = f"{len(result.moved)} Einträge {self._operation_result}"
        if result.skipped:
            summary += f", {len(result.skipped)} übersprungen"
        if result.errors:
            summary += f", {len(result.errors)} fehlgeschlagen"
        if result.cancelled:
            summary += " – abgebrochen"
        details = [f"{Path(src).name} → {dst}" for src, dst in result.moved]
        details += [f"{src}: {error}" for src, error in result.errors]
        self.move_label.setText(summary)
        self.move_label.setToolTip("\n".join(details))
        self.move_progress.hide()
        self.move_cancel_button.hide()
        self._clear_tile_icons()
        self._check_availability()
        self.message.emit(summary)
        if not result.errors:
            self._move_notice_timer.start()

    @staticmethod
    def _accept_link_drop(event: QtGui.QDropEvent) -> bool:
        for action in (QtCore.Qt.DropAction.LinkAction, QtCore.Qt.DropAction.CopyAction):
            if event.possibleActions() & action:
                event.setDropAction(action)
                event.accept()
                return True
        event.ignore()
        return False

    def _activate(self, index: QtCore.QModelIndex) -> None:
        if self._closed or not index.isValid():
            return
        path = self.model.filePath(index)
        if self.model.isDir(index):
            self.show_directory(path)
        else:
            self.file_activated.emit(path)

    def show_directory(self, path: str) -> None:
        if self._closed or not self.folder_path or not Path(path).is_dir():
            return
        self.current_path = os.path.abspath(path)
        self._check_availability()

    def go_back(self) -> None:
        if self.current_path and self.current_path != self.folder_path:
            self.show_directory(str(Path(self.current_path).parent))

    def _check_availability(self) -> None:
        if self._closed:
            return
        self.header.setVisible(bool(self.folder_path))
        if not self.folder_path:
            self.placeholder.setText("Ordner hierher ziehen")
            self.stack.setCurrentWidget(self.placeholder)
            return
        root = Path(self.folder_path)
        available = root.is_dir() and os.access(root, os.R_OK | os.X_OK)
        if not Path(self.current_path).is_dir():
            self.current_path = self.folder_path
        self.path_label.setText(self.current_path)
        self.path_label.setToolTip(self.current_path + "\nDateien und Ordner hierher ziehen, um sie zu verschieben.")
        self.back_button.setEnabled(available and self.current_path != self.folder_path)
        self.home_button.setEnabled(available and self.current_path != self.folder_path)
        replaced = self._update_watch_paths()
        if self._model_has_root and (not available or replaced):
            self._reset_model()
        if available:
            if (
                os.path.normpath(self.model.rootPath()) != self.current_path
                or self.stack.currentWidget() is self.placeholder
            ):
                self.list_view.setRootIndex(self.model.setRootPath(self.current_path))
                self._model_has_root = True
            self.stack.setCurrentWidget(self.list_view)
        else:
            self.placeholder.setText(
                "Ordner ist momentan nicht verfügbar:\n"
                f"{self.folder_path}\n\nDie Ordnerverbindung bleibt gespeichert."
            )
            self.stack.setCurrentWidget(self.placeholder)

    def _update_watch_paths(self) -> bool:
        wanted = {p for p in (self.folder_path, self.current_path) if Path(p).is_dir()}
        # Watch the nearest existing ancestor so a removed root can reappear.
        ancestor = Path(self.folder_path).parent
        while not ancestor.is_dir() and ancestor != ancestor.parent:
            ancestor = ancestor.parent
        wanted.add(str(ancestor))
        if self.current_path != self.folder_path:
            wanted.add(str(Path(self.current_path).parent))
        identities = {}
        for path in wanted:
            try:
                info = os.stat(path)
            except OSError:
                continue
            identities[path] = info.st_dev, info.st_ino
        replaced = {
            path for path, identity in identities.items()
            if path in self._watched_directory_ids
            and identity != self._watched_directory_ids[path]
        }
        self._watched_directory_ids = identities
        watched = {os.path.normpath(p): p for p in self.watcher.directories()}
        removed = (watched.keys() - identities.keys()) | (watched.keys() & replaced)
        if removed:
            self.watcher.removePaths(sorted(watched.pop(path) for path in removed))
        added = identities.keys() - watched.keys()
        failed = self.watcher.addPaths(sorted(added)) if added else []
        if failed:
            self.message.emit("Ordnerüberwachung konnte nicht vollständig aktiviert werden.")
        return bool(replaced.intersection((self.folder_path, self.current_path)))

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._move_notice_timer.stop()
        if self._move_job is not None:
            self._move_service.cancel(self._move_job)
        if self._owns_move_service:
            self._move_service.shutdown()
        self._availability_timer.stop()
        self._count_watch_timer.stop()
        watched_counts = self.count_watcher.directories()
        if watched_counts:
            self.count_watcher.removePaths(watched_counts)
        watched = self.watcher.directories()
        if watched:
            self.watcher.removePaths(watched)
        self.list_view.setModel(None)
        self.model.deleteLater()
