#!/bin/sh
set -eu
cd -P "$(dirname "$0")/.."
export PYTHONUTF8=1

if [ -n "${ZAXI_PYTHON:-}" ]; then
    exec "$ZAXI_PYTHON" platform/launch.py "$@"
fi
if command -v python3 >/dev/null 2>&1; then
    exec python3 platform/launch.py "$@"
fi
printf '%s\n' '未找到 python3，请安装 Python 3.12。' >&2
exit 2
