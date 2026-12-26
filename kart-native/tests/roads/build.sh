#!/bin/sh
# Builds the programs of tests/roads into kart-native/build/ with the engine's own flags (see build.sh).
set -e
cd "$(dirname "$0")/../.."
mkdir -p build
FLAGS="-std=c++17 -O2 -ffp-contract=off -fno-fast-math -Wall -Wextra -Wno-unused-parameter -Isrc"
${CXX:-clang++} $FLAGS -o build/scene-blocks tests/roads/scene_blocks.cpp src/scene.cpp
${CXX:-clang++} $FLAGS -o build/poses tests/roads/poses.cpp src/motion.cpp src/moving.cpp src/events.cpp src/obstacles.cpp src/scene.cpp src/world.cpp \
  src/driving_core.cpp src/driving_tires.cpp src/driving_contact.cpp src/driving_state.cpp src/item_effects.cpp
echo "built build/scene-blocks, build/poses"
