#!/bin/sh
# macOS / Linux: double-click in Finder, or run  sh setup.command  in a terminal.
# Checks the installation and repairs what is missing; finished steps are skipped.  sh setup.command --check  only reports.
cd "$(dirname "$0")" || exit 1
. webclone/unix_tools.sh

if ! kart_need_tools; then
  kart_pause
  exit 1
fi
"$KART_PYTHON" webclone/setup_env.py "$@"
status=$?
kart_pause
exit "$status"
