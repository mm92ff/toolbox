"""Observed Windows Explorer windows and native input primitives."""

import ctypes
from ctypes import wintypes


class Native:
    def __init__(self):
        self.user = ctypes.windll.user32
        self.user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.user.MoveWindow.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.BOOL,
        ]
        self.user.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self.callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def explorer(self, title):
        found = []

        @self.callback_type
        def visit(hwnd, _param):
            text, kind = ctypes.create_unicode_buffer(1024), ctypes.create_unicode_buffer(128)
            self.user.GetWindowTextW(hwnd, text, 1024)
            self.user.GetClassNameW(hwnd, kind, 128)
            if kind.value == "CabinetWClass" and title in text.value:
                found.append(int(hwnd))
            return True

        self.user.EnumWindows(visit, 0)
        return found[0] if found else None

    def point(self, x, y):
        self.user.SetCursorPos(int(x), int(y))

    def button(self, down):
        self.user.mouse_event(2 if down else 4, 0, 0, 0, 0)

    def key(self, code, down):
        self.user.keybd_event(code, 0, 0 if down else 2, 0)

    def window_at(self, x, y):
        self.user.WindowFromPoint.argtypes = [wintypes.POINT]
        self.user.WindowFromPoint.restype = wintypes.HWND
        return self.user.WindowFromPoint(wintypes.POINT(x, y))

    def require_explorer_point(self, hwnd, x, y):
        self.user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.user.GetAncestor.restype = wintypes.HWND
        if self.user.GetAncestor(self.window_at(x, y), 2) != hwnd:
            raise RuntimeError("The own Explorer drop target is covered by another window")

    def require_desktop_point(self, x, y):
        self.user.GetParent.argtypes = [wintypes.HWND]
        self.user.GetParent.restype = wintypes.HWND
        hwnd = self.window_at(x, y)
        while hwnd:
            kind = ctypes.create_unicode_buffer(128)
            self.user.GetClassNameW(hwnd, kind, 128)
            if kind.value in {"Progman", "WorkerW"}:
                return
            hwnd = self.user.GetParent(hwnd)
        raise RuntimeError(
            "Choose an observed, empty Windows Desktop point with --desktop-x/--desktop-y"
        )


def require_native_screen(app):
    screen = app.primaryScreen()
    size = screen.availableGeometry()
    if screen.devicePixelRatio() != 1.0 or size.width() < 1280 or size.height() < 800:
        raise RuntimeError(
            "Native pointer probes currently require >=1280x800 and Windows scaling 100%"
        )
