"""Start the workbench together with an already configured Open WebUI container.

The first Open WebUI setup still happens once in the administrator UI. After
that, this launcher reuses the named container and opens the branded workbench
shell by default. Use ``--openwebui`` when the native Open WebUI page is needed.
It never removes containers, volumes, or user data.
"""

from __future__ import annotations

import argparse
import ctypes
from datetime import datetime, timezone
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
from urllib.parse import quote
import webbrowser


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "platform" / "launch.py"


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")


def _windows_log_path() -> Path:
    """Return the per-user log path used by the hidden Windows launcher."""
    base = os.environ.get("LOCALAPPDATA", "").strip() or str(Path.home())
    return Path(base) / "LawWorkbench" / "logs" / "openwebui-launcher.log"


def _append_launcher_log(message: str) -> None:
    """Append a diagnostic line without ever recording credentials or tokens."""
    try:
        path = _windows_log_path() if os.name == "nt" else Path.home() / ".law-workbench" / "logs" / "openwebui-launcher.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"{timestamp} {message}\n")
    except OSError:
        # Diagnostics must never prevent the launcher from returning its real error.
        pass


def _emit(stream, message: str) -> None:
    """Write to a stream when running with a console, and stay safe under pythonw."""
    if stream is not None:
        print(message, file=stream, flush=True)


def _show_windows_error(message: str) -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.user32.MessageBoxW(None, message, "法律研究工作台", 0x10)
    except (AttributeError, OSError):
        pass


def _failure(code: int, message: str, *, gui: bool = False) -> int:
    """Report a launcher failure in both interactive and hidden-start modes."""
    _emit(sys.stderr, message)
    _append_launcher_log(f"ERROR {code}: {message}")
    if gui:
        _show_windows_error(f"{message}\n\n日志文件：{_windows_log_path()}")
    return code


def _docker_available() -> tuple[bool, str]:
    docker = shutil.which("docker")
    if not docker:
        return False, "未找到 Docker。"
    try:
        result = _run([docker, "info", "--format", "{{.ServerVersion}}"])
    except OSError as exc:
        return False, f"无法启动 Docker CLI：{exc}"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raw = detail[-1] if detail else "Docker 引擎未运行。"
        lowered = raw.lower()
        if "permission denied" in lowered or "docker_engine" in lowered or "access is denied" in lowered:
            return False, "当前运行启动器的 Windows 账户无法访问 Docker Engine。请使用启动 Docker Desktop 的同一桌面账户双击启动器。若此版本启用 docker-users 组，再确认该账户已加入并重新登录 Windows。"
        if "cannot connect" in lowered or "is the docker daemon running" in lowered:
            return False, "Docker Desktop 尚未启动。请先启动 Docker Desktop，等待其状态变为 Running 后再次双击启动器。"
        return False, raw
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


def _stop_workbench(process: subprocess.Popen[str] | None) -> None:
    if process is None or process.poll() is not None:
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


def _shell_url(backend_port: int, frontend_port: int) -> str:
    backend_url = f"http://127.0.0.1:{backend_port}"
    return f"http://127.0.0.1:{frontend_port}/?backend={quote(backend_url, safe='')}"


def _find_free_port(start: int, limit: int = 100) -> int:
    """Find an available localhost port when the requested shell port is busy."""
    for port in range(max(1, start), min(65535, start + limit) + 1):
        if _free_port(port):
            return port
    raise RuntimeError("没有可用的法律研究工作台前端端口。请关闭占用端口的程序后重试。")


