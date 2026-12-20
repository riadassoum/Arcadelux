#!/bin/bash
# Fetches and builds the native libraries Arcadelux loads at run time, as macOS
# builds of the same components the Windows release ships:
#
#   libbass.dylib, libbassmidi.dylib  BASS and BASSMIDI 2.4, Un4seen's own macOS builds
#   liblouis.dylib, liblouis-tables/  Liblouis 3.39.0, built from source with --enable-ucs4,
#                                     the configuration of the project's own Windows build
#                                     (the liblouis.dll in 2.3.0 is byte-for-byte that build)
#   upnpc-static                      the MiniUPnPc client, built from source
#
# Everything comes out universal (arm64 and x86_64) for macOS 11 or later, so one
# folder serves both builds of the app. Downloads are checked against the SHA-256
# sums below; when Un4seen publishes a new BASS, the check fails until the sum is
# updated here, on purpose.
#
# Usage: fetch-native.sh OUTPUT_DIR

set -euo pipefail

OUT=${1:?usage: fetch-native.sh OUTPUT_DIR}

BASS_URL=https://www.un4seen.com/files/bass24-osx.zip
BASS_SHA256=dfadd6238896b02b144b2870655fb9ee2445fc84d5c00f7e1c56faf9343ce59c
BASSMIDI_URL=https://www.un4seen.com/files/bassmidi24-osx.zip
BASSMIDI_SHA256=801555b5f983c49f9b3b29582092edc321302b00f5bb862437de87a01528b7f7
LIBLOUIS_VERSION=3.39.0
LIBLOUIS_URL=https://github.com/liblouis/liblouis/releases/download/v$LIBLOUIS_VERSION/liblouis-$LIBLOUIS_VERSION.tar.gz
LIBLOUIS_SHA256=629fa8cb0dfd9ad457c5bf47a42f0953b673e62c8ad6b1d03ddc4e2bd20008f1
MINIUPNPC_VERSION=2.3.5
MINIUPNPC_URL=https://github.com/miniupnp/miniupnp/releases/download/miniupnpc_${MINIUPNPC_VERSION//./_}/miniupnpc-$MINIUPNPC_VERSION.tar.gz
MINIUPNPC_SHA256=b9a1e57233216c5f62572de6d628e73e910f50cdb71e9c0eb89b169ce154d256

export MACOSX_DEPLOYMENT_TARGET=11.0
ARCH_FLAGS="-arch arm64 -arch x86_64"
JOBS=$(sysctl -n hw.ncpu)

mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
WORK=$(mktemp -d "${TMPDIR:-/tmp}/arcadelux-native.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

fetch() { # url sha256 file
    echo "fetching $1"
    curl --fail --silent --show-error --location --retry 3 --max-time 300 -o "$WORK/$3" "$1"
    local got
    got=$(shasum -a 256 "$WORK/$3" | cut -d' ' -f1)
    if [ "$got" != "$2" ]; then
        echo "error: $3 has SHA-256 $got, expected $2." >&2
        echo "If upstream published a new version on purpose, check it and update the sum in $0." >&2
        exit 1
    fi
}

# BASS and BASSMIDI: keep the arm64 and x86_64 slices (the zips also carry i386),
# and let libbassmidi find libbass beside it.
fetch "$BASS_URL" "$BASS_SHA256" bass.zip
fetch "$BASSMIDI_URL" "$BASSMIDI_SHA256" bassmidi.zip
unzip -q -o "$WORK/bass.zip" libbass.dylib bass.txt -d "$WORK/bass"
unzip -q -o "$WORK/bassmidi.zip" libbassmidi.dylib bassmidi.txt -d "$WORK/bass"
for lib in libbass libbassmidi; do
    lipo "$WORK/bass/$lib.dylib" -extract arm64 -extract x86_64 -output "$OUT/$lib.dylib"
done
install_name_tool -add_rpath @loader_path "$OUT/libbassmidi.dylib"
cp "$WORK/bass/bass.txt" "$WORK/bass/bassmidi.txt" "$OUT/"

# Liblouis, the library alone (no tools or documentation), with 32-bit widechars.
fetch "$LIBLOUIS_URL" "$LIBLOUIS_SHA256" liblouis.tar.gz
tar -xzf "$WORK/liblouis.tar.gz" -C "$WORK"
(
    cd "$WORK/liblouis-$LIBLOUIS_VERSION"
    ./configure --quiet --enable-ucs4 --disable-static --disable-dependency-tracking \
        --without-yaml CFLAGS="$ARCH_FLAGS -O2" LDFLAGS="$ARCH_FLAGS"
    make --quiet -j"$JOBS" -C gnulib
    make --quiet -j"$JOBS" -C liblouis
)
cp "$WORK/liblouis-$LIBLOUIS_VERSION/liblouis/.libs/liblouis.dylib" "$OUT/liblouis.dylib"
install_name_tool -id @rpath/liblouis.dylib "$OUT/liblouis.dylib"
rm -rf "$OUT/liblouis-tables"
cp -R "$WORK/liblouis-$LIBLOUIS_VERSION/tables" "$OUT/liblouis-tables"
find "$OUT/liblouis-tables" -name 'Makefile*' -delete
cp "$WORK/liblouis-$LIBLOUIS_VERSION/COPYING.LESSER" "$OUT/liblouis-LGPL-2.1.txt"

# MiniUPnPc's command-line client, statically linked against its own library.
# Its Makefile writes dependency files, which clang refuses for two architectures
# at once, so each is built on its own and the two are joined.
fetch "$MINIUPNPC_URL" "$MINIUPNPC_SHA256" miniupnpc.tar.gz
tar -xzf "$WORK/miniupnpc.tar.gz" -C "$WORK"
MINIUPNPC_SRC="$WORK/miniupnpc-$MINIUPNPC_VERSION"
for arch in arm64 x86_64; do
    make --quiet -j"$JOBS" -C "$MINIUPNPC_SRC" CC="cc -arch $arch" BUILD="build-$arch" \
        "build-$arch/upnpc-static"
done
lipo -create "$MINIUPNPC_SRC/build-arm64/upnpc-static" "$MINIUPNPC_SRC/build-x86_64/upnpc-static" \
    -output "$OUT/upnpc-static"
cp "$MINIUPNPC_SRC/LICENSE" "$OUT/miniupnpc-LICENSE.txt"

# install_name_tool and lipo leave signatures invalid; sign ad hoc so each file
# loads on its own (build.py signs them again inside the app). And every binary
# must carry both architectures.
for f in libbass.dylib libbassmidi.dylib liblouis.dylib upnpc-static; do
    codesign --force --sign - "$OUT/$f"
    archs=$(lipo -archs "$OUT/$f")
    case "$archs" in
        *arm64*x86_64*|*x86_64*arm64*) echo "  $f: $archs" ;;
        *) echo "error: $f has architectures '$archs'" >&2; exit 1 ;;
    esac
done
echo "native libraries ready in $OUT"
