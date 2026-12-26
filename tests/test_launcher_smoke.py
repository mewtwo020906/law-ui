"""Process-level smoke tests for the separated platform launcher."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib import request


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "platform" / "launch.py"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        blocker.bind(("127.0.0.1", 0))
        return int(blocker.getsockname()[1])


def port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(.2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


class LauncherSmokeTests(unittest.TestCase):
    def launcher_environment(self, db_path: Path) -> dict[str, str]:
        environment = os.environ.copy()
        environment["PYTHONUTF8"] = "1"
        environment["WORKBENCH_DB_PATH"] = str(db_path)
        return environment

    def run_check(self, backend_port: int, frontend_port: int, db_path: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, str(LAUNCHER), "--check", "--no-browser",
                "--backend-port", str(backend_port),
                "--frontend-port", str(frontend_port),
            ],
            cwd=str(ROOT),
            env=self.launcher_environment(db_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )

    def wait_for_port(self, port: int, expected: bool, timeout: float = 5) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if port_is_open(port) == expected:
                return
            time.sleep(.05)
        state = "open" if expected else "closed"
        self.fail(f"等待端口 {port} 变为 {state} 超时")

    def start_live_launcher(self, backend_port: int, frontend_port: int, db_path: Path) -> tuple[subprocess.Popen[str], list[str]]:
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        process = subprocess.Popen(
            [
                sys.executable, str(LAUNCHER), "--no-browser",
                "--backend-port", str(backend_port),
                "--frontend-port", str(frontend_port),
            ],
            cwd=str(ROOT),
            env=self.launcher_environment(db_path),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
        lines: list[str] = []
        reader = threading.Thread(target=lambda: lines.append(process.stdout.readline()), daemon=True)
        reader.start()
        reader.join(timeout=15)
        if not lines or not lines[0].strip():
            try:
                stderr = process.stderr.read()
            except (OSError, ValueError):
                stderr = ""
            process.kill()
            process.wait(timeout=5)
            self.fail(f"启动器没有输出就绪信息，返回码 {process.returncode}。{stderr}")
        try:
            json.loads(lines[0])
        except json.JSONDecodeError as exc:
            self._stop_live_launcher(process)
            self.fail(f"启动器输出不是 JSON：{lines[0]!r}，错误为 {exc}")
        return process, lines

    @staticmethod
    def _stop_live_launcher(process: subprocess.Popen[str]) -> None:
        if os.name == "nt":
            # CTRL_BREAK is best effort in a non-interactive test runner. Kill
            # the complete tree while the launcher PID is still available so
            # backend and frontend children cannot outlive the test.
            if process.poll() is None:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
        elif process.poll() is None:
            try:
                process.send_signal(signal.SIGINT)
            except (OSError, ValueError):
                process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        try:
            process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            pass

    def test_check_starts_both_services_and_cleans_processes(self) -> None:
        backend_port, frontend_port = free_port(), free_port()
        with tempfile.TemporaryDirectory() as folder:
            result = self.run_check(backend_port, frontend_port, Path(folder) / "launcher.sqlite")
        self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["backend"]["ok"])
        self.assertEqual(payload["backend"]["service"], "backend")
        self.assertIn(f"127.0.0.1:{frontend_port}/", payload["frontend"])
        self.wait_for_port(backend_port, False)
        self.wait_for_port(frontend_port, False)

    def test_backend_port_occupied_fails_without_replacing_existing_listener(self) -> None:
        backend_port, frontend_port = free_port(), free_port()
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("127.0.0.1", backend_port))
        blocker.listen(1)
        try:
            with tempfile.TemporaryDirectory() as folder:
                result = self.run_check(backend_port, frontend_port, Path(folder) / "launcher.sqlite")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("启动失败", result.stderr)
            self.assertEqual(blocker.getsockname()[1], backend_port)
            self.wait_for_port(frontend_port, False)
        finally:
            blocker.close()

    def test_frontend_port_occupied_stops_backend_after_failure(self) -> None:
        backend_port, frontend_port = free_port(), free_port()
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("127.0.0.1", frontend_port))
        blocker.listen(1)
        try:
            with tempfile.TemporaryDirectory() as folder:
                result = self.run_check(backend_port, frontend_port, Path(folder) / "launcher.sqlite")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("启动失败", result.stderr)
            self.assertEqual(blocker.getsockname()[1], frontend_port)
            self.wait_for_port(backend_port, False)
        finally:
            blocker.close()

    def test_duplicate_start_fails_and_first_instance_survives_until_graceful_exit(self) -> None:
        backend_port, frontend_port = free_port(), free_port()
        with tempfile.TemporaryDirectory() as folder:
            process, _ = self.start_live_launcher(backend_port, frontend_port, Path(folder) / "launcher.sqlite")
            try:
                self.wait_for_port(backend_port, True)
                self.wait_for_port(frontend_port, True)
                with tempfile.TemporaryDirectory() as second_folder:
                    duplicate = self.run_check(backend_port, frontend_port, Path(second_folder) / "launcher.sqlite")
                self.assertNotEqual(duplicate.returncode, 0)
                self.assertIn("启动失败", duplicate.stderr)
                with request.urlopen(f"http://127.0.0.1:{backend_port}/api/health", timeout=2) as response:
                    health = json.loads(response.read().decode("utf-8"))
                self.assertTrue(health["ok"])
            finally:
                self._stop_live_launcher(process)
        self.wait_for_port(backend_port, False)
        self.wait_for_port(frontend_port, False)


if __name__ == "__main__":
    unittest.main()
