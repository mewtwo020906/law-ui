#!/bin/sh
set -eu
cd -P "$(dirname "$0")/.."
export PYTHONUTF8=1

if [ -n "${ZAXI_PYTHON:-}" ]; then
    python_command="$ZAXI_PYTHON"
elif [ -x ".venv/bin/python" ]; then
    python_command=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    python_command="$(command -v python3)"
fi

if [ -z "${python_command:-}" ]; then
    printf '%s\n' '未找到 Python 3，请安装 Python 3.12 或设置 ZAXI_PYTHON。' >&2
    exit 2
fi
if ! "$python_command" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; then
    printf '%s\n' '需要 Python 3.12 或更高版本，请设置 ZAXI_PYTHON 指向正确解释器。' >&2
    exit 2
fi
exec "$python_command" platform/start_openwebui.py --shell "$@"
