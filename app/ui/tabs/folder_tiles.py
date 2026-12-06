"""Paint toolbox-style cards in a model view without per-file widgets."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6 import QtCore, QtGui, QtWidgets

from app import constants
from app.canvas.layout_engine import build_tile_metrics

if TYPE_CHECKING:
    from app.ui.tabs.folder_tab import FolderTabView


class FolderTileDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self, owner: FolderTabView, parent: QtWidgets.QWidget) -> None:
        super().__init__(parent)
        self.owner = owner
        self.metrics = build_tile_metrics(constants.DEFAULT_ICON_SIZE)
        self.spacing_x = constants.DEFAULT_GRID_SPACING_X
        self.spacing_y = constants.DEFAULT_GRID_SPACING_Y
        self.frame_enabled = constants.DEFAULT_TILE_FRAME_ENABLED
        self.frame_thickness = constants.DEFAULT_TILE_FRAME_THICKNESS
        self.frame_color = QtGui.QColor(constants.DEFAULT_TILE_FRAME_COLOR)
        self.highlight_color = QtGui.QColor(constants.DEFAULT_TILE_HIGHLIGHT_COLOR)
        self.show_folder_count = constants.DEFAULT_FOLDER_SHOW_FILE_COUNT

    def sizeHint(self, option, index) -> QtCore.QSize:
        return QtCore.QSize(
            self.metrics.tile_width + self.spacing_x,
            self.metrics.tile_height + self.spacing_y,
        )

    def card_rect(self, item_rect: QtCore.QRect) -> QtCore.QRect:
        return QtCore.QRect(item_rect.topLeft(), self.metrics.tile_size)

    def paint(self, painter, option, index) -> None:
        if not index.isValid():
            return
        card = self.card_rect(option.rect)
        if not card.intersects(painter.clipBoundingRect().toAlignedRect()) and painter.hasClipping():
            return
        metrics = self.metrics
        painter.save()
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            selected = bool(option.state & QtWidgets.QStyle.StateFlag.State_Selected)
            hovered = bool(option.state & QtWidgets.QStyle.StateFlag.State_MouseOver)
            fill = QtGui.QColor(255, 255, 255, constants.DEFAULT_TILE_BASE_FILL_ALPHA)
            border = QtGui.QColor(self.frame_color)
            width = self.frame_thickness if self.frame_enabled else 0
            if selected or hovered:
                fill = QtGui.QColor(self.highlight_color)
                fill.setAlpha(
                    constants.DEFAULT_TILE_SELECTED_ALPHA if selected
                    else constants.DEFAULT_TILE_HOVER_ALPHA
                )
                border = self.highlight_color
                if self.frame_enabled:
                    width = max(2, width + 1) if selected else max(1, width)
            painter.setBrush(fill)
            painter.setPen(QtGui.QPen(border, width) if width else QtCore.Qt.PenStyle.NoPen)
            inset = max(0.5, width / 2)
            painter.drawRoundedRect(
                QtCore.QRectF(card).adjusted(inset, inset, -inset, -inset),
                metrics.border_radius, metrics.border_radius,
            )

            icon_rect = QtCore.QRect(
                card.x() + (card.width() - metrics.icon_size) // 2,
                card.y() + metrics.vertical_padding,
                metrics.icon_size, metrics.icon_size,
            )
            pixmap = self.owner.tile_pixmap(index, metrics.icon_size, painter.device().devicePixelRatioF())
            if not pixmap.isNull():
                painter.save()
                clip = QtGui.QPainterPath()
                clip.addRoundedRect(QtCore.QRectF(icon_rect), metrics.border_radius, metrics.border_radius)
                painter.setClipPath(clip, QtCore.Qt.ClipOperation.IntersectClip)
                size = pixmap.deviceIndependentSize()
                painter.drawPixmap(
                    QtCore.QPointF(
                        icon_rect.center().x() + 0.5 - size.width() / 2,
                        icon_rect.center().y() + 0.5 - size.height() / 2,
                    ),
                    pixmap,
                )
                painter.restore()

            title_rect = QtCore.QRect(
                card.x() + metrics.horizontal_padding,
                icon_rect.bottom() + 1 + metrics.content_spacing,
                card.width() - 2 * metrics.horizontal_padding,
                metrics.title_height,
            )
            font = QtGui.QFont(option.font)
            font.setPixelSize(metrics.font_pixel_size)
            font.setWeight(QtGui.QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(option.palette.color(QtGui.QPalette.ColorRole.Text))
            title = self.owner.tile_title(index)
            if self.show_folder_count and self.owner.model.isDir(index):
                name_rect = QtCore.QRect(title_rect)
                name_rect.setHeight(title_rect.height() // 2)
                text = QtGui.QFontMetrics(font).elidedText(
                    title, QtCore.Qt.TextElideMode.ElideRight, title_rect.width()
                )
                painter.drawText(name_rect, QtCore.Qt.AlignmentFlag.AlignCenter, text)
                count_rect = QtCore.QRect(title_rect)
                count_rect.setTop(name_rect.bottom() + 1)
                font.setWeight(QtGui.QFont.Weight.Normal)
                font.setPixelSize(max(8, metrics.font_pixel_size - 1))
                painter.setFont(font)
                painter.drawText(
                    count_rect, QtCore.Qt.AlignmentFlag.AlignCenter,
                    self.owner.tile_folder_count(index),
                )
            else:
                self._paint_title(painter, title_rect, title, font)
        finally:
            painter.restore()

    @staticmethod
    def _paint_title(painter, rect: QtCore.QRect, title: str, font: QtGui.QFont) -> None:
        """Match the toolbox's centered two-line title with final-line elision."""
        layout = QtGui.QTextLayout(title, font)
        text_option = QtGui.QTextOption(QtCore.Qt.AlignmentFlag.AlignHCenter)
        text_option.setWrapMode(QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(text_option)
        layout.beginLayout()
        y = rect.y()
        font_metrics = QtGui.QFontMetrics(font)
        for number in range(2):
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(rect.width())
            if number == 1:
                text = font_metrics.elidedText(
                    title[line.textStart():], QtCore.Qt.TextElideMode.ElideRight, rect.width()
                )
                painter.drawText(
                    QtCore.QRect(rect.x(), y, rect.width(), font_metrics.lineSpacing()),
                    QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignTop,
                    text,
                )
                break
            line.draw(painter, QtCore.QPointF(rect.x(), y))
            y += font_metrics.lineSpacing()
        layout.endLayout()
