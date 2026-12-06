# Toolbox

Cross-platform desktop toolbox launcher built with Python and PySide6.

| Platform | Supported forms | Release scope |
| --- | --- | --- |
| Windows | Python source and PyInstaller `.exe` | Windows launcher and EXE build are supported |
| Linux | Python source, AppImage, and native `.deb` | Linux Mint 22.3 Cinnamon x86_64 is the primary tested release target |

Ready-made AppImage, DEB, and EXE packages include their Python and PySide6
runtimes; a separate Python installation is needed only to run or build from
source.

## Current Version

- Version: `0.48-beta`
- Linux AppImage build output: `dist-appimage/Toolbox-0.48-beta-x86_64.AppImage`
- Linux DEB build output: `dist-deb/Toolbox-0.48-beta-amd64.deb`
- Windows executable build output: `dist-windows/Toolbox-0.48-beta-windows-x86_64.exe`

## Screenshots

![Toolbox screenshot 1](screenshots/one.png)
![Toolbox screenshot 2](screenshots/two.png)

## Highlights

- Multiple toolbox tabs with reorder/visibility management
- Folder button beside `+` creates a linked folder tab: drop one folder to show
  its contents, with automatic updates and a folder link saved across restarts.
  Folder tabs load directory entries in the background and display them in
  batches. Double-click subfolders to browse and files to open them; the back
  and home buttons return towards the linked folder. Missing folders keep their
  saved link. Once linked, dropping files or folders into the tab moves them
  into the currently displayed directory. Moves run in the background with
  progress and cancellation; existing names receive a numbered suffix instead
  of being overwritten. Cross-filesystem copies complete before originals are
  removed. The first drop into an unlinked tab only links that folder.
  Drag selected files or folders out to a file manager or another linked folder
  tab to move them there. Outgoing drags default to Move and also allow Copy;
  the destination performs the operation. Cancelled drags keep the originals,
  and dropping into a normal toolbox tab only creates references.
  Folder tabs use the same card sizes, fonts, spacing, and frame/highlight colors
  as the toolbox, with embedded AppImage icons and visible-folder element counts.
  Right-click empty space to sort by name or type, set/reset the tab background,
  or open the currently displayed folder in the system file manager. Folder-tab
  sorting is saved with the link; manual section and row actions are disabled.
  Right-click a card to open/start it, open its location, rename the real entry,
  move it to the system trash, or inspect read-only filesystem properties.
  Subfolders can open inside the tab or in the file manager. Executable files
  support one-time launch parameters (Linux `.desktop` shortcuts excluded).
  Multiple selections support opening and trashing together; rename and
  properties apply to one entry. Renaming never overwrites an existing name,
  and unavailable trash never falls back to permanent deletion. Directory
  sizes are calculated in the background, with estimates for large trees.
  Settings → System → Ordner-Tabs optionally enables Delete to move selected
  files/folders to the system trash. It is off by default, saved across restarts,
  and applies only while the folder file view has keyboard focus.
- Multiple synchronized windows in one safe application process (`Ctrl+N`)
- Drag-and-drop app entries and section separators
- Multi-select movement with structure-preserving behavior
- Grid snapping with optional auto-compaction
- Separator protection and snapping with conflict hints
- Per-section and global separator/title color management (all tabs)
- Configurable separator spacing with separate `Gap Above` and `Gap Below`
- Per-tab canvas background color via right-click menu
- Automatic or manually adjustable tile-title font size in Settings
- Persistent per-folder icon sizes directly in the open folder's breadcrumb bar
- Responsive folder grids and an optional responsive layout for normal toolbox tabs
- Independently configurable system-tray visibility and minimize-on-close behavior
- Tool launch options (args, working dir, wait mode, admin)
- Image-file thumbnail previews with `Fit` / `Fill and crop`
- Video-file thumbnail previews (ffmpeg-based)
- FFmpeg source detection with status display in Settings (env/manual/system/internal)
- Manual FFmpeg path field in Settings (with browse + rescan)
- Hover-enlarged media preview (optional, configurable in Settings)
- Persistent thumbnail cache with pre-generated `normal` + `HQ` variants
- Broken-entry diagnostics and optional cleanup
- Linux `.desktop` metadata, native theme icons, monitored launch failures, and
  `%f` / `%F` / `%u` / `%U` tile-drop support
- JSON import/export for toolbox state and UI settings
- Keyboard undo/redo (`Ctrl+Z`, `Ctrl+Y`)

## Source requirements

- Python 3.11 or newer for the application source
- PySide6
- pytest (for running tests)
- `ffmpeg` (optional for source runs, only needed for video thumbnail previews)

The Windows setup script intentionally uses Python 3.11. Linux Mint 22.3 uses
Python 3.12. Official Linux packages and Windows EXEs include reviewed FFmpeg/FFprobe
builds and corresponding-source releases.

