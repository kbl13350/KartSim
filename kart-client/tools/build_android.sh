#!/bin/sh
# sh tools/build_android.sh --serial 101 [--version 1.1] [--development]
set -eu
cd "$(dirname "$0")/.."
exec python3 tools/build_hot.py --systems android --only base "$@"
