# -*- mode: python ; coding: utf-8 -*-

import os
import sys
import re
import runpy
from pathlib import Path


# In PyInstaller spec execution, __file__ may be undefined.
project_root = Path(globals().get("SPECPATH", os.getcwd())).resolve()
app_icon_png = project_root / "app" / "assets" / "one.png"
app_icon_ico = project_root / "app" / "assets" / "one.ico"
exe_icon = str(app_icon_ico) if app_icon_ico.is_file() else None
datas: list[tuple[str, str]] = []
if app_icon_png.is_file():
    datas.append((str(app_icon_png), "app/assets"))

for release_document in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"):
    document_path = project_root / release_document
    if not document_path.is_file():
        raise FileNotFoundError(f"Required release document is missing: {document_path}")
    datas.append((str(document_path), "."))

windows_license_dir = os.environ.get("TOOLBOX_WINDOWS_LICENSE_DIR", "").strip()
if windows_license_dir:
    license_root = Path(windows_license_dir).expanduser().resolve()
    required_license_files = (
        "PYTHON-LICENSE.txt",
        "PYINSTALLER-COPYING.txt",
        "QT-LGPL-3.0.txt",
        "QT-GPL-3.0.txt",
        "WINDOWS-BUILD-INFO.txt",
    )
    for license_name in required_license_files:
        license_path = license_root / license_name
        if not license_path.is_file():
            raise FileNotFoundError(f"Required Windows license file is missing: {license_path}")
        datas.append((str(license_path), "licenses"))


def _explicit_optional_binary(binary_name: str, env_var: str) -> tuple[str, str] | None:
    env_override = os.environ.get(env_var, "").strip()
    if not env_override:
        return None
    binary_path = Path(env_override).expanduser().resolve()
    if not binary_path.is_file():
        raise FileNotFoundError(f"{env_var} does not point to a file: {binary_path}")
    return (str(binary_path), ".")


def _optional_ffmpeg_binaries() -> list[tuple[str, str]]:
    if os.name == "nt":
        sys.path.insert(0, str(project_root / "scripts"))
        from windows_ffmpeg import verify_runtime

        configured = [os.environ.get(key, "").strip() for key in (
            "TOOLBOX_FFMPEG_BINARY", "TOOLBOX_FFPROBE_BINARY",
        )]
        if any(configured) and not all(configured):
            raise ValueError("Both reviewed Windows media binaries must be selected together")
        runtime = (
            Path(configured[0]).resolve().parent if all(configured)
            else project_root / "thirdparty" / "windows-ffmpeg"
        )
        if all(configured) and Path(configured[1]).resolve() != runtime / "ffprobe.exe":
            raise ValueError("Windows FFprobe must come from the same verified media runtime")
        verified = verify_runtime(runtime)
        for name in verified["notices"]:
            datas.append((str(runtime / name), "licenses/windows-ffmpeg"))
        datas.append((str(project_root / "packaging/windows/FFMPEG-SOURCE.md"), "licenses/windows-ffmpeg"))
        return [(str(runtime / name), ".") for name in verified["binaries"]]

    ffmpeg_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    ffprobe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"

    entries: list[tuple[str, str]] = []
    ffmpeg_entry = _explicit_optional_binary(ffmpeg_name, "TOOLBOX_FFMPEG_BINARY")
    if ffmpeg_entry is not None:
        entries.append(ffmpeg_entry)
    ffprobe_entry = _explicit_optional_binary(ffprobe_name, "TOOLBOX_FFPROBE_BINARY")
    if ffprobe_entry is not None:
        entries.append(ffprobe_entry)
    return entries


def _windows_version_info():
    if os.name != "nt":
        return None
    from PyInstaller.utils.win32.versioninfo import (
        VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct,
        VarFileInfo, VarStruct,
    )
    version = runpy.run_path(str(project_root / "app/constants.py"))["VERSION"]
    major, minor = (int(value) for value in re.match(r"(\d+)\.(\d+)", version).groups())
    numeric = (major, minor, 0, 0)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numeric, prodvers=numeric, mask=0x3f,
                          flags=2 if "beta" in version else 0, OS=0x40004,
                          fileType=1, subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("ProductName", "Toolbox"),
            StringStruct("FileDescription", "Toolbox desktop launcher"),
            StringStruct("FileVersion", f"{major}.{minor}.0.0"),
            StringStruct("ProductVersion", version),
            StringStruct("OriginalFilename", f"Toolbox-{version}-windows-x86_64.exe"),
        ])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])],
    )

# Lightweight exclusions: keep QtCore/QtGui/QtWidgets path, strip heavy optional Qt stacks.
qt_excludes = [
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetworkAuth",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    "PySide6.QtXml",
    "PySide6.QtXmlPatterns",
]

a = Analysis(
    [str(project_root / "main.py")],
    pathex=[str(project_root)],
    binaries=_optional_ffmpeg_binaries(),
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=qt_excludes,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="toolbox_lightweight",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=exe_icon,
    version=_windows_version_info(),
)
