#!/usr/bin/env bash
set -euo pipefail

# Build jpeg_server/JpegServer.java into clashroyalebuildabot/data/jpeg-server.jar
# (an Android DEX jar targeting API 34 / Android 14+).
#
# Requirements:
#   - JDK 17+ (javac)
#   - Android SDK with platforms/android-34+ and build-tools (d8)
#     Set ANDROID_HOME (or ANDROID_SDK_ROOT) to your Android SDK path.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_JAR="${1:-$REPO_ROOT/clashroyalebuildabot/data/jpeg-server.jar}"

SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [[ -z "$SDK" ]]; then
    echo "Error: ANDROID_HOME (or ANDROID_SDK_ROOT) must be set." >&2
    exit 1
fi

ANDROID_JAR="$(find "$SDK/platforms" -maxdepth 2 -name android.jar | sort -V | tail -n 1)"
if [[ -z "$ANDROID_JAR" || ! -f "$ANDROID_JAR" ]]; then
    echo "Error: couldn't find android.jar under $SDK/platforms." >&2
    exit 1
fi

D8_BIN="$(find "$SDK/build-tools" -maxdepth 2 -name d8 | sort -V | tail -n 1)"
if [[ -z "$D8_BIN" || ! -x "$D8_BIN" ]]; then
    echo "Error: couldn't find d8 under $SDK/build-tools." >&2
    exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "Compiling JpegServer.java against $ANDROID_JAR..."
javac --release 17 -cp "$ANDROID_JAR" -d "$TMP_DIR" "$SCRIPT_DIR/JpegServer.java"

echo "Dexing with $D8_BIN (min-api 34)..."
mkdir -p "$(dirname "$OUT_JAR")"
"$D8_BIN" --min-api 34 --lib "$ANDROID_JAR" --output "$OUT_JAR" "$TMP_DIR"/*.class

echo "Built $OUT_JAR ($(wc -c < "$OUT_JAR") bytes)"
