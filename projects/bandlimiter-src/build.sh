#!/bin/bash
# Manual build pipeline (same pattern as Pudding EQ; no Gradle).
set -euo pipefail
cd "$(dirname "$0")"
if [ -f ~/workspace/tools/env.sh ]; then
  # shellcheck disable=SC1090
  source ~/workspace/tools/env.sh
fi
BT="$ANDROID_HOME/build-tools/36.0.0"
AJ="$ANDROID_HOME/platforms/android-36/android.jar"
W=manual-build
rm -rf "$W"
mkdir -p "$W/classes" "$W/dex" "$W/lib/arm64-v8a"

if [ ! -f debug.keystore ]; then
  "$JAVA_HOME/bin/keytool" -genkeypair -keystore debug.keystore -storepass android \
    -keypass android -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Android,C=US"
fi

ENGINE_BUILD="${ENGINE_BUILD:-}"
if [ -n "$ENGINE_BUILD" ] && [ -f "$ENGINE_BUILD/libtun2socks.so" ] && [ -f "$ENGINE_BUILD/libtun2socksjni.so" ]; then
  :
elif [ -f engine-v2/build/libtun2socks.so ] && [ -f engine-v2/build/libtun2socksjni.so ]; then
  ENGINE_BUILD="engine-v2/build"
elif [ -f engine/build/libtun2socks.so ] && [ -f engine/build/libtun2socksjni.so ]; then
  ENGINE_BUILD="engine/build"
elif [ -f engine-spike/build/libtun2socks.so ] && [ -f engine-spike/build/libtun2socksjni.so ]; then
  ENGINE_BUILD="engine-spike/build"
else
  echo "ERROR: libtun2socks.so and libtun2socksjni.so not found in engine-v2/build/, engine/build/, or engine-spike/build/" >&2
  exit 1
fi

cp "$ENGINE_BUILD/libtun2socks.so" "$W/lib/arm64-v8a/"
cp "$ENGINE_BUILD/libtun2socksjni.so" "$W/lib/arm64-v8a/"

cp app/src/main/AndroidManifest.xml "$W/AndroidManifest.xml"
"$BT/aapt2" compile --dir app/src/main/res -o "$W/res.zip"
"$BT/aapt2" link -o "$W/app-unsigned.apk" -I "$AJ" --manifest "$W/AndroidManifest.xml" \
  --min-sdk-version 29 --target-sdk-version 35 --version-code 10 --version-name 0.8.0 "$W/res.zip"
javac -Xlint:all -encoding UTF-8 -source 17 -target 17 -cp "$AJ" -d "$W/classes" $(find app/src/main/java -name '*.java')
"$BT/d8" --min-api 29 --output "$W/dex" $(find "$W/classes" -name '*.class')
(cd "$W/dex" && zip -q -X ../app-unsigned.apk classes.dex)
(cd "$W" && zip -q -X -0 app-unsigned.apk lib/arm64-v8a/libtun2socks.so lib/arm64-v8a/libtun2socksjni.so)
"$BT/zipalign" -p -f 4 "$W/app-unsigned.apk" "$W/app-aligned.apk"
"$BT/apksigner" sign --ks debug.keystore --ks-pass pass:android --key-pass pass:android \
  --out BandLimiter.apk "$W/app-aligned.apk"
echo "BUILT: BandLimiter.apk (v0.8.0, engine from $ENGINE_BUILD)"
"$BT/apksigner" verify --print-certs BandLimiter.apk | head -3
unzip -l BandLimiter.apk | grep -E "classes.dex|libtun2socks"
