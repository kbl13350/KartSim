#!/bin/sh
# Builds build/trace-multi, the C++ side of tests/multi/run.py. KC_SOURCE: another kart_client.cpp than kart-client/native's.
set -e
cd "$(dirname "$0")/../.."
mkdir -p build
FLAGS="-Isrc -std=c++17 -O2 -ffp-contract=off -fno-fast-math -Wall -Wextra -Wno-unused-parameter"
[ -n "$KC_SOURCE" ] && set -- "-DKC_SOURCE=$KC_SOURCE"
${CXX:-clang++} $FLAGS "$@" -o build/trace-multi.tmp tests/multi/trace_multi.cpp src/driving_core.cpp src/driving_tires.cpp src/driving_contact.cpp \
  src/driving_state.cpp src/item_effects.cpp src/world.cpp src/obstacles.cpp src/moving.cpp src/events.cpp src/motion.cpp src/scene.cpp src/env.cpp src/warp.cpp src/traps.cpp src/multi.cpp src/solo.cpp
mv build/trace-multi.tmp build/trace-multi
