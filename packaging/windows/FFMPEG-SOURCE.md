# Windows video-preview runtime

Toolbox Windows x86_64 EXEs contain separate FFmpeg and FFprobe 7.0.2 programs,
with statically linked dav1d 1.5.4 for AV1 and zlib 1.3.2 for PNG output.
No codec installation, PATH change or network access is needed for local previews.
The supported preview tests cover H.264, H.265 8/10-bit, VP9 and AV1 8/10-bit.

The exact unmodified upstream source URLs and SHA-256 values, binary hashes and
license hashes are recorded in `packaging/windows/ffmpeg-profile.json`.
FFmpeg is LGPL-2.1-or-later, dav1d is BSD-2-Clause, and zlib uses the zlib license.
Their exact license texts accompany the binaries inside the EXE and runtime ZIP.
The toolchain copyright notices accompany the runtime as well.

Build on Linux Mint 22.3 / Ubuntu 24.04 x86_64 with MinGW GCC 13-posix,
MinGW-w64 11, Meson 1.3.2, Ninja 1.11.1 and NASM 2.16.01:

```sh
sudo apt install gcc-mingw-w64-x86-64-posix binutils-mingw-w64-x86-64 make meson ninja-build nasm pkg-config curl xz-utils
./scripts/build-windows-ffmpeg.sh
```

This uses only explicitly enabled zlib and dav1d, disables GPL/nonfree code,
network access, hardware-decoder dependencies and external DLL dependencies.
The DLL import list is recorded during build. The Windows VM must additionally
execute both programs and all six real-format fixture checks before release.

The runtime asset is `Toolbox-ffmpeg-7.0.2-dav1d-1.5.4-zlib-1.3.2-windows-x86_64.zip`.
Its matching corresponding-source asset has the same name with `-source.tar.xz`
instead of `.zip`. Distribute that source asset and its checksum alongside the EXE.
The source asset includes all three original source archives, license notices,
complete cross-build script, profile, test fixtures and their SHA-256 manifest.
Its source archives can be copied into `.bin/ffmpeg-source/` to rebuild offline.
Archive hashes are pinned separately in `packaging/windows/ffmpeg-archives.sha256`.