## Windows Setup

For repeatable tests from a Linux host in Virtual Machine Manager, use the
[project-local Windows VM guide](docs/windows-vm-testing.md) and the helpers in
[`scripts/windows-vm/`](scripts/windows-vm/). The
[2026-11-06 test report](docs/test-results/windows/2026-11-06.md) records the
verified Windows build, practical file-operation tests, and limitations.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -r requirements-dev.txt
```

## Run

```powershell
.venv\Scripts\python.exe main.py
```

On Windows, `start-toolbox.bat` is the recommended launcher. It creates the `.venv`
with Python 3.11 when needed, installs missing runtime dependencies, and starts the GUI
with `.venv\Scripts\pythonw.exe`.

## Build the Windows EXE

The official Windows x86_64 release is built on Windows with Python 3.11.9 and
the exact dependencies in `requirements-build-windows.txt`:

```powershell
py -3.11 -m venv .venv-release
.venv-release\Scripts\python.exe -m pip install -r requirements-build-windows.txt
.venv-release\Scripts\Activate.ps1
.\scripts\build-windows-release.ps1
```

The script embeds the Toolbox and runtime license notices, runs a frozen EXE
smoke test, and produces a portable ZIP plus SHA-256 files in `dist-windows/`.
The manual GitHub workflow `.github/workflows/build-windows-release.yml` performs
the same isolated build on Windows Server 2022 and uploads only validated files.

The interactive `_pyinstaller_venv_spec_v3.3_debug_fixed.bat` remains available
for development builds, but its output is not an official release artifact.

Official Windows EXEs include FFmpeg/FFprobe with dav1d AV1 software decoding.
Video previews work without installing codecs or FFmpeg; enable **Use video
preview thumbnails (ffmpeg)** in Settings. The build verifies pinned inputs,
checks all six video-format fixtures, and tests the actual onefile EXE using only
its bundled decoder. Frozen child processes run without console windows.

Build the pinned Windows media inputs on Ubuntu 24.04 / Mint first:

```bash
./scripts/build-windows-ffmpeg.sh
```

Transfer the runtime ZIP and matching source archive from `dist-source/` to
Windows, then prepare them before building:

```powershell
python scripts/windows_ffmpeg.py prepare --archive C:\media\windows-ffmpeg.zip --source-archive C:\media\windows-ffmpeg-source.tar.xz
.\scripts\build-windows-release.ps1 -MediaArchive C:\media\windows-ffmpeg.zip -MediaSourceArchive C:\media\windows-ffmpeg-source.tar.xz
```

The build includes LGPL/BSD/zlib/toolchain notices and copies the corresponding
source archive beside the EXE. Provenance, hashes and reproduction are documented
in [packaging/windows/FFMPEG-SOURCE.md](packaging/windows/FFMPEG-SOURCE.md).
The workflow builds these inputs in its Linux job and passes them to its Windows
job; no published binary download is needed in that workflow.

## Linux Development Setup

Linux Mint 22.3 uses Python 3.12 by default. Install the venv package once, then
create an isolated environment:

```bash
sudo apt install python3-venv desktop-file-utils libfuse2t64
python3 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/python -m pip install -r requirements-dev.txt
QT_QPA_PLATFORM=xcb .venv/bin/python main.py
```

The application stores Linux configuration in
`${XDG_CONFIG_HOME:-$HOME/.config}/toolbox`.

## Build the Linux AppImage

The AppImage is a single-file x86_64 release. Internally it contains a
PyInstaller `onedir` payload to avoid a second extraction step at every launch.
Qt's XCB cursor, image, utility, and XKB helper libraries are bundled so a
standard Mint desktop does not need the optional `libxcb-cursor0` or
`libxkbcommon-x11-0` runtime packages. The AppImage type-2 runtime itself still
requires the host package `libfuse2t64`. The official Linux release includes
separate FFmpeg/FFprobe 7.0.2 programs built from pinned official source under
LGPL-2.1-or-later.

```bash
sudo apt install build-essential curl pkg-config xz-utils zlib1g-dev meson ninja-build nasm
.venv/bin/python -m pip install -r requirements-build-linux.txt
./scripts/build-bundled-ffmpeg.sh
APPIMAGETOOL="$HOME/.local/bin/appimagetool" ./scripts/build-appimage.sh
```

`build-bundled-ffmpeg.sh` also creates the mandatory corresponding-source
release below `dist-source/`. Publish that archive and its checksum next to the
AppImage and DEB. The AppImage build refuses to proceed if the source release is
missing or has an invalid checksum.

FFmpeg includes the statically linked dav1d 1.5.4 software decoder for AV1
(8/10 bit). Both source archives are pinned; the source release includes dav1d
and its BSD license. The FFmpeg build and the extracted AppImage must decode
the fixed H.264, H.265 (8/10 bit), VP9 and AV1 (8/10 bit) fixtures successfully.
These checks require no network, installed codecs or video encoders.

The build accepts only the pinned `appimagetool` binary by default. Its expected
SHA-256 is stored in
`packaging/linux/appimagetool-x86_64.sha256`. To update the tool intentionally,
set `TOOLBOX_APPIMAGETOOL_SHA256` to the reviewed replacement binary's SHA-256 and
update the pinned file in the same change.

## Build the Linux DEB

After building and verifying the AppImage, create a native Mint/Ubuntu package
from the identical payload:

```bash
./scripts/build-deb.sh dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
```

The resulting `dist-deb/Toolbox-0.48-beta-amd64.deb` installs Toolbox below
`/usr/lib/toolbox` with `/usr/bin/toolbox` as its launcher. Unlike the AppImage,
the native package does not require FUSE. Bundled FFmpeg remains private to
Toolbox and never replaces `/usr/bin/ffmpeg` or `/usr/bin/ffprobe`.

Install and start it with:

```bash
sudo apt install ./dist-deb/Toolbox-0.48-beta-amd64.deb
toolbox
```

Outputs:

```text
dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
dist-appimage/Toolbox-0.48-beta-x86_64.AppImage.sha256
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-source.tar.xz
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-source.tar.xz.sha256
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-linux-x86_64.tar.xz
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-linux-x86_64.tar.xz.sha256
dist-windows/Toolbox-0.48-beta-windows-x86_64.exe
dist-windows/Toolbox-0.48-beta-windows-x86_64.exe.sha256
dist-windows/Toolbox-0.48-beta-windows-x86_64.zip
dist-windows/Toolbox-0.48-beta-windows-x86_64.zip.sha256
```

Run it:

```bash
chmod +x dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
./dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
```

If FUSE is unavailable:

```bash
./dist-appimage/Toolbox-0.48-beta-x86_64.AppImage --appimage-extract-and-run
```

Official AppImage and DEB releases always contain the pinned, reproducibly built
FFmpeg and FFprobe binaries. Source runs still use the configured manual path,
the system `PATH`, or an internal build in that order. See
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and the corresponding-source
archive for provenance, license, source, and rebuild instructions.

### Existing configuration

The stable Linux location is `${XDG_CONFIG_HOME:-$HOME/.config}/toolbox`. Earlier
builds that derived their folder name from the executable are not migrated
automatically because several old folders may exist and choosing one silently could
overwrite newer data. Close Toolbox, back up both locations, and copy `tools.json`
and `ui_settings.json` from the intended old folder into `~/.config/toolbox` once.
The old folder is left untouched.

## Test

Linux:

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
./scripts/test-appdir.sh
./scripts/test-appimage.sh dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
./scripts/verify-linux-release.sh \
  dist-appimage/Toolbox-0.48-beta-x86_64.AppImage
```

