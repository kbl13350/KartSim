#!/bin/sh
# macOS / Linux: double-click in Finder, or run  sh start.command  in a terminal.
# The first run installs everything; later runs open the training panel directly.
cd "$(dirname "$0")" || exit 1
. webclone/unix_tools.sh

if [ ! -f .cache/setup-ok ] || [ ! -x .venv/bin/python ]; then
  echo "============================================"
  echo " 第一次运行：准备 Python 环境、Node.js 依赖和游戏资源（约 4.5 GB）。"
  echo " 大约十分钟到半小时，看网速。中途关掉没关系，再双击一次会接着装。"
  echo "============================================"
  if ! kart_need_tools; then
    kart_pause
    exit 1
  fi
  if ! "$KART_PYTHON" webclone/setup_env.py; then
    echo
    echo "安装还没完成：看上面标着 [缺] 的那几行。多半是网络断了——重新双击 start.command 就会接着装，装好的会跳过。"
    kart_pause
    exit 1
  fi
fi
echo "============================================"
echo " 卡丁车 AI 训练面板   http://127.0.0.1:8890/"
echo " 网页会自动打开；没打开就把上面的地址粘到浏览器里。"
echo " 用面板的时候请让这个窗口开着。"
echo "============================================"
.venv/bin/python webclone/rl/panel.py --start-services "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo
  echo "面板没有正常启动（上面是原因）。可以运行 sh setup.command 检查安装，或把上面的文字发给帮你的人。"
  kart_pause
fi
exit "$status"
