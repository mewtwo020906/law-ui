"""Start the separated backend and frontend for Windows or macOS."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend" / "server.py"
FRONTEND = ROOT / "frontend"


def _python() -> str:
    requested = os.environ.get("ZAXI_PYTHON", "").strip()
    return requested or sys.executable


def _child_flags() -> int:
    if os.name != "nt":
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _ensure_ports_available(backend_port: int, frontend_port: int) -> None:
    if not 1 <= backend_port <= 65535 or not 1 <= frontend_port <= 65535:
        raise ValueError("端口必须在 1 到 65535 之间")
    if backend_port == frontend_port:
        raise RuntimeError("后端和前端不能使用同一端口")
    for label, port in (("后端", backend_port), ("前端", frontend_port)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as error:
                raise RuntimeError(f"{label}端口 {port} 已被占用") from error


def _start_backend(
    python: str,
    port: int,
    provider_base_url: str | None,
    provider_model: str | None,
    environment: dict[str, str] | None = None,
) -> subprocess.Popen:
    command = [python, "-B", "-u", str(BACKEND), "--host", "127.0.0.1", "--port", str(port)]
    if provider_base_url:
        command.extend(["--provider-base-url", provider_base_url])
    if provider_model:
        command.extend(["--provider-model", provider_model])
    return subprocess.Popen(
        command,
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=_child_flags(), env=environment,
    )


def _start_frontend(python: str, port: int, environment: dict[str, str] | None = None) -> subprocess.Popen:
    return subprocess.Popen(
        [python, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(FRONTEND)],
        cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        creationflags=_child_flags(), env=environment,
    )


def _runtime_environment(data_dir: str | None) -> dict[str, str] | None:
    if not data_dir:
        return None
    root = Path(data_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["WORKBENCH_DB_PATH"] = str(root / "workbench.sqlite3")
    environment["WORKBENCH_EXPORT_DIR"] = str(root / "exports")
    environment["WORKBENCH_ORIGINALS_DIR"] = str(root / "originals")
    return environment


def _frontend_url(frontend_port: int, backend_url: str) -> str:
    """Build a browser-safe URL for the separated frontend."""
    return f"http://127.0.0.1:{frontend_port}/?backend={quote(backend_url, safe='')}"


def _manual_url(frontend_port: int, backend_port: int, backend_url: str) -> str:
    """Return the URL a user should type into a browser.

    The normal ports use the short, stable URL because the frontend defaults
    to the same backend port. Custom backend ports keep the encoded backend
    query so the page still connects to the right service.
    """
    if backend_port == 8765:
        return f"http://127.0.0.1:{frontend_port}/"
    return _frontend_url(frontend_port, backend_url)


def _get(url: str, timeout: float = 0.5) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _wait(url: str, processes: list[subprocess.Popen], timeout: float = 10, *, json_response: bool = True) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for process in processes:
            if process.poll() is not None:
                output = process.stdout.read()[-1000:] if process.stdout else ""
                raise RuntimeError(f"子进程提前退出，代码 {process.returncode}。{output}")
        try:
            with urllib.request.urlopen(url, timeout=.5) as response:
                raw = response.read()
            return json.loads(raw.decode("utf-8")) if json_response else {}
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            time.sleep(.1)
    raise TimeoutError(f"等待服务超时：{url}")


def _stop(processes: list[subprocess.Popen]) -> None:
    for process in reversed(processes):
        if process.poll() is None:
            if os.name == "nt":
                # Terminating only the launcher process can detach a Python
                # child on Windows. Kill each owned process tree explicitly
                # while its PID is still available.
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                except (OSError, subprocess.TimeoutExpired):
                    process.terminate()
                finally:
                    # A restricted Windows account can reject taskkill even
                    # for a process owned by this launcher.  Keep a direct
                    # handle fallback so the standard entry never leaves a
                    # listener behind.
                    if process.poll() is None:
                        try:
                            subprocess.run(
                                [
                                    "powershell", "-NoProfile", "-NonInteractive", "-Command",
                                    f"Stop-Process -Id {process.pid} -Force -ErrorAction SilentlyContinue",
                                ],
                                capture_output=True,
                                text=True,
                                timeout=5,
                            )
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                    if process.poll() is None:
                        try:
                            process.kill()
                        except OSError:
                            pass
            else:
                process.terminate()
    for process in reversed(processes):
        if process.poll() is None:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-port", type=int, default=8765)
    parser.add_argument("--frontend-port", type=int, default=5173)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--check", action="store_true", help="启动并检查两个服务，然后退出")
    parser.add_argument("--provider-base-url", help="外部模型服务的 OpenAI 兼容 API 根地址")
    parser.add_argument("--provider-model", help="外部模型服务中的模型名")
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("WORKBENCH_DATA_DIR") or None,
        help="资料库、原件和导出文件的统一目录（也可由 WORKBENCH_DATA_DIR 提供）",
    )
    args = parser.parse_args(argv)
    if not BACKEND.is_file() or not FRONTEND.is_dir():
        print("外层项目不完整，需要 backend/server.py 和 frontend/。", file=sys.stderr)
        return 2

    try:
        _ensure_ports_available(args.backend_port, args.frontend_port)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"启动失败：{error}", file=sys.stderr)
        return 1

    backend_url = f"http://127.0.0.1:{args.backend_port}"
    frontend_url = _frontend_url(args.frontend_port, backend_url)
    processes: list[subprocess.Popen] = []
    try:
        python = _python()
        environment = _runtime_environment(args.data_dir)
        processes.append(_start_backend(python, args.backend_port, args.provider_base_url, args.provider_model, environment))
        health = _wait(f"{backend_url}/api/health", processes)
        processes.append(_start_frontend(python, args.frontend_port, environment))
        _wait(f"http://127.0.0.1:{args.frontend_port}/", processes, json_response=False)
        manual_url = _manual_url(args.frontend_port, args.backend_port, backend_url)
        print(
            json.dumps(
                {"backend": health, "frontend": frontend_url, "manual_url": manual_url},
                ensure_ascii=False,
            ),
            flush=True,
        )
        if args.check:
            return 0
        if not args.no_browser:
            webbrowser.open(frontend_url)
        else:
            print(f"浏览器地址：{manual_url}", flush=True)
        print("前后端已启动。按 Ctrl+C 关闭。", flush=True)
        while True:
            for process in processes:
                if process.poll() is not None:
                    raise RuntimeError(f"子进程已退出，代码 {process.returncode}")
            time.sleep(.5)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"启动失败：{error}", file=sys.stderr)
        return 1
    finally:
        _stop(processes)


if __name__ == "__main__":
    raise SystemExit(main())
