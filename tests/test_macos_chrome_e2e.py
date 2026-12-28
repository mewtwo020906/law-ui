"""Native macOS Chrome integration test for the separated launcher.

This test is intentionally skipped on other operating systems.  On macOS it
starts the same backend and static frontend used by ``platform/launch.py`` and
opens the result with the installed Google Chrome application.  The test does
not download a browser or claim native evidence when Chrome is unavailable.
"""

from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import quote
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / "platform"
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

try:
    from playwright.sync_api import sync_playwright, expect
except ImportError:  # pragma: no cover - optional browser dependency
    sync_playwright = None
    expect = None

import launch  # noqa: E402


MACOS_CHROME_PATHS = (
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
MACOS_CHROME_PATH = next((path for path in MACOS_CHROME_PATHS if path.is_file()), None)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_for_port(port: int, expected: bool, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _port_is_open(port) == expected:
            return
        time.sleep(.05)
    state = "open" if expected else "closed"
    raise AssertionError(f"macOS smoke test port {port} did not become {state}")


def _evidence_dir() -> Path | None:
    value = os.environ.get("WORKBENCH_MACOS_EVIDENCE_DIR", "").strip()
    if not value:
        return None
    path = Path(value).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


class MacOSModelHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(size).decode("utf-8"))
        self.server.received.append({"path": self.path, "payload": payload, "headers": dict(self.headers)})
        body = json.dumps({"choices": [{"message": {"content": "MACOS_EXTERNAL_TOKEN external model success"}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        return


class MacOSModelServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address) -> None:
        super().__init__(server_address, MacOSModelHandler)
        self.received: list[dict] = []


@unittest.skipUnless(sys.platform == "darwin", "requires macOS")
class MacOSNativeLauncherSmokeTests(unittest.TestCase):
    """Run the checked-in .command entry point on the target OS.

    The browser test below starts the two services directly so it can keep
    tighter control over the process handles.  This separate smoke test
    exercises the actual double-click entry point and verifies that
    ``--check`` leaves no listener behind.
    """

    def test_start_macos_command_check_starts_and_cleans_services(self) -> None:
        backend_port = _free_port()
        frontend_port = _free_port()
        while frontend_port == backend_port:
            frontend_port = _free_port()
        script = ROOT / "platform" / "start_macos.command"
        self.assertTrue(script.is_file())
        evidence_root = _evidence_dir()
        evidence = {
            "platform": sys.platform,
            "python": sys.executable,
            "launcher": str(script),
            "backend_port": backend_port,
            "frontend_port": frontend_port,
            "returncode": None,
            "backend_ok": False,
            "manual_url": None,
        }
        with tempfile.TemporaryDirectory(prefix="workbench-macos-launcher-") as directory:
            environment = os.environ.copy()
            environment["ZAXI_PYTHON"] = sys.executable
            environment["WORKBENCH_DATA_DIR"] = str(Path(directory) / "data")
            result = subprocess.run(
                [str(script), "--check", "--no-browser", "--backend-port", str(backend_port),
                 "--frontend-port", str(frontend_port)],
                cwd=str(ROOT),
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            evidence["returncode"] = result.returncode
            evidence["stdout"] = result.stdout
            evidence["stderr"] = result.stderr
            self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
            payload = json.loads(result.stdout.splitlines()[0])
            evidence["backend_ok"] = bool(payload["backend"]["ok"])
            evidence["manual_url"] = payload.get("manual_url")
            self.assertTrue(payload["backend"]["ok"])
            self.assertIn(f"127.0.0.1:{frontend_port}/", payload["frontend"])
            self.assertIn(f"127.0.0.1:{frontend_port}/", payload.get("manual_url", ""))
            self.assertIn("backend=", payload.get("manual_url", ""))
        _wait_for_port(backend_port, False)
        _wait_for_port(frontend_port, False)
        if evidence_root:
            (evidence_root / "macos-launcher-check.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )


@unittest.skipUnless(
    sys.platform == "darwin" and sync_playwright is not None and MACOS_CHROME_PATH is not None,
    "requires macOS, Playwright, and an installed native Chrome executable",
)
class MacOSChromeNativeEndToEndTests(unittest.TestCase):
    def test_native_chrome_loads_separated_launcher(self) -> None:
        backend_port = _free_port()
        frontend_port = _free_port()
        while frontend_port == backend_port:
            frontend_port = _free_port()
        backend_url = f"http://127.0.0.1:{backend_port}"
        processes = []
        evidence_root = _evidence_dir()
        evidence = {
            "platform": sys.platform,
            "python": sys.executable,
            "chrome_path": str(MACOS_CHROME_PATH),
            "backend_port": backend_port,
            "frontend_port": frontend_port,
            "browser_url": None,
            "health_ok": False,
            "model_requests": 0,
            "research_completed": False,
            "history_reopened": False,
        }
        model_server = MacOSModelServer(("127.0.0.1", 0))
        model_thread = threading.Thread(target=model_server.serve_forever, daemon=True)
        model_thread.start()
        with tempfile.TemporaryDirectory(prefix="workbench-macos-e2e-") as directory:
            environment = os.environ.copy()
            environment["WORKBENCH_DB_PATH"] = str(Path(directory) / "macos-browser.sqlite")
            environment.pop("LAW_CODE_DIR", None)
            previous_environment = os.environ.copy()
            os.environ.update(environment)
            try:
                python = sys.executable
                processes.append(launch._start_backend(python, backend_port, None, None))
                health = launch._wait(f"{backend_url}/api/health", processes)
                self.assertTrue(health.get("ok"))
                evidence["health_ok"] = True
                processes.append(launch._start_frontend(python, frontend_port))
                launch._wait(f"http://127.0.0.1:{frontend_port}/", processes, json_response=False)

                playwright = sync_playwright().start()
                try:
                    browser = playwright.chromium.launch(
                        headless=True,
                        executable_path=str(MACOS_CHROME_PATH),
                        args=["--disable-gpu"],
                    )
                    try:
                        page = browser.new_page(viewport={"width": 1280, "height": 1600})
                        url = f"http://127.0.0.1:{frontend_port}/classic.html?backend={quote(backend_url, safe='')}"
                        evidence["browser_url"] = url
                        page.goto(url, wait_until="networkidle")
                        expect(page.locator("#status")).to_have_text("\u540e\u7aef\u5df2\u8fde\u63a5", timeout=8_000)
                        expect(page.locator("#lawCodeStatus")).to_contain_text("\u672a\u914d\u7f6e", timeout=8_000)
                        source = Path(directory) / "macos-native.txt"
                        source.write_text("MACOS_NATIVE_TOKEN", encoding="utf-8")
                        page.locator("#files").set_input_files(str(source))
                        page.locator("#importForm button[type='submit']").click()
                        expect(page.locator("#importResult")).to_contain_text("\u5bfc\u5165 1", timeout=8_000)
                        page.locator("#searchInput").fill("MACOS_NATIVE_TOKEN")
                        page.locator("#searchForm button[type='submit']").click()
                        expect(page.locator("#searchResult")).to_contain_text("MACOS_NATIVE_TOKEN", timeout=8_000)
                        page.locator("details.settings summary").click()
                        page.locator("#providerName").fill("macOS 原生测试供应商")
                        page.locator("#providerUrl").fill(f"http://127.0.0.1:{model_server.server_port}/v1")
                        page.locator("#providerModel").fill("macos-native-model")
                        page.locator("#providerKey").fill("macos-native-secret")
                        page.locator("#providerForm button[type='submit']").click()
                        expect(page.locator("#providerResult")).to_have_text("\u8fde\u63a5\u6d4b\u8bd5\u6210\u529f", timeout=8_000)
                        self.assertEqual(len(model_server.received), 1)
                        research_source = Path(directory) / "macos-research.txt"
                        research_source.write_text(
                            "Title: macOS research fixture\nSource: local macOS test\nMACOS_RESEARCH_FACT\n\n"
                            "MACOS_RESEARCH_EVIDENCE\n\nMACOS_RESEARCH_LIMIT",
                            encoding="utf-8",
                        )
                        page.locator("#files").set_input_files(str(research_source))
                        page.locator("#importForm button[type='submit']").click()
                        expect(page.locator("#importResult")).to_contain_text("\u5bfc\u5165 1", timeout=8_000)
                        question = (
                            "Based on 2024-06-28, analyze MACOS_RESEARCH_FACT, "
                            "MACOS_RESEARCH_EVIDENCE and MACOS_RESEARCH_LIMIT, and form a research opinion."
                        )
                        page.locator("#question").fill(question)
                        page.locator("#researchForm button[type='submit']").click()
                        expect(page.locator("#researchResult")).to_contain_text("S00", timeout=12_000)
                        expect(page.locator("#researchResult")).to_contain_text("S09", timeout=12_000)
                        expect(page.locator("#researchResult")).to_contain_text("MACOS_RESEARCH_FACT", timeout=12_000)
                        expect(page.locator("#researchResult .step-list li")).to_have_count(10)
                        expect(page.locator("#researchResult .citation")).to_have_count(3)
                        evidence["research_completed"] = True
                        if evidence_root:
                            page.screenshot(path=str(evidence_root / "macos-research-result.png"), full_page=True)
                        with page.expect_download(timeout=8_000) as download_info:
                            page.locator("#researchResult .button-link").click()
                        download_path = download_info.value.path()
                        self.assertIsNotNone(download_path)
                        with zipfile.ZipFile(download_path) as archive:
                            document_xml = archive.read("word/document.xml").decode("utf-8")
                        self.assertIn("MACOS_RESEARCH_FACT", document_xml)
                        self.assertIn("MACOS_RESEARCH_EVIDENCE", document_xml)
                        self.assertIn("MACOS_RESEARCH_LIMIT", document_xml)
                        external_source = Path(directory) / "macos-external.txt"
                        external_source.write_text("MACOS_EXTERNAL_TOKEN external material", encoding="utf-8")
                        page.locator("#files").set_input_files(str(external_source))
                        page.locator("#importForm button[type='submit']").click()
                        expect(page.locator("#importResult")).to_contain_text("\u5bfc\u5165 1", timeout=8_000)
                        external_question = "Analyze MACOS_EXTERNAL_TOKEN and form a research opinion based on the material."
                        page.locator("#question").fill(external_question)
                        page.locator("#externalAllowed").check()
                        page.locator("#previewExternal").click()
                        expect(page.locator("#externalManifest")).to_contain_text("MACOS_EXTERNAL_TOKEN", timeout=8_000)
                        page.locator("#externalConfirmed").check()
                        page.locator("#researchForm button[type='submit']").click()
                        expect(page.locator("#researchResult")).to_contain_text("MACOS_EXTERNAL_TOKEN external model success", timeout=12_000)
                        expect(page.locator("#researchResult")).to_contain_text("model_call_status", timeout=12_000)
                        self.assertEqual(len(model_server.received), 2)
                        evidence["model_requests"] = len(model_server.received)
                        page.reload(wait_until="networkidle")
                        expect(page.locator("#status")).to_have_text("\u540e\u7aef\u5df2\u8fde\u63a5", timeout=8_000)
                        expect(page.locator("#documents")).to_contain_text("macos-native", timeout=8_000)
                        expect(page.locator("#history")).to_contain_text(question, timeout=8_000)
                        page.locator("#history [data-task]").first.click()
                        expect(page.locator("#researchResult .citation")).to_have_count(3)
                        evidence["history_reopened"] = True
                        if evidence_root:
                            page.screenshot(path=str(evidence_root / "macos-history-reopened.png"), full_page=True)
                        self.assertIn("backend=", page.url)
                    finally:
                        browser.close()
                finally:
                    playwright.stop()
            finally:
                os.environ.clear()
                os.environ.update(previous_environment)
                launch._stop(processes)
                _wait_for_port(backend_port, False)
                _wait_for_port(frontend_port, False)
                model_server.shutdown()
                model_server.server_close()
                model_thread.join(timeout=2)
                if evidence_root:
                    (evidence_root / "macos-chrome-e2e.json").write_text(
                        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )


if __name__ == "__main__":
    unittest.main()
