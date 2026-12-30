#!/usr/bin/env bash
# Build GameTools.dylib + libloader shim + run host AimGeometry tests.
# macOS only (needs Xcode / xcrun with the iphoneos SDK).
#
# Usage: bash dylib/build.sh [--dist <dir>]
#   --dist <dir>  output directory for GameTools.dylib, libloader, sha256sums.txt
#                 (relative paths resolve against the caller's working directory;
#                  default: ./dist)
set -euo pipefail

CALLER_PWD="$(pwd)"
DYLIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIST_IN="dist"

usage() {
  echo "usage: $0 [--dist <dir>]" >&2
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dist)
      if [ $# -lt 2 ]; then
        usage
        exit 2
      fi
      DIST_IN="$2"
      shift 2
      ;;
    --dist=*)
      DIST_IN="${1#--dist=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "error: unknown argument: $1" >&2
      usage
      exit 2
      ;;
  esac
done

case "$DIST_IN" in
  /*) DIST="$DIST_IN" ;;
  *) DIST="$CALLER_PWD/$DIST_IN" ;;
esac

INCLUDE_DIR="$DYLIB_DIR/include"
SRC_DIR="$DYLIB_DIR/src"
TESTS_DIR="$DYLIB_DIR/tests"

for f in "$INCLUDE_DIR/Offsets.h" "$INCLUDE_DIR/AimGeometry.h" "$TESTS_DIR/test_aim.cpp"; do
  if [ ! -f "$f" ]; then
    echo "error: missing required file: $f" >&2
    exit 1
  fi
done

if ! command -v xcrun >/dev/null 2>&1; then
  echo "error: xcrun not found (build requires macOS with Xcode)" >&2
  exit 1
fi

HOST_CXX=(xcrun clang++)
IOS_CXX=(xcrun --sdk iphoneos clang++)
IOS_CC=(xcrun --sdk iphoneos clang)
STRIP=(xcrun strip)
NM=(xcrun nm)

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/gametools-build.XXXXXX")"
cleanup() {
  rm -rf "$WORK_DIR"
}
trap cleanup EXIT
: > "$WORK_DIR/empty.exports"

# ---------------------------------------------------------------------------
# 1. Host tests: pure C++20 AimGeometry / solver tests.
echo "== host tests =="
"${HOST_CXX[@]}" -std=c++20 -Wall -Wextra -Werror -I "$INCLUDE_DIR" \
  "$TESTS_DIR/test_aim.cpp" -o "$WORK_DIR/test_aim"
"$WORK_DIR/test_aim"

# ---------------------------------------------------------------------------
# 2. iOS arm64 dylib. Solver is header-only (AimGeometry.h); only src/*.mm.
mkdir -p "$DIST"
DYLIB_OUT="$DIST/GameTools.dylib"
SHIM_OUT="$DIST/libloader"

SOURCES=(
  "$SRC_DIR/VersionFence.mm"
  "$SRC_DIR/Probe.mm"
  "$SRC_DIR/Overlay.mm"
)

echo "== GameTools.dylib =="
"${IOS_CXX[@]}" \
  -arch arm64 \
  -miphoneos-version-min=15.0 \
  -std=gnu++20 \
  -fobjc-arc \
  -O2 \
  -fvisibility=hidden \
  -dynamiclib \
  -install_name @rpath/GameTools.dylib \
  -Wl,-exported_symbols_list,"$WORK_DIR/empty.exports" \
  -I "$INCLUDE_DIR" \
  -framework Foundation \
  -framework UIKit \
  -framework CoreGraphics \
  -framework QuartzCore \
  -o "$DYLIB_OUT" \
  "${SOURCES[@]}"
"${STRIP[@]}" -x "$DYLIB_OUT"

# ---------------------------------------------------------------------------
# 3. libloader.framework/libloader replacement shim. Exports only `_b0`.
echo "== libloader shim =="
"${IOS_CC[@]}" \
  -arch arm64 \
  -miphoneos-version-min=11.0 \
  -O2 \
  -dynamiclib \
  -fobjc-arc \
  -install_name @executable_path/Frameworks/libloader.framework/libloader \
  -Wl,-exported_symbol,_b0 \
  -framework UIKit \
  -o "$SHIM_OUT" \
  "$SRC_DIR/libloader_replacement.m"
"${STRIP[@]}" -x "$SHIM_OUT"

# ---------------------------------------------------------------------------
# 4. Symbol and strings hygiene.
echo "== symbol / strings hygiene =="
"${NM[@]}" -gU "$SHIM_OUT" > "$WORK_DIR/shim_syms.txt" || true
if ! grep -q '_b0' "$WORK_DIR/shim_syms.txt"; then
  echo "error: libloader does not export _b0" >&2
  cat "$WORK_DIR/shim_syms.txt" >&2 || true
  exit 1
fi
echo "shim exports:"
cat "$WORK_DIR/shim_syms.txt"

"${NM[@]}" -gU "$DYLIB_OUT" > "$WORK_DIR/dylib_syms.txt" || true
DYLIB_SYM_COUNT="$(grep -c '[^[:space:]]' "$WORK_DIR/dylib_syms.txt" || true)"
if [ "$DYLIB_SYM_COUNT" != "0" ]; then
  echo "error: GameTools.dylib must not export symbols; found:" >&2
  cat "$WORK_DIR/dylib_syms.txt" >&2
  exit 1
fi
echo "dylib exported symbols: 0"

FORBIDDEN='appdome|frida|mshook|substrate|hook'
for f in "$DYLIB_OUT" "$SHIM_OUT"; do
  base="$(basename "$f")"
  strings -a "$f" > "$WORK_DIR/${base}_strings.txt"
  if grep -E -i -q "$FORBIDDEN" "$WORK_DIR/${base}_strings.txt"; then
    echo "error: forbidden token in $base strings:" >&2
    grep -E -i -n "$FORBIDDEN" "$WORK_DIR/${base}_strings.txt" | head -n 20 >&2
    exit 1
  fi
  echo "strings check ok: $base"
done

# ---------------------------------------------------------------------------
# 5. Checksums.
echo "== sha256 =="
(
  cd "$DIST"
  shasum -a 256 GameTools.dylib libloader > sha256sums.txt
  cat sha256sums.txt
)
echo "build ok: $DIST"
