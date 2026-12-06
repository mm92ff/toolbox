"""Read-only filesystem properties; directory size is calculated in a worker."""

from __future__ import annotations

import os
import stat
from datetime import datetime
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from app.services.size_calculator import TabSizeCalculationService, format_size


class FilePropertiesDialog(QtWidgets.QDialog):
    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        source = Path(path)
        info = source.lstat()
        self.setWindowTitle("Dateieigenschaften")
        self.setMinimumWidth(440)
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        self.fields = {}

        def field(name, value):
            label = QtWidgets.QLabel(value, self)
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setWordWrap(True)
            form.addRow(name + ":", label)
            self.fields[name] = label
            return label

        directory = stat.S_ISDIR(info.st_mode)
        link = stat.S_ISLNK(info.st_mode)
        kind = "Symbolischer Link" if link else "Ordner" if directory else (
            QtCore.QMimeDatabase().mimeTypeForFile(path, QtCore.QMimeDatabase.MatchMode.MatchExtension).comment()
            or "Datei"
        )
        field("Name", source.name)
        field("Pfad", str(source.absolute()))
        field("Typ", kind)
        if link:
            field("Linkziel", os.readlink(source))
        self.size_label = field("Größe", "Wird berechnet …" if directory else format_size(info.st_size))
        field("Geändert", datetime.fromtimestamp(info.st_mtime).strftime("%d.%m.%Y %H:%M:%S"))
        field("Berechtigungen", f"{stat.filemode(info.st_mode)} ({stat.S_IMODE(info.st_mode):04o})")
        field("Zugriff", ", ".join(
            name for flag, name in ((os.R_OK, "lesbar"), (os.W_OK, "schreibbar"), (os.X_OK, "ausführbar / betretbar"))
            if os.access(source, flag)
        ) or "Kein Zugriff")
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._size_service = TabSizeCalculationService(self)
        self._size_service.result_ready.connect(lambda _key, size: self.size_label.setText(size))
        self.finished.connect(lambda _result: self._size_service.shutdown())
        if directory:
            self._size_service.request(path, (path,))

    def closeEvent(self, event) -> None:
        self._size_service.shutdown()
        super().closeEvent(event)
