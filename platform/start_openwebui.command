#!/bin/sh
set -eu
cd -P "$(dirname "$0")/.."
export PYTHONUTF8=1

if [ -n "${ZAXI_PYTHON:-}" ]; then
    exec "$ZAXI_PYTHON" platform/start_openwebui.py "$@"
fi
if [ -x ".venv/bin/python" ]; then
    exec .venv/bin/python platform/start_openwebui.py "$@"
fi
if command -v python3 >/dev/null 2>&1; then
    exec python3 platform/start_openwebui.py "$@"
fi
printf '%s\n' '未找到 python3，请安装 Python 3.12。' >&2
exit 2
