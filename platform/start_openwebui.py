"""Start the workbench together with an already configured Open WebUI container.

The first Open WebUI setup still happens once in the administrator UI. After
that, this launcher reuses the named container and opens the Open WebUI page.
It never removes containers, volumes, or user data.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "platform" / "launch.py"


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")


def _docker_available() -> tuple[bool, str]:
    docker = shutil.which("docker")
    if not docker:
        return False, "未找到 Docker。"
    result = _run([docker, "info", "--format", "{{.ServerVersion}}"])
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return False, detail[-1] if detail else "Docker 引擎未运行。"
    return True, result.stdout.strip()


def _container_exists(name: str) -> bool:
    result = _run(["docker", "ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}"])
    return result.returncode == 0 and name in result.stdout.split()


def _resolve_container_name(requested: str) -> str | None:
    if _container_exists(requested):
        return requested
    if requested == "law-workbench-openwebui":
        for candidate in ("workbench-openwebui", "open-webui"):
            if _container_exists(candidate):
                return candidate
    return None


def _container_running(name: str) -> bool:
    result = _run(["docker", "inspect", "--format", "{{.State.Running}}", name])
    return result.returncode == 0 and result.stdout.strip().lower() == "true"


def _container_port(name: str, default: int) -> int:
    result = _run(["docker", "port", name, "8080/tcp"])
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            value = line.rsplit(":", 1)[-1].strip()
            if value.isdigit():
                return int(value)
    return default


def _container_token(name: str) -> str:
    result = _run(["docker", "inspect", "--format", "{{range .Config.Env}}{{println .}}{{end}}", name])
    if result.returncode != 0:
        return ""
    prefix = "WORKBENCH_OPENWEBUI_TOKEN="
    for line in result.stdout.splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip()
    return ""


def _free_port(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return bool(payload.get("ok"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False


def _openwebui_health(port: int) -> bool:
    """Return whether the local Open WebUI HTTP endpoint is ready."""
    for path in ("/health", "/"):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2) as response:
                if 200 <= response.status < 400:
                    return True
        except (OSError, urllib.error.URLError):
            continue
    return False


def _wait_openwebui(port: int, timeout: float = 30) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _openwebui_health(port):
            return True
        time.sleep(.25)
    return False


def _stop_workbench(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, text=True)
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


def _python() -> str:
    requested = os.environ.get("ZAXI_PYTHON", "").strip()
    if requested:
        return requested
    local = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if local.is_file():
        return str(local)
    return sys.executable


def _default_data_dir() -> str:
    configured = os.environ.get("WORKBENCH_DATA_DIR", "").strip()
    if configured:
        return configured
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip() or str(Path.home())
        return str(Path(base) / "LawWorkbench" / "data")
    return str(Path.home() / "Library" / "Application Support" / "LawWorkbench" / "data")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container-name", default="law-workbench-openwebui")
    parser.add_argument("--openwebui-port", type=int, default=3000)
    parser.add_argument("--backend-port", type=int, default=8765)
    parser.add_argument("--frontend-port", type=int, default=5173)
    parser.add_argument("--data-dir", default=_default_data_dir())
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--check", action="store_true", help="启动并检查工作台与 Open WebUI，然后退出")
    args = parser.parse_args(argv)

    available, detail = _docker_available()
    if not available:
        print(f"无法启动 Open WebUI：{detail}", file=sys.stderr)
        print("请先启动 Docker Desktop，然后再次双击此启动器。", file=sys.stderr)
        return 2
    container_name = _resolve_container_name(args.container_name)
    if not container_name:
        print(f"未找到 Open WebUI 容器 {args.container_name}。", file=sys.stderr)
        print("首次配置请参考 integrations/README.md。完成一次 Pipe 配置后，日常只需再次双击此启动器。", file=sys.stderr)
        return 3
    if container_name != args.container_name:
        print(f"自动复用已有 Open WebUI 容器 {container_name}。", file=sys.stderr)

    if not _free_port(args.backend_port) or not _free_port(args.frontend_port):
        print("工作台端口已被占用。请先关闭已有工作台，或使用命令行指定其他端口。", file=sys.stderr)
        return 5

    if not _container_running(container_name):
        started = _run(["docker", "start", container_name])
        if started.returncode != 0:
            print(f"Open WebUI 容器启动失败：{(started.stderr or started.stdout).strip()}", file=sys.stderr)
            return 4

    environment = os.environ.copy()
    token = _container_token(container_name)
    if token:
        environment["WORKBENCH_OPENWEBUI_TOKEN"] = token
    command = [
        _python(), "-B", "-u", str(LAUNCHER), "--no-browser",
        "--backend-port", str(args.backend_port), "--frontend-port", str(args.frontend_port),
        "--data-dir", str(Path(args.data_dir).expanduser()),
    ]
    process = subprocess.Popen(command, cwd=str(ROOT), env=environment, text=True)
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not _health(args.backend_port):
            if process.poll() is not None:
                print(f"工作台启动失败，退出码 {process.returncode}。", file=sys.stderr)
                return 6
            time.sleep(.2)
        if not _health(args.backend_port):
            print("工作台健康检查超时。", file=sys.stderr)
            return 6
        openwebui_port = _container_port(container_name, args.openwebui_port)
        if not _wait_openwebui(openwebui_port):
            print("Open WebUI 健康检查超时。请确认容器日志和端口映射。", file=sys.stderr)
            return 7
        url = f"http://127.0.0.1:{openwebui_port}"
        print(json.dumps({
            "backend": f"http://127.0.0.1:{args.backend_port}",
            "workbench": f"http://127.0.0.1:{args.frontend_port}",
            "openwebui": url,
            "openwebui_health": True,
            "container": container_name,
        }, ensure_ascii=False), flush=True)
        if args.check:
            return 0
        if not args.no_browser:
            webbrowser.open(url)
        print("工作台和 Open WebUI 已启动。按 Ctrl+C 关闭工作台。Open WebUI 容器会保持运行。", flush=True)
        while True:
            if process.poll() is not None:
                return process.returncode or 0
            time.sleep(.5)
    except KeyboardInterrupt:
        return 0
    finally:
        _stop_workbench(process)


if __name__ == "__main__":
    raise SystemExit(main())
