"""Move unique test files/folders onto an observed Desktop point and return them."""

import json
from pathlib import Path
import subprocess
import sys
import time
import traceback
import uuid
from runtime import configure, finish, parser, require_fresh_report
from native_support import Native, require_native_screen

cli = parser(__doc__)
cli.add_argument(
    "--desktop-x", type=int, required=True, help="Observed empty Desktop screen coordinate"
)
cli.add_argument("--desktop-y", type=int, required=True)
args = cli.parse_args()
context = configure(args)
ROOT, REPORTS = context.work, context.reports
sys.path.insert(0, str(context.project))
from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402 - select the guest project and native Qt platform before imports
from app.ui.tabs.folder_tab import FolderTabView  # noqa: E402 - select the guest project and native Qt platform before imports
from app.services.file_moves import _rename_noreplace  # noqa: E402 - select the guest project and native Qt platform before imports

require_fresh_report(context, "desktop-results.json")
app = QtWidgets.QApplication([])
require_native_screen(app)
app.setQuitOnLastWindowClosed(False)
desktop = Path(
    QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.DesktopLocation)
)
native = Native()
tag = uuid.uuid4().hex[:10]
root = ROOT / ("desktop-probe-" + tag)
root.mkdir()
results, views = [], []
owned_items = []


def wait(condition):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        app.processEvents()
        if condition():
            return True
        QtTest.QTest.qWait(25)
    return bool(condition())


try:
    for kind in ("file", "folder"):
        source = root / kind
        source.mkdir()
        item = source / ("ToolboxVMTest-" + tag + (".txt" if kind == "file" else "-folder"))
        if kind == "file":
            item.write_text("actual Desktop payload", encoding="utf-8")
        else:
            item.mkdir()
            (item / "nested.txt").write_text("actual Desktop nested payload", encoding="utf-8")
        destination = desktop / item.name
        assert not destination.exists()
        owned_items.append((item, destination))
        view = FolderTabView()
        views.append(view)
        view.setWindowTitle("Toolbox actual Windows Desktop test")
        view.setGeometry(20, 40, 660, 720)
        view.set_folder(str(source))
        view.show()
        view.raise_()
        native.user.SetForegroundWindow(int(view.winId()))
        assert wait(lambda: view.model.rowCount(view.list_view.rootIndex()) == 1)
        QtTest.QTest.qWait(1000)
        view.list_view.selectionModel().select(
            view.model.index(str(item)), QtCore.QItemSelectionModel.SelectionFlag.Select
        )
        rect = view.tile_delegate.card_rect(view.list_view.visualRect(view.model.index(str(item))))
        point = view.list_view.viewport().mapToGlobal(rect.center())
        native.require_desktop_point(args.desktop_x, args.desktop_y)
        steps = [
            (250, "move", [point.x(), point.y()]),
            (450, "button", [True]),
            (650, "move", [point.x() + 25, point.y()]),
            (850, "move", [(point.x() + args.desktop_x) // 2, (point.y() + args.desktop_y) // 2]),
            (1050, "move", [args.desktop_x, args.desktop_y]),
            (1300, "move", [args.desktop_x + 3, args.desktop_y + 3]),
            (1700, "button", [False]),
        ]
        pointer_file = root / "pointer.json"
        pointer_file.write_text(json.dumps(steps))
        pointer = subprocess.Popen(
            [sys.executable, str(Path(__file__).with_name("pointer_steps.py")), str(pointer_file)]
        )
        assert wait(lambda: pointer.poll() is not None)
        assert wait(lambda: not item.exists() and destination.exists())
        if kind == "file":
            assert destination.read_text() == "actual Desktop payload"
        else:
            assert (destination / "nested.txt").read_text() == "actual Desktop nested payload"
        assert wait(lambda: view.model.rowCount(view.list_view.rootIndex()) == 0)
        app.primaryScreen().grabWindow(0).save(str(REPORTS / ("native-desktop-" + kind + ".png")))
        _rename_noreplace(destination, item)
        assert item.exists() and not destination.exists()
        results.append(
            {"case": "actual-desktop-" + kind, "passed": True, "test_item_restored": True}
        )
        view.shutdown()
        view.close()
    report = {"schema": 1, "test": "actual-windows-desktop-drop", "passed": True, "cases": results}
except Exception:
    report = {
        "schema": 1,
        "test": "actual-windows-desktop-drop",
        "passed": False,
        "cases": results,
        "error": traceback.format_exc(),
    }
finally:
    native.button(False)
    for view in views:
        if not view._closed:
            view.shutdown()
            view.close()
    for original, destination in owned_items:
        if destination.exists():
            try:
                _rename_noreplace(destination, original)
            except OSError:
                report["passed"] = False
                report.setdefault("cleanup_errors", []).append(str(destination))
raise SystemExit(finish(report, "desktop-results.json"))
