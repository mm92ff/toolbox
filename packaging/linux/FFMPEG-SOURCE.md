# Bundled FFmpeg corresponding source

Official Toolbox Linux AppImage and DEB releases bundle `ffmpeg` and `ffprobe`
7.0.2 as separate programs for local video-thumbnail extraction.

The binaries are built from the unmodified official FFmpeg source archive:

- Source: `https://ffmpeg.org/releases/ffmpeg-7.0.2.tar.xz`
- Signature: `https://ffmpeg.org/releases/ffmpeg-7.0.2.tar.xz.asc`
- SHA-256: recorded in `packaging/linux/ffmpeg-source-7.0.2.sha256`
- License: GNU Lesser General Public License 2.1 or later

The release does not use `--enable-gpl` or `--enable-nonfree`. It statically
links the dav1d AV1 software decoder from unmodified, pinned official source:

- Version: dav1d 1.5.4
- Source: `https://downloads.videolan.org/pub/videolan/dav1d/1.5.4/dav1d-1.5.4.tar.xz`
- SHA-256: `packaging/linux/dav1d-source-1.5.4.sha256`
- License: BSD-2-Clause, exact upstream text in `DAV1D-COPYING.txt`

No other optional third-party codec libraries are linked. The system C library,
math library, dynamic loader, and zlib remain external system libraries. Meson
builds a portable, static dav1d library with runtime CPU dispatch and 8/10/12-bit
decoding; users do not need a separate dav1d installation.

## Reproduce the binaries and source offer

On Linux Mint 22.3/Ubuntu 24.04 x86_64, install the build tools and run:

```bash
sudo apt install build-essential curl pkg-config xz-utils zlib1g-dev meson ninja-build nasm
./scripts/build-bundled-ffmpeg.sh
```

The script downloads and verifies the pinned official source archive, applies
no patches, verifies and builds the dav1d archive, builds with the complete
recorded configure command, confirms the resulting LGPL license report,
tests H.264, H.265 (8/10 bit), VP9 and AV1 (8/10 bit) PNG extraction, verifies the
pinned binary hashes, and creates:

```text
thirdparty/ffmpeg
thirdparty/ffprobe
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-source.tar.xz
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-source.tar.xz.sha256
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-linux-x86_64.tar.xz
dist-source/Toolbox-0.48-beta-ffmpeg-7.0.2-dav1d-1.5.4-linux-x86_64.tar.xz.sha256
```

The source release contains both original source archives and signatures,
both license texts, these instructions, source and binary pins, the exact build
script, the format checker and its checksummed synthetic test videos.
Publish the source archive and its checksum next to every AppImage and DEB that
contains the matching binaries.

To rebuild from the extracted corresponding-source release without the Toolbox
checkout, copy the included archives and signatures into its source cache:

```bash
mkdir -p .bin/ffmpeg-source
cp ffmpeg-7.0.2.tar.xz ffmpeg-7.0.2.tar.xz.asc dav1d-1.5.4.tar.xz dav1d-1.5.4.tar.xz.asc .bin/ffmpeg-source/
TOOLBOX_RELEASE_VERSION=0.48-beta ./scripts/build-bundled-ffmpeg.sh
```

Reference tools: GCC 13 on Mint 22.3/Ubuntu 24.04 x86_64, Meson 1.3.2,
Ninja 1.11.1 and NASM 2.16.01. Fixed output hashes are checked by default;
a changed toolchain may require a separately reviewed pin update.

Fixture provenance: `tests/fixtures/video/manifest.json` records the encoder
version, complete generation commands and SHA-256 of each file. The videos
contain only generated FFmpeg test patterns, with no third-party media. In the
project, `scripts/generate-video-fixtures.py` regenerates them explicitly; the
release checks only decode the committed fixtures and need no external encoders.
