#!/bin/sh
# Builds the native env server into kart-native/build/. Needs a C++17 compiler (clang++ or g++).
#   sh build.sh            optimized build
#   sh build.sh check      checks the ray tests and math parity against this machine's Node
# The floating-point flags are part of the engine: no contraction of a*b+c into a fused multiply-add and no
# fast-math, so every operation rounds the way the JS engine's does.
set -e
cd "$(dirname "$0")"
CXX="${CXX:-}"
if [ -z "$CXX" ]; then
  if command -v clang++ >/dev/null 2>&1; then CXX=clang++; elif command -v g++ >/dev/null 2>&1; then CXX=g++; else
    echo "kart-native: no C++ compiler found (clang++ or g++)" >&2; exit 1; fi
fi
FLAGS="-std=c++17 -O2 -flto -ffp-contract=off -fno-fast-math -Wall -Wextra -Wno-unused-parameter"
mkdir -p build
$CXX $FLAGS -o build/kart-native-env.tmp src/driving_core.cpp src/driving_tires.cpp src/driving_contact.cpp \
  src/driving_state.cpp src/item_effects.cpp src/world.cpp src/obstacles.cpp src/moving.cpp src/events.cpp src/motion.cpp src/scene.cpp src/env.cpp src/warp.cpp src/traps.cpp src/multi.cpp src/solo.cpp src/rl.cpp src/server.cpp
mv build/kart-native-env.tmp build/kart-native-env
echo "built build/kart-native-env with $CXX"
if [ "$1" = "check" ]; then
  $CXX $FLAGS -o build/ray-physics tests/ray-physics.cpp
  ./build/ray-physics
  $CXX $FLAGS -o build/mathcheck tests/mathcheck.cpp
  node tests/mathcheck.mjs 400000 | ./build/mathcheck
fi
