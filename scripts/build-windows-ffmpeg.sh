#!/bin/sh
set -eu
PROJECT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CACHE=${TOOLBOX_FFMPEG_SOURCE_CACHE:-"$PROJECT_ROOT/.bin/ffmpeg-source"}
OUTPUT=${TOOLBOX_WINDOWS_FFMPEG_OUTPUT:-"$PROJECT_ROOT/thirdparty/windows-ffmpeg"}
CROSS=${TOOLBOX_MINGW_PREFIX:-x86_64-w64-mingw32-}
JOBS=${TOOLBOX_FFMPEG_BUILD_JOBS:-4}
for TOOL in python3 curl tar make meson ninja nasm pkg-config "${CROSS}gcc" "${CROSS}ar" "${CROSS}strip"; do
    command -v "$TOOL" >/dev/null || { echo "Missing cross-build tool: $TOOL" >&2; exit 1; }
done
mkdir -p "$CACHE" "$OUTPUT"
python3 "$PROJECT_ROOT/scripts/windows_ffmpeg.py" fetch-sources --cache "$CACHE"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT HUP INT TERM
export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1722646525
for ARCHIVE in ffmpeg-7.0.2.tar.xz dav1d-1.5.4.tar.xz zlib-1.3.2.tar.gz; do
    tar -xf "$CACHE/$ARCHIVE" -C "$WORK"
done
PREFIX="$WORK/prefix"
mkdir -p "$PREFIX/lib/pkgconfig" "$PREFIX/include"
(
    cd "$WORK/zlib-1.3.2"
    make -f win32/Makefile.gcc PREFIX="$CROSS" -j"$JOBS" libz.a
    install -m644 libz.a "$PREFIX/lib/"
    install -m644 zlib.h zconf.h "$PREFIX/include/"
)
cat > "$WORK/mingw.ini" <<EOF
[binaries]
c = '${CROSS}gcc'
ar = '${CROSS}ar'
strip = '${CROSS}strip'
windres = '${CROSS}windres'
[host_machine]
system = 'windows'
cpu_family = 'x86_64'
cpu = 'x86_64'
endian = 'little'
[properties]
needs_exe_wrapper = true
EOF
CFLAGS="-ffile-prefix-map=$WORK=. -fdebug-prefix-map=$WORK=." \
meson setup "$WORK/dav1d-build" "$WORK/dav1d-1.5.4" \
    --cross-file "$WORK/mingw.ini" --prefix=/usr --libdir=lib \
    --buildtype=release --default-library=static --wrap-mode=nodownload \
    -Denable_tools=false -Denable_tests=false -Denable_examples=false -Denable_docs=false
meson compile -C "$WORK/dav1d-build" -j "$JOBS"
DESTDIR="$WORK/dav1d-install" meson install -C "$WORK/dav1d-build" --no-rebuild
export PKG_CONFIG_LIBDIR="$WORK/dav1d-install/usr/lib/pkgconfig"
export PKG_CONFIG_SYSROOT_DIR="$WORK/dav1d-install"
unset PKG_CONFIG_PATH
(
    cd "$WORK/ffmpeg-7.0.2"
    ./configure --prefix=/usr --arch=x86_64 --target-os=mingw32 \
        --cross-prefix="$CROSS" --pkg-config=pkg-config --pkg-config-flags=--static \
        --enable-cross-compile --disable-autodetect --enable-libdav1d --enable-zlib \
        --disable-debug --disable-doc --disable-network --disable-iconv \
        --disable-bzlib --disable-lzma --disable-sdl2 --disable-xlib --disable-libxcb \
        --disable-vaapi --disable-vdpau --disable-vulkan --disable-opencl \
        --disable-cuda-llvm --disable-cuvid --disable-nvenc --disable-nvdec \
        --disable-ffplay --disable-x86asm --disable-shared --enable-static \
        --disable-gpl --disable-nonfree \
        --extra-cflags="-I../prefix/include" \
        --extra-ldflags="-L../prefix/lib -static -Wl,--no-insert-timestamp"
    make -j"$JOBS" ffmpeg.exe ffprobe.exe
)
for BINARY in ffmpeg.exe ffprobe.exe; do
    install -m755 "$WORK/ffmpeg-7.0.2/$BINARY" "$OUTPUT/$BINARY"
done
install -m644 "$WORK/ffmpeg-7.0.2/COPYING.LGPLv2.1" "$OUTPUT/COPYING.LGPLv2.1"
install -m644 "$WORK/dav1d-1.5.4/COPYING" "$OUTPUT/DAV1D-COPYING.txt"
install -m644 "$WORK/zlib-1.3.2/LICENSE" "$OUTPUT/ZLIB-LICENSE.txt"
install -m644 "$PROJECT_ROOT/packaging/windows/licenses/MINGW-COPYRIGHT.txt" \
    "$PROJECT_ROOT/packaging/windows/licenses/GCC-COPYRIGHT.txt" "$OUTPUT/"
for BINARY in ffmpeg.exe ffprobe.exe; do
    "${CROSS}objdump" -p "$OUTPUT/$BINARY" | sed -n 's/.*DLL Name: //p'
done
sha256sum "$OUTPUT/ffmpeg.exe" "$OUTPUT/ffprobe.exe"
if [ "${TOOLBOX_REVIEW_WINDOWS_FFMPEG:-0}" != 1 ]; then
    python3 "$PROJECT_ROOT/scripts/windows_ffmpeg.py" verify --runtime "$OUTPUT"
    python3 "$PROJECT_ROOT/scripts/windows_ffmpeg.py" package --runtime "$OUTPUT" --cache "$CACHE" --output "$PROJECT_ROOT/dist-source"
fi
