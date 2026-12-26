#!/bin/sh
# Builds Builds/Android/KartClient.apk.   sh tools/build_android.sh
# Android's build tools refuse paths with non-ASCII characters, so this builds a copy of the project elsewhere.
# The copy is kept: the next build is faster. KART_BUILD_DIR changes its place.
set -e
cd "$(dirname "$0")/.."
UNITY="${UNITY:-/Applications/Unity/Hub/Editor/6000.6.7f1/Unity.app/Contents/MacOS/Unity}"
COPY="${KART_BUILD_DIR:-$HOME/Library/Caches/kart-client-android}"
mkdir -p "$COPY/Unity" Builds/Android
rsync -a --delete Unity/Assets Unity/Packages Unity/ProjectSettings "$COPY/Unity/"
"$UNITY" -batchmode -quit -projectPath "$COPY/Unity" -buildTarget Android \
  -executeMethod KartClient.Editor.ProjectSetup.BuildAndroid -logFile "$COPY/build.log" ||
  { echo "the build failed, see $COPY/build.log" >&2; exit 1; }
cp "$COPY/Builds/Android/KartClient.apk" Builds/Android/
echo "built Builds/Android/KartClient.apk"
