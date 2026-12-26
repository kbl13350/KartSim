#!/bin/sh
# The field of a track's traps, the web client's against src/traps.cpp:   sh tests/traps/run.sh <web client> <folder with node_modules>
set -e
cd "$(dirname "$0")/../.."
mkdir -p build
FLAGS="-std=c++17 -O2 -ffp-contract=off -fno-fast-math -Wall -Wextra -Wno-unused-parameter -Isrc"
${CXX:-clang++} $FLAGS -o build/traps-fuzz tests/traps/fuzz.cpp $(ls src/*.cpp | grep -v -E '/(server|rl|env|multi|solo)[.]cpp')
node tools/bundle-head.mjs "$1" "$2" tests/traps/fuzz.ts build/traps-fuzz.mjs
for seed in 1 2 3; do node build/traps-fuzz.mjs build/traps-fuzz.bin 200 $seed; build/traps-fuzz build/traps-fuzz.bin; done
rm build/traps-fuzz.bin
