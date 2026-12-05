# Shared by start.command and setup.command (macOS / Linux). Sourced, never run by itself.
# Finds a Python and Node.js this project can use, and says in plain words what to do when one is missing.

# A .command opened from Finder may start with a short PATH: add where Homebrew and python.org install.
# (KART_TOOL_DIRS replaces the list; the tests empty it to see only their stand-in programs.)
kart_dirs=${KART_TOOL_DIRS-/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$HOME/.local/bin}
[ -n "$kart_dirs" ] && PATH="$PATH:$kart_dirs"
export PATH

# True when $1 is a Python the project supports (3.10 or newer).
kart_python_ok() {
    "$1" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 10) else 1)' >/dev/null 2>&1
}

# Sets KART_PYTHON. `python3` alone is not enough: on a Mac it is often Apple's old 3.9 even when
# Homebrew or python.org installed a newer one under its versioned name.
kart_find_python() {
    for kart_name in python3.12 python3.11 python3.13 python3.10 python3 python; do
        kart_found=$(command -v "$kart_name" 2>/dev/null) || continue
        # Without Apple's developer tools /usr/bin/python3 only opens an "install tools" dialog.
        if [ "$kart_found" = /usr/bin/python3 ] && [ "$(uname)" = Darwin ] && ! xcode-select -p >/dev/null 2>&1; then
            continue
        fi
        if kart_python_ok "$kart_found"; then
            KART_PYTHON=$kart_found
            return 0
        fi
    done
    return 1
}

# True when node 22+ and npm are both on the PATH.
kart_node_ok() {
    command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 || return 1
    kart_major=$(node --version 2>/dev/null | sed 's/^v//; s/\..*//')
    [ -n "$kart_major" ] && [ "$kart_major" -ge 22 ] 2>/dev/null
}

# Makes sure both are there: installs them with Homebrew after asking, or explains where to get them.
kart_need_tools() {
    kart_missing=""
    kart_find_python || kart_missing="Python 3.12"
    kart_node_ok || kart_missing="${kart_missing:+$kart_missing 和 }Node.js"
    [ -z "$kart_missing" ] && return 0
    echo
    echo "这台电脑还缺：$kart_missing"
    if command -v brew >/dev/null 2>&1 && [ -t 0 ]; then
        echo "检测到 Homebrew，可以现在自动安装（只需要这一次，一般几分钟）。"
        printf "按回车开始安装；不想装就按 Ctrl+C 取消："
        read -r kart_answer
        kart_find_python || brew install python@3.12 || return 1
        kart_node_ok || brew install node || return 1
        hash -r 2>/dev/null
        if kart_find_python && kart_node_ok; then
            return 0
        fi
        echo "装完后仍然没有找到 $kart_missing：关掉这个窗口，重新双击一次试试。"
        return 1
    fi
    echo "请先装好下面的软件（都是官方安装包，一路点“继续”就行），装完后重新双击 start.command："
    echo "  1. Python 3.12   https://www.python.org/downloads/"
    echo "  2. Node.js LTS   https://nodejs.org/"
    if [ "$(uname)" = Darwin ] && [ -t 0 ]; then
        echo "已经帮你在浏览器里打开这两个下载页。"
        kart_find_python || open "https://www.python.org/downloads/" 2>/dev/null
        kart_node_ok || open "https://nodejs.org/" 2>/dev/null
    fi
    return 1
}

# A window opened by double-click would vanish with the message in it: wait for a key first.
kart_pause() {
    if [ -t 0 ]; then
        printf "按回车关闭这个窗口…"
        read -r kart_answer
    fi
}
