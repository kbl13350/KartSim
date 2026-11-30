#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v node >/dev/null 2>&1; then
  echo '请先安装 Node.js 22.15 或更新版本。'
  exit 1
fi
node -e 'const [a,b]=process.versions.node.split(".").map(Number);if(a<22||(a===22&&b<15)){console.error("需要 Node.js 22.15 或更新版本");process.exit(1)}'
if [ ! -d node_modules ]; then npm ci --no-audit --no-fund; fi
kart_ai_resource_root=$(node --import ./src/bootstrap.mjs --input-type=module -e 'const { KARTSIM } = await import("./src/config.mjs"); console.log(KARTSIM);')
if [ ! -d "$kart_ai_resource_root/client/node_modules" ]; then
  echo 'KartSim/client/node_modules 不存在。请先在 KartSim/client 中执行 npm ci。'
  exit 1
fi
exec npm start
