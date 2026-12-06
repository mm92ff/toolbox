"""Native Qt/X11 -> Nemo desktop drops. Launched only by the isolated wrapper."""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


class Pointer:
    """XTest input on the wrapper's private Xvfb server, never the user's seat."""

    def __init__(self) -> None:
        self.x11 = ctypes.CDLL("libX11.so.6")
        self.xtest = ctypes.CDLL("libXtst.so.6")
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XFlush.argtypes = [ctypes.c_void_p]
        self.x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        self.x11.XStringToKeysym.restype = ctypes.c_ulong
        self.x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.x11.XKeysymToKeycode.restype = ctypes.c_uint
        self.xtest.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.xtest.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.xtest.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.display = self.x11.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError("Cannot open isolated X11 display")

    def motion(self, x, y):
        self.xtest.XTestFakeMotionEvent(self.display, 0, x, y, 0)
        self.x11.XFlush(self.display)

    def button(self, down):
        self.xtest.XTestFakeButtonEvent(self.display, 1, int(down), 0)
        self.x11.XFlush(self.display)

    def key(self, name, down):
        code = self.x11.XKeysymToKeycode(self.display, self.x11.XStringToKeysym(name.encode()))
        self.xtest.XTestFakeKeyEvent(self.display, code, int(down), 0)
        self.x11.XFlush(self.display)

    def close(self):
        self.button(False)
        self.key("Control_L", False)
        self.key("Escape", False)
        self.x11.XCloseDisplay(self.display)


