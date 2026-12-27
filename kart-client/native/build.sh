#!/bin/sh
# sh build.sh [wasm] [mac] [ios] [ios-simulator] [android] [windows]
set -eu
exec python3 "$(dirname "$0")/build.py" "$@"
