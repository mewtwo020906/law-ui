#!/bin/sh
set -eu
cd -P "$(dirname "$0")/.."
export PYTHONUTF8=1

# 双击启动时使用用户资料目录，避免把运行时数据写进源码包。
# 可用 WORKBENCH_DATA_DIR 或显式 --data-dir 覆盖这个默认值。
if [ -z "${WORKBENCH_DATA_DIR:-}" ]; then
    export WORKBENCH_DATA_DIR="${HOME}/Library/Application Support/LawWorkbench/data"
fi

python_command=''
if [ -n "${ZAXI_PYTHON:-}" ]; then
    python_command="$ZAXI_PYTHON"
elif [ -x ".venv/bin/python" ]; then
    # Prefer the project environment so a Finder launch uses the same
    # dependencies as a shell launch from the repository.
    python_command=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    python_command="$(command -v python3)"
fi

if [ -z "$python_command" ]; then
    printf '%s\n' '未找到 Python 3，请安装 Python 3.12 或设置 ZAXI_PYTHON。' >&2
    exit 2
fi
if ! "$python_command" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; then
    printf '%s\n' '需要 Python 3.12 或更高版本，请设置 ZAXI_PYTHON 指向正确解释器。' >&2
    exit 2
fi
exec "$python_command" platform/launch.py --no-browser "$@"
