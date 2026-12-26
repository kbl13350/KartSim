#!/bin/sh
# Builds the driving physics as a Unity plugin, from KartSim/kart-native/src.
#   sh build.sh [mac] [ios] [android] [windows]      default: mac
# The floating-point flags belong to the physics (kart-native/build.sh): never add fast-math or contraction.
set -e
cd "$(dirname "$0")"
ENGINE="${ENGINE:-../../kart-native/src}"
SOURCES="kart_client.cpp $ENGINE/driving_core.cpp $ENGINE/driving_tires.cpp $ENGINE/driving_contact.cpp \
  $ENGINE/driving_state.cpp $ENGINE/item_effects.cpp $ENGINE/world.cpp $ENGINE/obstacles.cpp $ENGINE/moving.cpp $ENGINE/events.cpp $ENGINE/motion.cpp $ENGINE/scene.cpp \
  $ENGINE/env.cpp $ENGINE/warp.cpp $ENGINE/traps.cpp $ENGINE/multi.cpp $ENGINE/solo.cpp"
FLAGS="-I$ENGINE -std=c++17 -O2 -ffp-contract=off -fno-fast-math -fvisibility=hidden -Wall -Wextra -Wno-unused-parameter"
PLUGINS="${PLUGINS:-../Unity/Assets/Plugins}"
UNITY_ROOT="${UNITY_ROOT:-/Applications/Unity/Hub/Editor/6000.6.7f1}"
XCODE="${XCODE:-/Applications/Xcode.app/Contents/Developer}"

mac() {
  mkdir -p "$PLUGINS/macOS"
  clang++ $FLAGS -arch arm64 -arch x86_64 -mmacosx-version-min=12.0 -dynamiclib \
    -install_name @rpath/libkartclient.dylib -o "$PLUGINS/macOS/libkartclient.dylib" $SOURCES
}
ios() {
  mkdir -p "$PLUGINS/iOS" build/ios
  sdk="$(DEVELOPER_DIR="$XCODE" xcrun --sdk iphoneos --show-sdk-path)"
  objects=""
  for source in $SOURCES; do
    object="build/ios/$(basename "$source" .cpp).o"
    DEVELOPER_DIR="$XCODE" xcrun --sdk iphoneos clang++ $FLAGS -arch arm64 -miphoneos-version-min=15.0 -isysroot "$sdk" -c "$source" -o "$object"
    objects="$objects $object"
  done
  rm -f "$PLUGINS/iOS/libkartclient.a"
  DEVELOPER_DIR="$XCODE" xcrun --sdk iphoneos ar rcs "$PLUGINS/iOS/libkartclient.a" $objects
}
android() {
  ndk="${ANDROID_NDK:-$UNITY_ROOT/PlaybackEngines/AndroidPlayer/NDK}"
  mkdir -p "$PLUGINS/Android/arm64-v8a"
  "$(ls -d "$ndk"/toolchains/llvm/prebuilt/*/bin | head -1)/clang++" --target=aarch64-linux-android26 $FLAGS -fPIC -shared \
    -static-libstdc++ -Wl,-soname,libkartclient.so -Wl,-z,max-page-size=16384 \
    -o "$PLUGINS/Android/arm64-v8a/libkartclient.so" $SOURCES
}
windows() {
  # Needs MinGW-w64 on a Mac (or run build.bat on Windows).
  command -v x86_64-w64-mingw32-g++ >/dev/null || { echo "windows: x86_64-w64-mingw32-g++ not found, use build.bat on Windows" >&2; exit 1; }
  mkdir -p "$PLUGINS/Windows/x86_64"
  x86_64-w64-mingw32-g++ $FLAGS -shared -static -o "$PLUGINS/Windows/x86_64/kartclient.dll" $SOURCES
}
[ $# -gt 0 ] || set -- mac
for target in "$@"; do "$target"; echo "built $target"; done
