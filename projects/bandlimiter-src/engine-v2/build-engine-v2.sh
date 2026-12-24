#!/bin/bash
# Reproducible build & test script for BandLimiter v2 Direct Engine
# Pinned toolchain (see engine/ENGINE.md):
#   - tun2socks v2.7.0 (commit 8dda19e8e4613e014f0b12f3e624fdff5e5f23b3)
#   - Go 1.26.3 (linux/amd64)
#   - Android NDK r27d (aarch64-linux-android26-clang)
#
# Output artifacts (.so, .h, SHA256SUMS.txt) are written to OUT_DIR
# (default: engine-v2/build). Never commit .so files to the shared repo.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TOOLS="${TOOLS_DIR:-$HOME/workspace/tools}"
GO_BIN="${GO_BIN:-$TOOLS/go1.26.3/bin/go}"
NDK="${NDK:-$TOOLS/android-ndk-r27d}"
TUN2SOCKS_SRC="${TUN2SOCKS_SRC:-$TOOLS/src-tun2socks-v2.7.0}"
OUT_DIR="${OUT_DIR:-$SCRIPT_DIR/build}"
JDK_INCLUDE="${JDK_INCLUDE:-/usr/lib/jvm/java-17-openjdk-amd64/include}"

if [ ! -x "$GO_BIN" ]; then
  echo "ERROR: Go binary not found at $GO_BIN" >&2
  exit 1
fi
CC_ARM64="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang"
LLVM_NM="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-nm"
LLVM_READELF="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf"
if [ ! -x "$CC_ARM64" ]; then
  echo "ERROR: NDK clang not found at $CC_ARM64" >&2
  exit 1
fi
if [ ! -f "$TUN2SOCKS_SRC/go.mod" ]; then
  echo "ERROR: tun2socks v2.7.0 source not found at $TUN2SOCKS_SRC" >&2
  exit 1
fi
if [ ! -f "$JDK_INCLUDE/jni.h" ]; then
  echo "ERROR: jni.h not found under $JDK_INCLUDE" >&2
  exit 1
fi

export PATH="$(dirname "$GO_BIN"):$PATH"
export GOPATH="${GOPATH:-$TOOLS/gopath}"
export GOCACHE="${GOCACHE:-$TOOLS/gocache}"

# Stage bridge sources into a temporary directory so TUN2SOCKS_SRC can live
# anywhere without modifying go.mod inside the git repository.
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp -a "$SCRIPT_DIR/bridge/." "$STAGE/bridge/"
sed -i "s|replace github.com/xjasonlyu/tun2socks/v2 => ../src-tun2socks|replace github.com/xjasonlyu/tun2socks/v2 => $TUN2SOCKS_SRC|" "$STAGE/bridge/go.mod"

echo "=== 1. Go vet & race unit tests ==="
(
  cd "$STAGE/bridge"
  CGO_ENABLED=1 go vet ./...
  CGO_ENABLED=1 go test -v -race -count=1 ./...
)

echo "=== 2. Build Android/arm64 libtun2socks.so (c-shared) ==="
mkdir -p "$OUT_DIR"
(
  cd "$STAGE/bridge"
  CGO_ENABLED=1 GOOS=android GOARCH=arm64 CC="$CC_ARM64" \
    go build -buildmode=c-shared -trimpath -ldflags "-w -s -buildid=" \
    -o "$OUT_DIR/libtun2socks.so" .
)

echo "=== 3. Build Android/arm64 libtun2socksjni.so (-Wall -Wextra -Werror) ==="
"$CC_ARM64" -shared -fPIC -Wall -Wextra -Werror \
  -I"$JDK_INCLUDE" -I"$JDK_INCLUDE/linux" \
  -o "$OUT_DIR/libtun2socksjni.so" "$SCRIPT_DIR/bridge/jni_shim.c" \
  -L"$OUT_DIR" -ltun2socks

echo "=== 4. Verify dynamic symbols & NEEDED ==="
"$LLVM_NM" -D "$OUT_DIR/libtun2socks.so" | grep -E ' (StartEngine|StopEngine|EngineVersion|FreeCString|V2ApiVersion|RegisterUidResolver|StartDirectEngine|StopDirectEngine|SetUidRate|SetDefaultRate|SetUidBurst|SetDefaultBurst|GetDirectStats|GetDirectStatsV2|GetUidStats)$'
"$LLVM_NM" -D "$OUT_DIR/libtun2socksjni.so" | grep -E ' (JNI_OnLoad|Java_app_bandlimiter_TunEngine_)'
"$LLVM_READELF" -d "$OUT_DIR/libtun2socks.so" "$OUT_DIR/libtun2socksjni.so" | grep NEEDED

echo "=== 5. SHA-256 ==="
(cd "$OUT_DIR" && sha256sum libtun2socks.so libtun2socksjni.so | tee SHA256SUMS.txt)
