#!/bin/sh
set -eu
cd -P "$(dirname "$0")/.."
export PYTHONUTF8=1

# 双击启动时使用用户资料目录，避免把运行时数据写进源码包。
# 可用 WORKBENCH_DATA_DIR 或显式 --data-dir 覆盖这个默认值。
if [ -z "${WORKBENCH_DATA_DIR:-}" ]; then
    export WORKBENCH_DATA_DIR="${HOME}/Library/Application Support/LawWorkbench/data"
fi

if [ -n "${ZAXI_PYTHON:-}" ]; then
    exec "$ZAXI_PYTHON" platform/launch.py "$@"
fi
if command -v python3 >/dev/null 2>&1; then
    exec python3 platform/launch.py "$@"
fi
printf '%s\n' '未找到 python3，请安装 Python 3.12。' >&2
exit 2
