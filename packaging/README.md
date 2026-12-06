# Packaging

## Linux Mint 22.3 AppImage

The release artifact is one executable `.AppImage` file. PyInstaller creates an
internal `onedir` payload, which is copied into an AppDir and compressed by
`appimagetool`.

Prerequisites:

```bash
sudo apt install python3-venv desktop-file-utils libfuse2t64 \
  build-essential curl pkg-config xz-utils zlib1g-dev
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build-linux.txt
```

Build:

```bash
./scripts/build-bundled-ffmpeg.sh
APPIMAGETOOL=/absolute/path/to/appimagetool ./scripts/build-appimage.sh
```

The FFmpeg step builds reviewed LGPL-2.1-or-later `ffmpeg` and `ffprobe`
binaries from the pinned, unmodified official 7.0.2 source archive with statically
linked dav1d 1.5.4 (BSD-2-Clause) for AV1 software decoding. Install `meson`,
`ninja-build` and `nasm` alongside the existing C build dependencies. It also
creates the mandatory corresponding-source release and checksum in
`dist-source/`. Publish both source files beside every AppImage and DEB. The
AppImage build fails if the matching source release is absent or invalid.

The selected tool must match
`packaging/linux/appimagetool-x86_64.sha256`. A reviewed tool upgrade can be tested
by setting `TOOLBOX_APPIMAGETOOL_SHA256`; commit the new pinned checksum together
with the upgrade. `SOURCE_DATE_EPOCH` defaults to the current Git commit timestamp
and can be supplied explicitly by CI. `PYTHONHASHSEED=0` stabilizes the ordering of
PyInstaller's standard-library archive.

The build performs:

1. clean PyInstaller `onedir` build;
2. AppDir assembly with preserved symlinks;
3. desktop and AppStream validation;
4. headless AppDir smoke test;
5. ELF dependency scan;
6. AppImage creation;
7. SHA-256 generation;
8. normal and extract-and-run AppImage smoke tests.
9. renamed, space-containing, symlinked, and read-only-directory relocation tests;
10. a real XCB smoke test when the builder has an X11 session;
11. extracted-content checks for development files, glibc, accidental FFmpeg,
    and bundled XCB/XKB runtime resolution;
12. in a live X11 session, native window identity, icon metadata, resizing, clean
    window-manager shutdown, and XDG persistence.
13. a Qt scale-factor-2 startup check for the HiDPI code path.

The source-level native desktop drag regression can also be run separately:

```bash
./scripts/test-nemo-desktop-dnd.sh
```

It starts the real Nemo desktop and the production folder-tab widget on a
private Xvfb display and D-Bus session, then uses XTest pointer input to drag
files and folders between the two processes. It checks single and multiple
item moves, explicit copying, cancellation, destination contents, and source
removal. It never uses the user's display or Desktop directory. This complements
the automated Qt-model tests, which do not exercise the native X11 transport.
It requires `xvfb-run`, `xauth`, `dbus-run-session`, `nemo-desktop`, `xwininfo`,
and the X11/XTest runtime libraries. `TOOLBOX_PYTHON` can select a different
Python environment; the default is the project's `.venv/bin/python`.

The PyInstaller warning gate permits only imports that belong to other supported
Python platforms (`winreg`, `_winapi`, Java, VMS, and frozen-import internals).
Any new missing-module warning fails the Linux build and must be reviewed.

FFmpeg is never detected from the builder's `PATH`. Normal official builds use
the reviewed outputs from `scripts/build-bundled-ffmpeg.sh`. Explicit paths are
accepted only for controlled verification of binaries that match the committed
hash pins:

```bash
TOOLBOX_FFMPEG_BINARY=/path/to/ffmpeg \
TOOLBOX_FFPROBE_BINARY=/path/to/ffprobe \
./scripts/build-appimage.sh
```

Any intentional FFmpeg version, source, configure-profile, or binary change must
update the source and binary hash pins, `THIRD_PARTY_NOTICES.md`, the source
bundle, and all release artifacts in one reviewed change.

Final release verification:

```bash
./scripts/verify-linux-release.sh \
  dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
```

The `.sha256` file contains a relative filename and therefore remains usable after
the release files are moved together. The corresponding-source `.sha256` follows
the same rule.

To create the native Mint/Ubuntu package from the same verified payload:

```bash
./scripts/build-deb.sh \
  dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
```

The DEB acceptance test extracts the package without root access, validates its
metadata and desktop integration, runs a frozen smoke test, verifies private
FFmpeg placement, and confirms bundled XCB/XKB resolution. Installing the DEB
does not require FUSE.

To compare two repeat builds:

```bash
./scripts/compare-appimage-contents.sh first.AppImage second.AppImage
```

The build fixes the PyInstaller hash seed and normalizes every SquashFS file
timestamp to `SOURCE_DATE_EPOCH`. SquashFS creation uses one worker to avoid
nondeterministic parallel block ordering.
Repeat builds with the same sources and toolchain are expected to be bit-identical.
If hashes still differ, the comparison script distinguishes an archive-metadata
difference from an actual payload difference.

## Windows release

Official Windows x86_64 packages are built only on Windows:

```powershell
py -3.11 -m venv .venv-release
.venv-release\Scripts\python.exe -m pip install -r requirements-build-windows.txt
.venv-release\Scripts\Activate.ps1
.\scripts\build-windows-release.ps1
```

The PowerShell builder enforces the reviewed PySide6 and PyInstaller versions,
prepares and embeds the Python, Qt, PyInstaller, Toolbox, and third-party
notices, runs the frozen EXE smoke test, and creates EXE/ZIP SHA-256 files.
`.github/workflows/build-windows-release.yml` is the official isolated builder.
It uses Python 3.11.9 x64 and exact dependencies from
`requirements-build-windows.txt`. The Windows EXE includes the pinned FFmpeg
and FFprobe programs with dav1d for AV1 previews. Publish the matching
corresponding-source archive and its SHA-256 file alongside the Windows
downloads. The media build and its license notices are documented in
[`windows/FFMPEG-SOURCE.md`](windows/FFMPEG-SOURCE.md).