def _shell_frontend_ready(port: int) -> bool:
    """Avoid reusing an unrelated service that happens to listen on 5173."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1) as response:
            if response.status < 200 or response.status >= 400:
                return False
            body = response.read(64 * 1024).decode("utf-8", errors="ignore")
        return "<title>法律研究工作台</title>" in body and "app.js" in body
    except (OSError, urllib.error.URLError):
        return False


def _start_shell_frontend(port: int, environment: dict[str, str]) -> subprocess.Popen[str]:
    """Start only the owned static shell when the backend is already running."""
    return subprocess.Popen(
        [_python(), "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(ROOT / "frontend")],
        cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=environment,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container-name", default="law-workbench-openwebui")
    parser.add_argument("--openwebui-port", type=int, default=3000)
    parser.add_argument("--backend-port", type=int, default=8765)
    parser.add_argument("--frontend-port", type=int, default=5173)
    parser.add_argument("--data-dir", default=_default_data_dir())
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--check", action="store_true", help="启动并检查工作台与 Open WebUI，然后退出")
    parser.add_argument("--shell", action="store_true", help="打开法律研究工作台自有前端壳")
    parser.add_argument("--openwebui", action="store_true", help="打开原生 Open WebUI 页面")
    parser.add_argument("--windows-gui", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    gui = bool(args.windows_gui and os.name == "nt")
    _append_launcher_log(f"START container={args.container_name} backend_port={args.backend_port} frontend_port={args.frontend_port}")

    available, detail = _docker_available()
    if not available:
        return _failure(2, f"无法启动 Open WebUI：{detail}", gui=gui)
    container_name = _resolve_container_name(args.container_name)
    if not container_name:
        return _failure(
            3,
            f"未找到 Open WebUI 容器 {args.container_name}。\n首次配置请参考 integrations/README.md。完成一次 Pipe 配置后，日常只需再次双击此启动器。",
            gui=gui,
        )
    if container_name != args.container_name:
        _emit(sys.stderr, f"自动复用已有 Open WebUI 容器 {container_name}。")
        _append_launcher_log(f"REUSE container={container_name}")

    process: subprocess.Popen[str] | None = None
    frontend_process: subprocess.Popen[str] | None = None
    backend_reused = False
    shell_mode = not args.openwebui
    backend_free = _free_port(args.backend_port)
    frontend_free = _free_port(args.frontend_port)
    if not backend_free:
        if (gui or shell_mode) and _health(args.backend_port):
            backend_reused = True
            _append_launcher_log(f"REUSE existing workbench backend_port={args.backend_port}")
        else:
            return _failure(5, "工作台端口已被占用。请先关闭已有工作台，或使用命令行指定其他端口。", gui=gui)
    frontend_port = args.frontend_port
    frontend_reused = False
    if not frontend_free:
        if shell_mode and backend_reused and _shell_frontend_ready(frontend_port):
            frontend_reused = True
        else:
            try:
                frontend_port = _find_free_port(frontend_port + 1)
            except RuntimeError as exc:
                return _failure(5, str(exc), gui=gui)
            _append_launcher_log(f"FRONTEND port {args.frontend_port} busy; selected {frontend_port}")

    if not _container_running(container_name):
        started = _run(["docker", "start", container_name])
        if started.returncode != 0:
            detail = (started.stderr or started.stdout).strip() or "未知错误"
            return _failure(4, f"Open WebUI 容器启动失败：{detail}", gui=gui)

    environment = os.environ.copy()
    token = _container_token(container_name)
    if token:
        environment["WORKBENCH_OPENWEBUI_TOKEN"] = token
    command = [
        _python(), "-B", "-u", str(LAUNCHER), "--no-browser",
        "--backend-port", str(args.backend_port), "--frontend-port", str(frontend_port),
        "--data-dir", str(Path(args.data_dir).expanduser()),
    ]
    if not backend_reused and (not shell_mode or not frontend_reused):
        try:
            process = subprocess.Popen(command, cwd=str(ROOT), env=environment, text=True)
        except OSError as exc:
            return _failure(6, f"工作台进程无法启动：{exc}", gui=gui)
    try:
        deadline = time.monotonic() + 15
        while not backend_reused and time.monotonic() < deadline and not _health(args.backend_port):
            if process is not None and process.poll() is not None:
                return _failure(6, f"工作台启动失败，退出码 {process.returncode}。", gui=gui)
            time.sleep(.2)
        if not _health(args.backend_port):
            return _failure(6, "工作台健康检查超时。", gui=gui)
        if shell_mode and not frontend_reused and backend_reused:
            try:
                frontend_process = _start_shell_frontend(frontend_port, environment)
            except OSError as exc:
                return _failure(6, f"法律研究工作台前端无法启动：{exc}", gui=gui)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if frontend_process.poll() is not None:
                    return _failure(6, f"法律研究工作台前端启动失败，退出码 {frontend_process.returncode}。", gui=gui)
                if _shell_frontend_ready(frontend_port):
                    break
                time.sleep(.1)
            else:
                return _failure(6, "法律研究工作台前端健康检查超时。", gui=gui)
        openwebui_port = _container_port(container_name, args.openwebui_port)
        if not _wait_openwebui(openwebui_port):
            return _failure(7, "Open WebUI 健康检查超时。请确认容器日志和端口映射。", gui=gui)
        url = f"http://127.0.0.1:{openwebui_port}"
        # ``--openwebui`` always wins so wrappers can pass ``--shell`` as their
        # default without making the native-page compatibility switch useless.
        shell_mode = not args.openwebui
        payload = {
            "backend": f"http://127.0.0.1:{args.backend_port}",
            "workbench": f"http://127.0.0.1:{frontend_port}",
            "openwebui": url,
            "openwebui_health": True,
            "container": container_name,
            "workbench_reused": backend_reused,
            "browser_target": "shell" if shell_mode else "openwebui",
        }
        _emit(sys.stdout, json.dumps(payload, ensure_ascii=False))
        _append_launcher_log(f"READY container={container_name} openwebui={url} reused={backend_reused}")
        if args.check:
            return 0
        browser_url = _shell_url(args.backend_port, frontend_port) if shell_mode else url
        if not args.no_browser:
            webbrowser.open(browser_url)
        if shell_mode:
            _emit(sys.stdout, "法律研究工作台已启动。浏览器将打开自有前端壳。Open WebUI 容器会保持运行。")
        else:
            _emit(sys.stdout, "工作台和 Open WebUI 已启动。按 Ctrl+C 关闭工作台。Open WebUI 容器会保持运行。")
        while True:
            if process is not None and process.poll() is not None:
                return process.returncode or 0
            time.sleep(.5)
    except KeyboardInterrupt:
        return 0
    finally:
        if frontend_process is not None:
            _stop_workbench(frontend_process)
        _stop_workbench(process)


if __name__ == "__main__":
    raise SystemExit(main())