Windows:

```powershell
$env:PYTHONPATH='.'
.venv\Scripts\python.exe -m pytest -q
```

## Usage Notes

- Most layout/style changes in `Settings` apply after `Save & Apply`.
- Tile-title text follows the icon size by default. Disable the automatic option
  in `Settings > Appearance & Layout` to select a fixed size from 8 to 24 pixels.
- While browsing a folder, use the `Symbolgröße` slider in the breadcrumb bar to
  set a size only for that folder. The reset button restores the current global
  icon size; folder-specific sizes are shared by synchronized windows and survive
  application restarts. Folder tiles automatically wrap when the window becomes
  narrower and flow back into fewer rows when it grows.
- `Automatically wrap tiles to the window width` under
  `Settings > Appearance & Layout` is enabled by default for normal toolbox tabs.
  Resizing never overwrites saved tile positions. Disable the option whenever you
  want to edit the free-form layout; manual tile movement is intentionally disabled
  while responsive presentation is active.
- If you leave `Settings` with unsaved changes and switch to a toolbox tab, pending settings are auto-applied.
- Create a new toolbox tab with the `+` action in the top tab bar or with
  `Ctrl+T`; the existing tab context-menu action remains available.
- Open another synchronized Toolbox window with `Ctrl+N`. All windows share
  tabs, entries, settings, persistence, and global undo/redo, while each window
  keeps its own active tab, search, selection, and folder-browse state.
- A second Toolbox/AppImage start activates the last window by default. Change
  this under `Settings > System`, or use `--new-window` / `--activate-existing`
  to override it for one start.
- Right-click a toolbox tab and choose `Open This Tab in New Window` to open a
  second view focused on that tab.
