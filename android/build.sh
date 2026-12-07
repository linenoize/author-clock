#!/bin/bash
# Runs inside the build container (see Dockerfile); started by build-apk.ps1.
# Output: android/build/author-clock.apk
set -euo pipefail
cd "$(dirname "$0")"

MIN_SDK=10     # Android 2.3, the Nook Tablet's stock system
TARGET_SDK=19  # Android 4.4, what the e-ink Nooks run
OUT=build
KEYSTORE=keystore.jks

if [ ! -f "$OUT/assets/quotes.tsv" ]; then
    echo "No assets: run 'python android/prepare_assets.py' first." >&2
    exit 1
fi
rm -rf "$OUT/classes" "$OUT/dex" "$OUT"/*.apk
mkdir -p "$OUT/classes" "$OUT/dex"

# A signing key made once and kept, so later builds install over earlier ones.
if [ ! -f "$KEYSTORE" ]; then
    keytool -genkeypair -keystore "$KEYSTORE" -storepass authorclock -keypass authorclock \
        -alias authorclock -keyalg RSA -keysize 2048 -validity 20000 \
        -dname "CN=Author Clock" >/dev/null 2>&1
fi

echo "==> Compiling"
javac -nowarn -source 8 -target 8 -Xlint:-options -classpath "$ANDROID_JAR" \
    -d "$OUT/classes" $(find src -name '*.java')
d8 --min-api "$MIN_SDK" --lib "$ANDROID_JAR" --output "$OUT/dex" \
    $(find "$OUT/classes" -name '*.class')

echo "==> Packaging"
aapt2 link -o "$OUT/unsigned.apk" --manifest AndroidManifest.xml -I "$ANDROID_JAR" \
    -A "$OUT/assets" --min-sdk-version "$MIN_SDK" --target-sdk-version "$TARGET_SDK" \
    --version-code 1 --version-name 1.0.0
(cd "$OUT/dex" && zip -q -j ../unsigned.apk classes.dex)
zipalign -f 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
apksigner sign --ks "$KEYSTORE" --ks-pass pass:authorclock --key-pass pass:authorclock \
    --min-sdk-version "$MIN_SDK" --out "$OUT/author-clock.apk" "$OUT/aligned.apk"
rm -f "$OUT/unsigned.apk" "$OUT/aligned.apk" "$OUT"/*.idsig
apksigner verify --min-sdk-version "$MIN_SDK" "$OUT/author-clock.apk"
echo "Built $OUT/author-clock.apk ($(du -h "$OUT/author-clock.apk" | cut -f1))"