def main() -> int:
    display = os.environ.get("DISPLAY", "")
    if (
        os.environ.get("TOOLBOX_NATIVE_DND_ISOLATED") != "1"
        or not display or display == ":0" or "DBUS_SESSION_BUS_ADDRESS" not in os.environ
    ):
        raise RuntimeError("Use test-nemo-desktop-dnd.sh to create an isolated display and bus")
    with tempfile.TemporaryDirectory(prefix="toolbox-native-dnd-") as scratch:
        root = Path(scratch)
        desktop = root / "Desktop"
        desktop.mkdir()
        for name in ("config", "data", "cache", "runtime"):
            (root / name).mkdir(mode=0o700)
        os.environ.update({
            "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_DATA_HOME": str(root / "data"),
            "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_RUNTIME_DIR": str(root / "runtime"),
            "XDG_CURRENT_DESKTOP": "X-Cinnamon",
            "GSETTINGS_BACKEND": "memory",
            "GIO_USE_VFS": "local",
            "GTK_USE_PORTAL": "0",
            "QT_NO_XDG_DESKTOP_PORTAL": "1",
            "XDG_SESSION_DESKTOP": "toolbox-native-test",
            "DESKTOP_SESSION": "toolbox-native-test",
        })
        (root / "config" / "user-dirs.dirs").write_text(f'XDG_DESKTOP_DIR="{desktop}"\n')

        # Import Qt only after the private XDG directories are configured.
        from PySide6 import QtCore, QtGui, QtTest, QtWidgets

        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from app.ui.tabs.folder_tab import FolderTabView

        app = QtWidgets.QApplication([])
        app.setQuitOnLastWindowClosed(False)
        if Path(QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.DesktopLocation)) != desktop:
            raise RuntimeError("Desktop isolation failed")
        pointer = Pointer()
        log = (root / "nemo.log").open("w+")
        nemo = subprocess.Popen(["nemo-desktop"], stdout=log, stderr=log)
        views = []
        results = []

        def wait_for(predicate, timeout=8.0):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                app.processEvents()
                if predicate():
                    return True
                QtTest.QTest.qWait(25)
            return bool(predicate())

        def desktop_ready():
            if nemo.poll() is not None:
                raise RuntimeError("Nemo desktop exited before the drag test")
            windows = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True, check=True)
            return '"Desktop"' in windows.stdout

        def trial(kind):
            origin = root / f"source-{kind}"
            origin.mkdir()
            if kind == "folder":
                item = origin / "Ordner mit Umlaut ä"
                item.mkdir()
                (item / "inside.txt").write_text("nested content", encoding="utf-8")
            else:
                item = origin / f"Datei ä #50% {kind}.txt"
                item.write_text(f"native payload {kind}", encoding="utf-8")
            items = [item]
            if kind == "multiple":
                other = origin / "second.txt"
                other.write_text("second payload", encoding="utf-8")
                items.append(other)
            view = FolderTabView()
            views.append(view)
            view.setWindowTitle("Toolbox native desktop drop test")
            view.setGeometry(20, 40, 500, 650)
            view.set_folder(str(origin))
            view.show()
            view.raise_()
            assert wait_for(lambda: view.model.rowCount(view.list_view.rootIndex()) == len(items))
            QtTest.QTest.qWait(150)
            selection = view.list_view.selectionModel()
            for path in items:
                selection.select(view.model.index(str(path)), QtCore.QItemSelectionModel.SelectionFlag.Select)
            first = view.model.index(str(item))
            rect = view.tile_delegate.card_rect(view.list_view.visualRect(first))
            point = view.list_view.viewport().mapToGlobal(rect.center())
            target = (1050, 600)
            # Timed real XTest input continues while QDrag.exec runs its nested
            # native event loop. No QDrag, receiver, or transport is replaced.
            steps = [
                (50, lambda: pointer.motion(point.x(), point.y())),
                (130, lambda: pointer.button(True)),
                (220, lambda: pointer.motion(point.x() + 30, point.y())),
                (330, lambda: pointer.motion(550, 400)),
                (450, lambda: pointer.motion(*target)),
                (650, lambda: pointer.motion(target[0] + 4, target[1] + 4)),
            ]
            if kind == "copy":
                steps.append((550, lambda: pointer.key("Control_L", True)))
            if kind == "cancel":
                steps.extend([
                    (750, lambda: pointer.key("Escape", True)),
                    (790, lambda: pointer.key("Escape", False)),
                ])
            steps.append((900, lambda: pointer.button(False)))
            steps.append((1000, lambda: pointer.key("Control_L", False)))
            for delay, callback in steps:
                QtCore.QTimer.singleShot(delay, callback)
            # An independent timer also releases a drag if the target rejects it.
            cancel_timer = QtCore.QTimer()
            cancel_timer.setSingleShot(True)
            cancel_timer.timeout.connect(QtGui.QDrag.cancel)
            cancel_timer.start(6500)
            if kind == "cancel":
                QtTest.QTest.qWait(1300)
                success = all(p.exists() and not (desktop / p.name).exists() for p in items)
            else:
                success = wait_for(lambda: all((desktop / p.name).exists() for p in items), timeout=7.0)
                success = success and all(p.exists() == (kind == "copy") for p in items)
            if success and kind == "folder":
                success = (desktop / item.name / "inside.txt").read_text(encoding="utf-8") == "nested content"
            elif success and kind != "cancel":
                success = (desktop / item.name).read_text(encoding="utf-8") == f"native payload {kind}"
            if success and kind not in {"cancel", "copy"}:
                success = wait_for(lambda: view.model.rowCount(view.list_view.rootIndex()) == 0)
            report = {
                "case": kind, "passed": success,
                "source_exists": [p.exists() for p in items],
                "desktop_exists": [(desktop / p.name).exists() for p in items],
            }
            results.append(report)
            cancel_timer.stop()
            print(json.dumps(report, ensure_ascii=False), flush=True)
            QtTest.QTest.qWait(200)
            view.shutdown()
            view.close()
            view.deleteLater()
            app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            if not success:
                raise AssertionError(f"Native Nemo desktop drop failed: {kind}")

        try:
            if not wait_for(desktop_ready, timeout=30):
                windows = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True)
                print(windows.stdout, file=sys.stderr)
                raise RuntimeError("Nemo desktop window did not appear")
            for kind in ("file", "folder", "multiple", "copy", "cancel"):
                trial(kind)
            print("PASS: 5 native Qt/X11 -> Nemo desktop drag cases", flush=True)
            return 0
        finally:
            pointer.close()
            for view in views:
                try:
                    view.shutdown()
                except RuntimeError:
                    pass
            nemo.terminate()
            try:
                nemo.wait(timeout=5)
            except subprocess.TimeoutExpired:
                nemo.kill()
                nemo.wait()
            if not results or not all(r["passed"] for r in results):
                log.flush()
                log.seek(0)
                print(log.read()[-6000:], file=sys.stderr)
            log.close()


if __name__ == "__main__":
    raise SystemExit(main())