- Tile positions snap to the active grid, so visible spacing changes in row-sized steps.
- `Check Broken Entries` runs in the background and shows results when scanning is done.
- Hover preview only appears when media preview is enabled and `Hover Preview` is checked.
- On Linux, dropping files or URLs on a compatible `.desktop` tile passes them
  to the launcher's declared `%f`, `%F`, `%u`, or `%U` field. Dropping on empty
  canvas space continues to add a new tile.
- Linux desktop entries use their localized `Name=` on first import and resolve
  `Icon=` through the active freedesktop icon theme. Existing user-renamed tile
  titles are preserved.

## Source-code backup

- On Linux, add `Toolbox-Code-Backup.desktop` to Toolbox or start
  `scripts/create_code_backup.sh` directly.
- The script requires `7z` (`sudo apt install p7zip-full`) and, for a Git
  checkout, `git`. It archives source files, local changes, and the complete
  self-contained Git history, then verifies both archive integrity and a
  temporary restore.
- Build outputs, AppImages, virtual environments, caches, `.env` files, logs,
  executables, and previous archives are excluded.
- The resulting unencrypted `toolbox_code_<timestamp>.7z` is stored in the
  project root. Protect or move it after creation.
- `scripts/create_code_backup.sh --self-test` performs the complete verification
  without leaving an archive. Diagnostic output is written below
  `$XDG_STATE_HOME/toolbox` (or `~/.local/state/toolbox`).
- Windows users can use `create-project-backup.bat`, which applies matching
  exclusions and archive-integrity checks.

## Linux release scope and known limitations

- The release target is Linux Mint 22.3 Cinnamon x86_64; ARM64 is not built.
- Administrator elevation and Windows window-style options are intentionally hidden
  on Linux. Toolbox never inserts `sudo` or launches through a shell.
- Normal Linux `Type=Application` desktop entries are parsed and monitored
  directly. `Terminal=true` and `DBusActivatable=true` entries are delegated to
  GIO; GIO cannot report every failure that occurs after the desktop system has
  accepted the start request.
- FFmpeg remains optional for source runs. Official Linux AppImage and DEB
  releases bundle the pinned LGPL build privately for video thumbnails.
- AppImage desktop-menu installation, automatic updates, signing, and Wayland
  certification are outside this release.
- A visible Cinnamon/X11 check for panel icon, resizing, HiDPI, and file-manager
  double-click remains a release-operator check; the build additionally performs a
  real `qxcb` smoke test whenever it runs inside an X11 session.

## ffmpeg Notes (Video Preview)

- Runtime lookup order:
  - `TOOLBOX_FFMPEG_PATH`
  - manual path from Settings
  - system `PATH`
  - common Windows install locations (Windows only)
  - bundled binaries next to the executable / `_MEIPASS`
- PyInstaller spec supports optional ffmpeg/ffprobe bundling:
  - `TOOLBOX_FFMPEG_BINARY`
  - `TOOLBOX_FFPROBE_BINARY`
- In Settings, the FFmpeg section shows the currently detected source and resolved executable path.

## Third-Party Licensing

- Toolbox source code remains under the MIT License. Bundled components retain
  their own licenses; see [NOTICE](NOTICE) and
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Official Linux releases contain FFmpeg/FFprobe 7.0.2 under
  LGPL-2.1-or-later, with dav1d 1.5.4 under BSD-2-Clause. Their exact sources,
  signatures, licenses, binary build script,
  and checksums are provided in the matching `dist-source` release archive.
- Official Windows EXEs contain a separately built Windows FFmpeg/FFprobe
  runtime with dav1d and zlib. Toolbox, Python, PySide6/Qt, PyInstaller and media
  notices are embedded; the Windows ZIP exposes the notices as regular files.
  The matching Windows media source archive accompanies the EXE and ZIP.
- Every download location offering the AppImage or DEB must also offer that
  corresponding-source archive and clearly link the two.

## Project Layout

- `main.py`: app entry point
- `app/`: application modules (UI, features, services, domain)
- `tests/`: unit tests
- `packaging/linux/`: AppDir metadata and PyInstaller hook
- `scripts/build-appimage.sh`: reproducible Linux AppImage build
- `scripts/build-bundled-ffmpeg.sh`: reproducible bundled FFmpeg and source offer
- `scripts/build-deb.sh`: native Linux Mint/Ubuntu DEB build
- `scripts/build-windows-release.ps1`: verified Windows EXE and ZIP build
- `.github/workflows/build-windows-release.yml`: isolated Windows release runner
- `toolbox_lightweight.spec`: Windows PyInstaller EXE definition
- `toolbox_linux.spec`: Linux PyInstaller AppDir definition

## License

Toolbox itself is licensed under the MIT License. See [LICENSE](LICENSE).
Bundled third-party software remains under the licenses listed in
[NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
