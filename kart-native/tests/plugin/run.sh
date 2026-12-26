#!/bin/sh
# Damaged scene files and calls that do not fit the race must not end the process (hard.cpp).
#   sh tests/plugin/run.sh <folder with whole scenes: desert_I01, tomb_F01, factory_C03, camelot_S06 .kns> [tries of each kind, 200]
# SANITIZE=1: built with the address and undefined-behaviour sanitizers, about ten times slower.
set -e
SCENES="$(cd "$1" && pwd)"; TRIES="${2:-200}"
cd "$(dirname "$0")/../.."
OUT="build/hard${SANITIZE:+-sanitized}"
mkdir -p "$OUT.o"
FLAGS="-Isrc -I../kart-client/native -std=c++17 -O2 -ffp-contract=off -fno-fast-math -Wall -Wextra -Wno-unused-parameter"
# Numbers beyond an int's are what the calls are about; the engine turns them into whole ones as the web does.
[ -n "$SANITIZE" ] && FLAGS="$FLAGS -g -fsanitize=address,undefined -fno-sanitize=float-cast-overflow -fno-sanitize-recover=all" && export HARD_MEGABYTES="${HARD_MEGABYTES:-1500}"
for file in tests/plugin/hard.cpp ../kart-client/native/kart_client.cpp $(ls src/*.cpp | grep -v -e server.cpp -e rl.cpp); do
  echo "$file"
done | xargs -P 4 -I{} sh -c '${CXX:-clang++} '"$FLAGS"' -c "$1" -o "'"$OUT"'.o/$(basename "$1" .cpp).o"' _ {}
${CXX:-clang++} $FLAGS -o "$OUT" "$OUT".o/*.o
"$OUT" fixed "$SCENES/desert_I01.kns"
for seed in 1 2 3; do "$OUT" corner "$SCENES/tomb_F01.kns" $seed 1; done
"$OUT" frame "$SCENES/factory_C03.kns"
for track in desert_I01 tomb_F01 factory_C03 camelot_S06; do
  "$OUT" calls "$SCENES/$track.kns" 1 "$TRIES"
  "$OUT" damage "$SCENES/$track.kns" 1 "$TRIES"
done
