#!/bin/sh
# Builds build/trace-track, the C++ side of tests/tracks/run.py. KC_SOURCE: another kart_client.cpp than kart-client/native's.
set -e
cd "$(dirname "$0")/../.."
mkdir -p build
FLAGS="-Isrc -std=c++17 -O2 -ffp-contract=off -fno-fast-math -Wall -Wextra -Wno-unused-parameter -Wno-unused-function"
[ -n "$KC_SOURCE" ] && set -- "-DKC_SOURCE=$KC_SOURCE"
${CXX:-clang++} $FLAGS "$@" -o build/trace-track.tmp tests/tracks/trace_track.cpp $(ls src/*.cpp | grep -v -e server.cpp -e rl.cpp)
mv build/trace-track.tmp build/trace-track
