#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared toolbox tab context model used by the main window modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PySide6 import QtCore, QtWidgets

from app.canvas.toolbox_canvas import ToolboxCanvas
from app.domain.models import ToolboxEntry
from app.ui.tabs.folder_tab import FolderTabView


@dataclass
class ToolboxTabContext:
    page: QtWidgets.QWidget
    splitter: QtWidgets.QSplitter
    drop_zone: QtWidgets.QWidget
    search_input: QtWidgets.QLineEdit
    canvas: ToolboxCanvas
    details_label: QtWidgets.QLabel
    add_tool_button: QtWidgets.QPushButton
    add_section_button: QtWidgets.QPushButton
    launch_button: QtWidgets.QPushButton
    remove_button: QtWidgets.QPushButton
    open_config_button: QtWidgets.QPushButton
    entries: list[ToolboxEntry]
    title: str
    tab_id: str
    is_primary: bool
    background_color: str
    selected_ids: set[str]
    tab_kind: str = "toolbox"
    folder_path: str = ""
    folder_sort_mode: str = "name"
    folder_view: Optional[FolderTabView] = field(default=None)
    # Browse state (not persisted)
    browse_stack: list[Path] = field(default_factory=list)  # stack of visited paths
    breadcrumb_bar: Optional[QtWidgets.QWidget] = field(default=None)  # injected after construction
    browse_path_label: Optional[QtWidgets.QLabel] = field(default=None)
    browse_icon_size_slider: Optional[QtWidgets.QSlider] = field(default=None)
    browse_icon_size_value_label: Optional[QtWidgets.QLabel] = field(default=None)
    browse_icon_size_reset_button: Optional[QtWidgets.QToolButton] = field(default=None)
    browse_icon_size_timer: Optional[QtCore.QTimer] = field(default=None)
    browse_icon_size_persist_timer: Optional[QtCore.QTimer] = field(default=None)
    _browse_icon_size_persist_pending: bool = field(default=False)
    _browse_display_entries: list[ToolboxEntry] = field(default_factory=list)
