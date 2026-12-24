#!/usr/bin/env bash
set -euo pipefail

# Sakiyomi v6 thin Android app build script (no Gradle, no embedded secrets).
# Usage: ANDROID_SDK_ROOT=/path/to/sdk ./build.sh
# Signing: set KEYSTORE_PATH / KEYSTORE_PASS / KEY_ALIAS / KEY_PASS env vars,
# or leave unset to generate/use a local unsigned/debug keystore.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD_DIR="${SCRIPT_DIR}/build"
PKG_NAME="sakiyomi-v5.0.8-vc73"

SDK_ROOT="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
if [[ -z "${SDK_ROOT}" || ! -d "${SDK_ROOT}" ]]; then
  echo "ERROR: Set ANDROID_SDK_ROOT (or ANDROID_HOME) to your Android SDK path." >&2
  exit 1
fi

BUILD_TOOLS="$(ls -1 "${SDK_ROOT}/build-tools" | sort -V | tail -n1)"
PLATFORM="$(ls -1 "${SDK_ROOT}/platforms" | grep '^android-' | sort -V | tail -n1)"
if [[ -z "${BUILD_TOOLS}" || -z "${PLATFORM}" ]]; then
  echo "ERROR: Missing build-tools or platform jar in ${SDK_ROOT}." >&2
  exit 1
fi

AAPT2="${SDK_ROOT}/build-tools/${BUILD_TOOLS}/aapt2"
D8="${SDK_ROOT}/build-tools/${BUILD_TOOLS}/d8"
ZIPALIGN="${SDK_ROOT}/build-tools/${BUILD_TOOLS}/zipalign"
APKSIGNER="${SDK_ROOT}/build-tools/${BUILD_TOOLS}/apksigner"
ANDROID_JAR="${SDK_ROOT}/platforms/${PLATFORM}/android.jar"

rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}/compiled" "${BUILD_DIR}/gen" "${BUILD_DIR}/classes" "${BUILD_DIR}/dex"

echo "[1/5] Compiling resources with aapt2..."
"${AAPT2}" compile --dir "${SCRIPT_DIR}/res" -o "${BUILD_DIR}/compiled/res.zip"
"${AAPT2}" link \
  -I "${ANDROID_JAR}" \
  --manifest "${SCRIPT_DIR}/AndroidManifest.xml" \
  --java "${BUILD_DIR}/gen" \
  -o "${BUILD_DIR}/${PKG_NAME}.unaligned.apk" \
  "${BUILD_DIR}/compiled/res.zip"

echo "[2/5] Compiling Java sources..."
mapfile -t JAVA_FILES < <(find "${SCRIPT_DIR}/src" "${BUILD_DIR}/gen" -name '*.java' | sort)
javac -encoding UTF-8 \
  --release 11 \
  -classpath "${ANDROID_JAR}" \
  -d "${BUILD_DIR}/classes" \
  "${JAVA_FILES[@]}"

echo "[3/5] Dexing with d8..."
mapfile -t CLASS_FILES < <(find "${BUILD_DIR}/classes" -name '*.class' | sort)
"${D8}" \
  --lib "${ANDROID_JAR}" \
  --output "${BUILD_DIR}/dex" \
  "${CLASS_FILES[@]}"

echo "[4/5] Packaging & aligning APK..."
(cd "${BUILD_DIR}/dex" && zip -q -u "${BUILD_DIR}/${PKG_NAME}.unaligned.apk" classes.dex)
"${ZIPALIGN}" -f 4 "${BUILD_DIR}/${PKG_NAME}.unaligned.apk" "${BUILD_DIR}/${PKG_NAME}.aligned.apk"

echo "[5/5] Signing APK..."
OUT_APK="${BUILD_DIR}/${PKG_NAME}.apk"
if [[ -n "${KEYSTORE_PATH:-}" && -f "${KEYSTORE_PATH}" ]]; then
  "${APKSIGNER}" sign \
    --ks "${KEYSTORE_PATH}" \
    --ks-key-alias "${KEY_ALIAS:-androiddebugkey}" \
    --ks-pass "env:KEYSTORE_PASS" \
    --key-pass "env:KEY_PASS" \
    --out "${OUT_APK}" \
    "${BUILD_DIR}/${PKG_NAME}.aligned.apk"
else
  DEBUG_KS="${BUILD_DIR}/debug.keystore"
  keytool -genkeypair -v -keystore "${DEBUG_KS}" -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
  "${APKSIGNER}" sign \
    --ks "${DEBUG_KS}" \
    --ks-key-alias androiddebugkey \
    --ks-pass pass:android \
    --key-pass pass:android \
    --out "${OUT_APK}" \
    "${BUILD_DIR}/${PKG_NAME}.aligned.apk"
fi

echo "Built: ${OUT_APK}"
