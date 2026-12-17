#!/usr/bin/env bash
# Stand-alone SDK build. No Gradle, external libraries, credentials, or network access.
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd)"
: "${ANDROID_HOME:?Set ANDROID_HOME to your Android SDK}"
: "${JAVA_HOME:?Set JAVA_HOME to JDK 21}"
: "${KEYSTORE:?Set KEYSTORE to a private Android signing keystore}"
: "${KEYSTORE_PASSWORD_FILE:?Specify a private file containing its password}"
out="${1:-$PWD/Hurghada.apk}"
tools="${BUILD_TOOLS:-$ANDROID_HOME/build-tools/36.0.0}"
platform="${ANDROID_JAR:-$ANDROID_HOME/platforms/android-36/android.jar}"
export PATH="$JAVA_HOME/bin:$PATH"
build="$(mktemp -d)"
trap 'rm -rf -- "$build"' EXIT
mkdir -p "$build"/{classes,dex,gen}
"$tools/aapt2" compile --dir "$here/res" -o "$build/res.zip"
"$tools/aapt2" link -I "$platform" --manifest "$here/AndroidManifest.xml" --java "$build/gen" \
    -o "$build/base.apk" "$build/res.zip"
find "$here/src" "$build/gen" -name '*.java' -print0 | \
    xargs -0 "$JAVA_HOME/bin/javac" --release 11 -encoding UTF-8 -classpath "$platform" -d "$build/classes"
"$JAVA_HOME/bin/jar" cf "$build/code.jar" -C "$build/classes" .
"$tools/d8" --release --min-api 29 --lib "$platform" --output "$build/dex" "$build/code.jar"
"$JAVA_HOME/bin/jar" uf "$build/base.apk" -C "$build/dex" classes.dex
"$tools/zipalign" -f -P 16 4 "$build/base.apk" "$build/aligned.apk"
"$tools/apksigner" sign --ks "$KEYSTORE" --ks-key-alias "${KEY_ALIAS:-localai}" \
    --ks-pass "file:$KEYSTORE_PASSWORD_FILE" --v4-signing-enabled false --out "$out" "$build/aligned.apk"
"$tools/apksigner" verify --verbose --print-certs "$out"
"$tools/zipalign" -c -P 16 4 "$out"
