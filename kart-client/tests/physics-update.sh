#!/bin/bash
# Run after building the mac and wasm targets. Optional argument: the village_R01 / 1587 / 16 ms key recording.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
bash "$here/items/build.sh" "$work" -main:PhysicsUpdate "$here/PhysicsUpdate.cs"
"$(cat "$work/dotnet")" exec "$work/items.dll" "$here/../native/kartclient.wasm" "$here/../Content" "$@"
