"""Native outgoing Explorer drags, Settings/Help and real Delete-to-trash checks."""

from __future__ import annotations
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback
import uuid
from runtime import configure, finish, parser, progress, require_fresh_report, restore_test_trash
from native_support import Native, require_native_screen

cli = parser(__doc__)
context = configure(cli.parse_args())
ROOT, REPORTS = context.work, context.reports
sys.path.insert(0, str(context.project))
from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402 - select the guest project and native Qt platform before imports
from app import constants  # noqa: E402 - select the guest project and native Qt platform before imports
from app.main_window import MainWindow  # noqa: E402 - select the guest project and native Qt platform before imports
from app.ui.tabs.folder_tab import FolderTabView  # noqa: E402 - select the guest project and native Qt platform before imports


def main():
    require_fresh_report(context, "native-results.json")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    require_native_screen(app)
    native = Native()
    run_id = uuid.uuid4().hex[:10]
    scratch = ROOT / ("native-" + run_id)
    scratch.mkdir()
    reports = REPORTS
    results = []
    views, explorers = [], []
    main_window = None
    trash_pending = []

    def wait(predicate, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            QtTest.QTest.qWait(25)
        return bool(predicate())

    def open_explorer(path):
        subprocess.Popen(["explorer.exe", str(path)])
        assert wait(lambda: native.explorer(path.name)), "Explorer window did not appear"
        hwnd = native.explorer(path.name)
        explorers.append(hwnd)
        width = app.primaryScreen().availableGeometry().width()
        native.user.MoveWindow(hwnd, width // 2, 30, width // 2 - 20, 760, True)
        native.user.SetForegroundWindow(hwnd)
        QtTest.QTest.qWait(700)
        return hwnd

    def drag(origin, target, *, copy=False, cancel=False):
        steps = [
            (250, "move", origin),
            (450, "button", [True]),
            (650, "move", [origin[0] + 25, origin[1]]),
            (850, "move", [(origin[0] + target[0]) // 2, (origin[1] + target[1]) // 2]),
            (1050, "move", target),
            (1250, "move", [target[0] + 3, target[1] + 3]),
        ]
        if copy:
            steps.append((1300, "key", [0x11, True]))
        if cancel:
            steps += [(1500, "key", [0x1B, True]), (1550, "key", [0x1B, False])]
        steps += [(1700, "button", [False]), (1850, "key", [0x11, False])]
        steps.sort()
        path = scratch / "pointer.json"
        path.write_text(json.dumps(steps))
        pointer = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("pointer_steps.py")), str(path)]
        )
        guard = QtCore.QTimer()
        guard.setSingleShot(True)
        guard.timeout.connect(QtGui.QDrag.cancel)
        guard.start(9000)
        assert wait(lambda: pointer.poll() is not None, timeout=10), (
            "Independent pointer worker did not finish"
        )
        assert pointer.returncode == 0
        guard.stop()

    try:
        for kind in ("file", "folder", "multiple", "copy", "cancel"):
            progress("native-outgoing-" + kind)
            source = scratch / ("source-" + kind)
            target = scratch / ("Toolbox Target " + kind + " " + run_id)
            source.mkdir()
            target.mkdir()
            item = source / ("Ordner ä" if kind == "folder" else "Datei ä #50% " + kind + ".txt")
            if kind == "folder":
                item.mkdir()
                (item / "inside.txt").write_text("nested payload", encoding="utf-8")
            else:
                item.write_text("native payload " + kind, encoding="utf-8")
            items = [item]
            if kind == "multiple":
                other = source / "second.txt"
                other.write_text("second payload", encoding="utf-8")
                items.append(other)
            hwnd = open_explorer(target)
            view = FolderTabView()
            views.append(view)
            view.setWindowTitle("Toolbox Windows drag " + kind)
            width = app.primaryScreen().availableGeometry().width()
            view.setGeometry(20, 40, min(660, width // 2 - 50), 720)
            view.set_folder(str(source))
            view.show()
            view.raise_()
            native.user.SetForegroundWindow(int(view.winId()))
            assert wait(lambda: view.model.rowCount(view.list_view.rootIndex()) == len(items))
            QtTest.QTest.qWait(350)
            for path in items:
                view.list_view.selectionModel().select(
                    view.model.index(str(path)), QtCore.QItemSelectionModel.SelectionFlag.Select
                )
            rect = view.tile_delegate.card_rect(
                view.list_view.visualRect(view.model.index(str(item)))
            )
            point = view.list_view.viewport().mapToGlobal(rect.center())
            native.require_explorer_point(hwnd, width * 3 // 4, 540)
            drag(
                (point.x(), point.y()),
                (width * 3 // 4, 540),
                copy=kind == "copy",
                cancel=kind == "cancel",
            )
            if kind == "cancel":
                passed = all(p.exists() and not (target / p.name).exists() for p in items)
            else:
                passed = wait(lambda: all((target / p.name).exists() for p in items))
                passed = passed and all(p.exists() == (kind == "copy") for p in items)
            if passed and kind == "folder":
                passed = (target / item.name / "inside.txt").read_text(
                    encoding="utf-8"
                ) == "nested payload"
            elif passed and kind != "cancel":
                passed = (target / item.name).read_text(
                    encoding="utf-8"
                ) == "native payload " + kind
            result = {
                "case": "outgoing-" + kind,
                "passed": passed,
                "source_exists": [p.exists() for p in items],
                "destination_exists": [(target / p.name).exists() for p in items],
            }
            results.append(result)
            app.primaryScreen().grabWindow(0).save(
                str(reports / ("native-outgoing-" + kind + ".png"))
            )
            view.shutdown()
            view.close()
            native.user.PostMessageW(hwnd, 0x10, 0, 0)
            assert passed, result

        progress("native-delete-recycle-bin")
        app_name = "ToolboxVM-" + run_id
        main_window = MainWindow(app_name, config_dir=scratch / "config")
        folder = scratch / "delete-fixture"
        folder.mkdir()
        file = folder / ("Toolbox-" + run_id + ".txt")
        file.write_text("recycle payload", encoding="utf-8")
        child = folder / ("Toolbox-Folder-" + run_id)
        child.mkdir()
        (child / "nested.txt").write_text("recycle nested payload", encoding="utf-8")
        keep = folder / "untouched.txt"
        keep.write_text("keep")
        ctx = main_window._create_new_folder_tab()
        main_window._bind_folder_tab(ctx, str(folder))
        main_window.resize(820, 740)
        main_window.show()
        main_window.tab_widget.setCurrentWidget(ctx.page)
        view = ctx.folder_view
        assert wait(lambda: view.model.rowCount(view.list_view.rootIndex()) == 3)
        main_window.widgets[constants.WIDGET_FOLDER_DELETE_TO_TRASH_CHECKBOX].setChecked(True)
        main_window._apply_pending_settings()
        main_window.tab_widget.setCurrentWidget(ctx.page)
        view.list_view.setFocus()
        native.user.SetForegroundWindow(int(main_window.winId()))
        assert wait(view.list_view.hasFocus)
        for item in (file, child):
            view.list_view.selectionModel().select(
                view.model.index(str(item)), QtCore.QItemSelectionModel.SelectionFlag.Select
            )
        complete = []
        view._move_service.finished.connect(lambda job, result: complete.append(result))
        QtTest.QTest.keyClick(view.list_view, QtCore.Qt.Key.Key_Delete)
        assert wait(lambda: bool(complete))
        trash_pending = complete[0].moved
        assert not complete[0].errors, complete[0].errors
        assert not file.exists() and not child.exists() and keep.exists()
        assert wait(lambda: view.model.rowCount(view.list_view.rootIndex()) == 1)
        results.append(
            {
                "case": "delete-to-system-recycle-bin",
                "passed": True,
                "moved": complete[0].moved,
                "untouched_preserved": keep.read_text() == "keep",
            }
        )
        results[-1]["contents_verified_and_restored"] = restore_test_trash(trash_pending, scratch)
        trash_pending = []
        main_window.grab().save(str(reports / "native-delete.png"))
        main_window.tab_widget.setCurrentWidget(main_window.settings_tab)
        tabs = main_window.settings_tab.findChild(QtWidgets.QTabWidget)
        tabs.setCurrentIndex(next(i for i in range(tabs.count()) if tabs.tabText(i) == "System"))
        app.processEvents()
        main_window.grab().save(str(reports / "native-settings.png"))
        main_window.tab_widget.setCurrentWidget(main_window.help_tab)
        area = main_window.help_tab.findChild(QtWidgets.QScrollArea)
        section = next(
            section
            for section in main_window.help_tab.findChildren(QtWidgets.QWidget, "help_section")
            if section.findChild(QtWidgets.QLabel, "help_section_title").text()
            == "Folder-Tab Menus and Trash"
        )
        area.verticalScrollBar().setValue(section.y() - 14)
        app.processEvents()
        main_window.grab().save(str(reports / "native-help.png"))
        report = {
            "schema": 1,
            "test": "windows-native-folder-actions",
            "passed": all(item["passed"] for item in results),
            "qt_platform": app.platformName(),
            "cases": results,
            "fixtures": str(scratch),
        }
    except Exception:
        report = {
            "schema": 1,
            "test": "windows-native-folder-actions",
            "passed": False,
            "cases": results,
            "error": traceback.format_exc(),
            "fixtures": str(scratch),
        }
        app.primaryScreen().grabWindow(0).save(str(reports / "native-failure.png"))
    finally:
        native.button(False)
        native.key(0x11, False)
        native.key(0x1B, False)
        for view in views:
            if not view._closed:
                view.shutdown()
                view.close()
        for hwnd in explorers:
            native.user.PostMessageW(hwnd, 0x10, 0, 0)
        if main_window is not None:
            main_window._begin_shutdown()
            main_window.close()
        if trash_pending:
            try:
                restore_test_trash(trash_pending, scratch)
            except Exception:
                report["passed"] = False
                report["restore_error"] = traceback.format_exc()
    return finish(report, "native-results.json")


if __name__ == "__main__":
    raise SystemExit(main())
