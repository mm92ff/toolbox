"""Move actual Explorer files and folders into the production folder tab."""

from __future__ import annotations
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback
import uuid
from runtime import configure, finish, parser, progress, require_fresh_report
from native_support import Native, require_native_screen

context = configure(parser(__doc__).parse_args())
ROOT, REPORTS = context.work, context.reports
sys.path.insert(0, str(context.project))
from PySide6 import QtWidgets, QtTest  # noqa: E402 - select the guest project and native Qt platform before imports
from app.ui.tabs.folder_tab import FolderTabView  # noqa: E402 - select the guest project and native Qt platform before imports


def main():
    require_fresh_report(context, "incoming-results.json")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    require_native_screen(app)
    native = Native()
    unique = uuid.uuid4().hex[:10]
    root = ROOT / ("incoming-" + unique)
    root.mkdir()
    reports = REPORTS
    results, views, explorers = [], [], []

    def wait(condition, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if condition():
                return True
            QtTest.QTest.qWait(25)
        return bool(condition())

    def item_point(hwnd, item):
        ps = """$ErrorActionPreference='Stop'; Add-Type -AssemblyName UIAutomationClient; Add-Type -AssemblyName UIAutomationTypes;
$root=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]HWND);
$items=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition);
foreach($element in $items){$current=$element.Current; if(($current.Name -eq 'FILENAME' -or $current.Name -eq 'STEM') -and $current.BoundingRectangle.Width -gt 0){$r=$current.BoundingRectangle; @{x=[int]($r.X+[Math]::Min(60,$r.Width/2));y=[int]($r.Y+$r.Height/2);name=$current.Name;type=$current.ControlType.ProgrammaticName} | ConvertTo-Json -Compress; exit 0}}; throw 'Test file item was not found in the own Explorer window' """
        ps = (
            ps.replace("HWND", str(hwnd))
            .replace("FILENAME", item.name.replace("'", "''"))
            .replace("STEM", item.stem.replace("'", "''"))
        )
        data = subprocess.check_output(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        return json.loads(data)

    try:
        for kind in ("file", "folder"):
            progress("native-incoming-" + kind)
            source = root / ("Toolbox Source " + kind + " " + unique)
            target = root / ("target-" + kind)
            source.mkdir()
            target.mkdir()
            item = source / (
                "incoming-folder-" + unique if kind == "folder" else "incoming-" + unique + ".txt"
            )
            if kind == "folder":
                item.mkdir()
                (item / "inside.txt").write_text("incoming nested", encoding="utf-8")
            else:
                item.write_text("incoming file", encoding="utf-8")
            subprocess.Popen(["explorer.exe", str(source)])
            assert wait(lambda: native.explorer(source.name)), "Own source Explorer did not appear"
            hwnd = native.explorer(source.name)
            explorers.append(hwnd)
            width = app.primaryScreen().availableGeometry().width()
            native.user.MoveWindow(hwnd, width // 2, 30, width // 2 - 20, 760, True)
            native.user.SetForegroundWindow(hwnd)
            QtTest.QTest.qWait(600)
            view = FolderTabView()
            views.append(view)
            view.setWindowTitle("Toolbox Windows incoming " + kind)
            view.setGeometry(20, 40, min(660, width // 2 - 50), 720)
            view.set_folder(str(target))
            view.show()
            assert wait(lambda: view.isVisible())
            native.user.SetForegroundWindow(hwnd)
            QtTest.QTest.qWait(300)
            source_point = item_point(hwnd, item)
            point = view.list_view.viewport().mapToGlobal(
                view.list_view.viewport().rect().center()
            )
            origin, destination = (source_point["x"], source_point["y"]), (point.x(), point.y())
            steps = [
                (250, "move", origin),
                (450, "button", [True]),
                (650, "move", [origin[0] - 25, origin[1]]),
                (
                    850,
                    "move",
                    [(origin[0] + destination[0]) // 2, (origin[1] + destination[1]) // 2],
                ),
                (1050, "move", destination),
                (1300, "move", [destination[0] + 3, destination[1] + 3]),
                (1700, "button", [False]),
            ]
            path = root / "pointer.json"
            path.write_text(json.dumps(steps))
            pointer = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("pointer_steps.py")), str(path)]
            )
            assert wait(lambda: pointer.poll() is not None), (
                "Independent pointer worker did not finish"
            )
            passed = wait(
                lambda: (
                    not item.exists() and (target / item.name).exists() and view._move_job is None
                )
            )
            if passed and kind == "folder":
                passed = (target / item.name / "inside.txt").read_text() == "incoming nested"
            elif passed:
                passed = (target / item.name).read_text() == "incoming file"
            assert wait(
                lambda: view.model.rowCount(view.list_view.rootIndex()) == (1 if passed else 0)
            )
            results.append(
                {
                    "case": "incoming-" + kind,
                    "passed": passed,
                    "source_exists": item.exists(),
                    "destination_exists": (target / item.name).exists(),
                    "explorer_item": source_point,
                }
            )
            app.primaryScreen().grabWindow(0).save(
                str(reports / ("native-incoming-" + kind + ".png"))
            )
            view.shutdown()
            view.close()
            native.user.PostMessageW(hwnd, 0x10, 0, 0)
            assert passed, results[-1]
        report = {
            "schema": 1,
            "test": "windows-explorer-into-folder-tab",
            "passed": True,
            "cases": results,
        }
    except Exception:
        report = {
            "schema": 1,
            "test": "windows-explorer-into-folder-tab",
            "passed": False,
            "cases": results,
            "error": traceback.format_exc(),
        }
        app.primaryScreen().grabWindow(0).save(str(reports / "incoming-failure.png"))
    finally:
        native.button(False)
        for view in views:
            if not view._closed:
                view.shutdown()
                view.close()
        for hwnd in explorers:
            native.user.PostMessageW(hwnd, 0x10, 0, 0)
    return finish(report, "incoming-results.json")


if __name__ == "__main__":
    raise SystemExit(main())
