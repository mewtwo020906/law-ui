"""Browser-level end-to-end tests for the browser-facing workbench flows.

The test uses the installed Chrome executable instead of downloading a second
browser.  Environments without Playwright or Chrome skip this optional suite.
"""

from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote
import importlib.util
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

try:
    from playwright.sync_api import sync_playwright, expect
except ImportError:  # pragma: no cover - depends on the local test environment
    sync_playwright = None
    expect = None

from model_provider import ModelProvider, ProviderNotConfigured  # noqa: E402
from official_sources import OfficialSourceAdapter  # noqa: E402
from server import ApiHandler, LocalServer  # noqa: E402


WINDOWS_BROWSER_PATHS = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
)
MACOS_BROWSER_PATHS = (
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
    Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
LINUX_BROWSER_PATHS = (
    Path("/usr/bin/google-chrome"),
    Path("/usr/bin/chromium"),
    Path("/usr/bin/microsoft-edge"),
)
CHROME_CANDIDATES = WINDOWS_BROWSER_PATHS + MACOS_BROWSER_PATHS + LINUX_BROWSER_PATHS
CHROME_PATH = next((path for path in CHROME_CANDIDATES if path.exists()), None)


class QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        return


class FakeModelHandler(SimpleHTTPRequestHandler):
    """Deterministic local OpenAI-compatible endpoint for browser tests."""

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(size).decode("utf-8"))
        self.server.received.append({
            "path": self.path,
            "headers": dict(self.headers),
            "payload": payload,
        })
        if self.server.delay_seconds:
            time.sleep(self.server.delay_seconds)
        if self.server.status_code != 200:
            body = json.dumps({"error": {"code": self.server.error_code, "message": self.server.error_message}}, ensure_ascii=False).encode("utf-8")
            self.send_response(self.server.status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionAbortedError):
                return
            return
        response_payload = self.server.response_payload
        if response_payload is None:
            response_payload = {
                "choices": [{"message": {"content": self.server.response_text}}],
            }
        body = json.dumps(response_payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError):
            # A timed-out client closes its socket before the deterministic
            # delayed response is written.
            return

    def log_message(self, *_args) -> None:
        return


class FakeModelServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address, handler_class, *, response_text: str, delay_seconds: float = 0.0,
                 status_code: int = 200, error_code: str = "provider_error",
                 error_message: str = "provider error", response_payload: object | None = None):
        super().__init__(server_address, handler_class)
        self.response_text = response_text
        self.delay_seconds = delay_seconds
        self.status_code = status_code
        self.error_code = error_code
        self.error_message = error_message
        self.response_payload = response_payload
        self.received: list[dict] = []


class BrowserFailingProvider:
    def __init__(self, message: str = "外部模型服务返回 429") -> None:
        self.message = message
        self.calls = 0

    def status(self) -> dict:
        return {"configured": True, "connected": None, "provider": "浏览器失败测试", "model": "test-model"}

    def chat(self, _messages: list[dict], *, max_tokens: int = 1200) -> str:
        self.calls += 1
        raise ProviderNotConfigured(self.message)


@unittest.skipUnless(sync_playwright is not None and CHROME_PATH is not None,
                     "requires Playwright and a local Chrome or Edge executable")
class BrowserFeatureEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.model_servers: list[tuple[FakeModelServer, threading.Thread]] = []
        self.backend = LocalServer(("127.0.0.1", 0), ApiHandler,
                                   db_path=Path(self.temp.name) / "browser.sqlite")
        self.backend_thread = threading.Thread(target=self.backend.serve_forever, daemon=True)
        self.backend_thread.start()
        self._seed_official_sources()
        handler = partial(QuietStaticHandler, directory=str(FRONTEND))
        self.static = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.static_thread = threading.Thread(target=self.static.serve_forever, daemon=True)
        self.static_thread.start()
        self.playwright = sync_playwright().start()
        try:
            self.browser = self.playwright.chromium.launch(
                headless=True,
                executable_path=str(CHROME_PATH),
                args=["--disable-gpu"],
            )
        except Exception as error:
            self.playwright.stop()
            self.static.shutdown()
            self.static.server_close()
            self.backend.shutdown()
            self.backend.server_close()
            self.static_thread.join(timeout=2)
            self.backend_thread.join(timeout=2)
            self.temp.cleanup()
            self.skipTest(f"local Chrome could not be launched: {error}")
        self.page = self.browser.new_page(viewport={"width": 1440, "height": 2200})
        url = f"http://127.0.0.1:{self.static.server_port}/classic.html?backend={quote(self.backend_url, safe='')}"
        self.page.goto(url, wait_until="networkidle")
        expect(self.page.locator("#status")).to_have_text("后端已连接", timeout=8_000)

    @property
    def backend_url(self) -> str:
        return f"http://127.0.0.1:{self.backend.server_port}"

    def _start_model_server(self, response_text: str, *, delay_seconds: float = 0.0,
                            status_code: int = 200, error_code: str = "provider_error",
                            error_message: str = "provider error",
                            response_payload: object | None = None) -> FakeModelServer:
        model_server = FakeModelServer(("127.0.0.1", 0), FakeModelHandler,
                                       response_text=response_text, delay_seconds=delay_seconds,
                                       status_code=status_code, error_code=error_code,
                                       error_message=error_message, response_payload=response_payload)
        model_thread = threading.Thread(target=model_server.serve_forever, daemon=True)
        model_thread.start()
        self.model_servers.append((model_server, model_thread))
        return model_server

    @staticmethod
    def _model_base_url(model_server: FakeModelServer) -> str:
        return f"http://127.0.0.1:{model_server.server_port}/v1"

    def tearDown(self) -> None:
        if hasattr(self, "browser"):
            self.browser.close()
        if hasattr(self, "playwright"):
            self.playwright.stop()
        if hasattr(self, "static"):
            self.static.shutdown()
            self.static.server_close()
        if hasattr(self, "backend"):
            self.backend.shutdown()
            self.backend.server_close()
        if hasattr(self, "static_thread"):
            self.static_thread.join(timeout=2)
        if hasattr(self, "backend_thread"):
            self.backend_thread.join(timeout=2)
        for model_server, model_thread in getattr(self, "model_servers", []):
            model_server.shutdown()
            model_server.server_close()
            model_thread.join(timeout=2)
        self.temp.cleanup()

    def _seed_official_sources(self) -> None:
        source = OfficialSourceAdapter(self.backend.storage)
        source.register_version({
            "law_name": "公司法", "article": "第二十八条", "version_label": "2018年版",
            "effective_from": "2018-01-01", "effective_to": "2024-06-30",
            "text": "2018版第二十八条原文", "source_url": "https://flk.npc.gov.cn/detail2.html",
            "verified": True,
        })
        source.register_version({
            "law_name": "公司法", "article": "第四十九条", "version_label": "2023年修订",
            "effective_from": "2024-07-01", "text": "2023修订第四十九条原文",
            "source_url": "https://flk.npc.gov.cn/detail2.html", "verified": True,
        })

    def _write_case_files(self) -> list[str]:
        files = {
            "case-full-one.txt": "标题：合同解除判决\n案号：(2024)京01民终9号\n法院：北京市第一中级人民法院\n裁判日期：2024年6月28日\n正文：合同解除应有法律依据。",
            "case-full-two.txt": "标题：证据责任判决\n案号：(2024)沪01民终3号\n法院：上海市第一中级人民法院\n裁判日期：2024年7月3日\n正文：证明责任应有明确依据。",
            "case-pending.txt": "标题：待补正文案例\n案号：(2023)粤01民初2号\n法院：广东省广州市中级人民法院\n正文状态：待补\n原链接：https://example.test/pending",
        }
        paths = []
        for filename, content in files.items():
            path = Path(self.temp.name) / filename
            path.write_text(content, encoding="utf-8")
            paths.append(str(path))
        return paths

    def _write_text_fixture(self, filename: str, content: str) -> str:
        path = Path(self.temp.name) / filename
        path.write_text(content, encoding="utf-8")
        return str(path)

    def _import_scholar(self, title: str, content: str, kind: str) -> None:
        self.page.locator("#scholarTitle").fill(title)
        self.page.locator("#scholarContent").fill(content)
        self.page.locator("#scholarKind").select_option(kind)
        self.page.locator("#scholarImportForm button[type='submit']").click()
        expect(self.page.locator("#scholarImportResult")).to_contain_text("已导入", timeout=8_000)

    def _write_scholar_pdf(self) -> str:
        if importlib.util.find_spec("fitz") is None:
            self.skipTest("requires PyMuPDF to create the browser PDF fixture")
        import fitz

        document = fitz.open()
        document.new_page().insert_text((72, 72), "first page context")
        document.new_page().insert_text((72, 72), "proportionality requires necessity review")
        path = Path(self.temp.name) / "scholar-browser.pdf"
        path.write_bytes(document.tobytes())
        document.close()
        return str(path)

    def _create_case(self, name: str) -> None:
        self.page.once("dialog", lambda dialog: dialog.accept(name))
        self.page.locator("#newCase").click()
        expect(self.page.locator("#caseSelect")).to_contain_text(name, timeout=8_000)
        self.page.locator("#caseSelect").select_option(label=name)

    def _import_private_case_material(self, filename: str, title: str, text: str, *, expect_versioned: bool = False) -> None:
        path = Path(self.temp.name) / filename
        path.write_text(f"标题：{title}\n正文：{text}", encoding="utf-8")
        self.page.locator("#visibility").select_option("private")
        self.page.locator("#files").set_input_files(str(path))
        self.page.locator("#importForm button[type='submit']").click()
        if expect_versioned:
            expect(self.page.locator("#importResult")).to_contain_text("1", timeout=8_000)
        else:
            expect(self.page.locator("#importResult")).to_contain_text("导入 1 篇", timeout=8_000)
        expect(self.page.locator("#documents")).to_contain_text(title, timeout=8_000)

    def _search_browser_text(self, query: str, expected: str) -> None:
        self.page.locator("#searchInput").fill(query)
        with self.page.expect_response(lambda response: "/api/search" in response.url and response.request.method == "POST"):
            self.page.locator("#searchForm button[type='submit']").click()
        expect(self.page.locator("#searchResult")).to_contain_text(expected, timeout=8_000)

    def _run_browser_research(self, question: str) -> None:
        self.page.locator("#question").fill(question)
        self.page.locator("#researchForm button[type='submit']").click()
        expect(self.page.locator("#researchResult")).to_contain_text("研究草稿", timeout=12_000)
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)

    def test_browser_law_code_manifest_is_visible_and_read_only(self) -> None:
        root = Path(self.temp.name) / "law-code"
        (root / "nested").mkdir(parents=True)
        (root / "chapter.txt").write_text("LAW_CODE_SECRET", encoding="utf-8")
        (root / "nested" / "appendix.md").write_text("appendix source", encoding="utf-8")
        snapshots = {path: (path.stat().st_size, path.stat().st_mtime_ns) for path in root.rglob("*") if path.is_file()}
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(root)
        try:
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u5df2\u8bfb\u53d6", timeout=8_000)
            manifest = self.page.locator("#lawCodeManifest")
            expect(manifest).to_contain_text("chapter.txt", timeout=8_000)
            expect(manifest).to_contain_text("nested/appendix.md", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(2, timeout=8_000)
            text = manifest.inner_text()
            self.assertNotIn("LAW_CODE_SECRET", text)
            self.assertNotIn(str(root), text)
            self.assertRegex(text, r"SHA-256 [0-9a-f]{64}")
            self.assertRegex(text, r"20\d{2}-\d{2}-\d{2}T")
            for path, snapshot in snapshots.items():
                self.assertIn(str(snapshot[0]), text)
                self.assertEqual((path.stat().st_size, path.stat().st_mtime_ns), snapshot)
        finally:
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_reports_missing_directory(self) -> None:
        missing = Path(self.temp.name) / "missing-law-code"
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(missing)
        try:
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u76ee\u5f55\u4e0d\u5b58\u5728", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(0)
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("\u6ca1\u6709\u53ef\u663e\u793a\u7684\u6587\u4ef6\u6458\u8981")
        finally:
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_reports_not_configured(self) -> None:
        previous = os.environ.pop("LAW_CODE_DIR", None)
        try:
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u672a\u914d\u7f6e", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(0)
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("\u6ca1\u6709\u53ef\u663e\u793a\u7684\u6587\u4ef6\u6458\u8981")
        finally:
            if previous is not None:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_reports_invalid_file_path(self) -> None:
        invalid = Path(self.temp.name) / "law-code-file.txt"
        invalid.write_text("not a directory", encoding="utf-8")
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(invalid)
        try:
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u76ee\u5f55\u65e0\u6548", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(0)
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("\u6ca1\u6709\u53ef\u663e\u793a\u7684\u6587\u4ef6\u6458\u8981")
        finally:
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_skips_symlink_and_keeps_regular_files(self) -> None:
        root = Path(self.temp.name) / "symlink-law-code"
        root.mkdir()
        (root / "regular.txt").write_text("regular source", encoding="utf-8")
        outside = Path(self.temp.name) / "outside-law-code.txt"
        outside.write_text("SYMLINK_SECRET", encoding="utf-8")
        try:
            (root / "linked.txt").symlink_to(outside)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"symlink creation unavailable: {error}")
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(root)
        try:
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u5df2\u8bfb\u53d6", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(1)
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("regular.txt")
            self.assertNotIn("linked.txt", self.page.locator("#lawCodeManifest").inner_text())
            self.assertNotIn("SYMLINK_SECRET", self.page.locator("#lawCodeManifest").inner_text())
        finally:
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_reports_partial_files(self) -> None:
        root = Path(self.temp.name) / "partial-law-code"
        root.mkdir()
        (root / "chapter.txt").write_text("partial source", encoding="utf-8")
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(root)
        try:
            with patch("law_code_manifest._file_digest", side_effect=OSError("permission denied")):
                self.page.locator("#refreshLawCode").click()
                expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u90e8\u5206\u6587\u4ef6\u4e0d\u53ef\u8bfb", timeout=8_000)
                expect(self.page.locator("#lawCodeManifest")).to_contain_text("skipped_files=1")
                expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(0)
        finally:
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_reports_multiple_partial_files(self) -> None:
        root = Path(self.temp.name) / "multiple-partial-law-code"
        root.mkdir()
        for name in ("chapter-a.txt", "chapter-b.txt", "chapter-c.txt"):
            (root / name).write_text(name, encoding="utf-8")
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(root)
        try:
            with patch("law_code_manifest._file_digest", side_effect=OSError("permission denied")):
                self.page.locator("#refreshLawCode").click()
                expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u90e8\u5206\u6587\u4ef6\u4e0d\u53ef\u8bfb", timeout=8_000)
                expect(self.page.locator("#lawCodeManifest")).to_contain_text("skipped_files=3")
                expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(0)
        finally:
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_retries_after_transient_partial_read(self) -> None:
        root = Path(self.temp.name) / "retry-law-code"
        root.mkdir()
        for name in ("retry-a.txt", "retry-b.txt"):
            (root / name).write_text(name, encoding="utf-8")
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(root)
        try:
            with patch("law_code_manifest._file_digest", side_effect=OSError("temporary read failure")):
                self.page.locator("#refreshLawCode").click()
                expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u90e8\u5206\u6587\u4ef6\u4e0d\u53ef\u8bfb", timeout=8_000)
                expect(self.page.locator("#lawCodeManifest")).to_contain_text("skipped_files=2")
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u5df2\u8bfb\u53d6", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(2)
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("retry-a.txt")
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("retry-b.txt")
            expect(self.page.locator("#lawCodeManifest")).not_to_contain_text("skipped_files=2")
        finally:
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_law_code_manifest_refresh_failure_is_visible(self) -> None:
        def fail_manifest(route) -> None:
            route.fulfill(
                status=503,
                content_type="application/json",
                body='{"ok": false, "error": "simulated manifest refresh failure"}',
            )

        self.page.route("**/api/law-code/manifest", fail_manifest)
        try:
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u6cd5\u5f8b\u4ee3\u7801\u6e05\u5355\u8bfb\u53d6\u5931\u8d25", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("simulated manifest refresh failure")
        finally:
            self.page.unroute("**/api/law-code/manifest", fail_manifest)

    def test_browser_law_code_manifest_recovers_after_refresh_failure(self) -> None:
        root = Path(self.temp.name) / "recover-law-code"
        root.mkdir()
        (root / "recovered.txt").write_text("recovered source", encoding="utf-8")
        previous = os.environ.get("LAW_CODE_DIR")
        os.environ["LAW_CODE_DIR"] = str(root)

        def fail_manifest(route) -> None:
            route.fulfill(
                status=503,
                content_type="application/json",
                body='{"ok": false, "error": "temporary manifest failure"}',
            )

        route_active = True
        self.page.route("**/api/law-code/manifest", fail_manifest)
        try:
            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u6cd5\u5f8b\u4ee3\u7801\u6e05\u5355\u8bfb\u53d6\u5931\u8d25", timeout=8_000)
            self.page.unroute("**/api/law-code/manifest", fail_manifest)
            route_active = False

            self.page.locator("#refreshLawCode").click()
            expect(self.page.locator("#lawCodeStatus")).to_contain_text("\u5df2\u8bfb\u53d6", timeout=8_000)
            expect(self.page.locator("#lawCodeManifest .law-code-file")).to_have_count(1)
            expect(self.page.locator("#lawCodeManifest")).to_contain_text("recovered.txt")
            expect(self.page.locator("#lawCodeManifest")).not_to_contain_text("temporary manifest failure")
        finally:
            if route_active:
                self.page.unroute("**/api/law-code/manifest", fail_manifest)
            if previous is None:
                os.environ.pop("LAW_CODE_DIR", None)
            else:
                os.environ["LAW_CODE_DIR"] = previous

    def test_browser_flows_for_sources_cases_and_restricted_scholar(self) -> None:
        # Official source UI queries both historical versions and surfaces a
        # missing version warning without substituting the newer text.
        self.page.locator("#lawName").fill("公司法")
        self.page.locator("#lawArticle").fill("第二十八条")
        self.page.locator("#lawDate").fill("2024-06-28")
        self.page.locator("#lawForm button[type='submit']").click()
        expect(self.page.locator("#lawResult")).to_contain_text("2018年版", timeout=8_000)
        expect(self.page.locator("#lawResult")).to_contain_text("2018版第二十八条原文")
        expect(self.page.locator("#lawResult")).to_contain_text("施行：2018-01-01")
        expect(self.page.locator("#lawResult")).to_contain_text("全国人大国家法律法规数据库")

        self.page.locator("#lawArticle").fill("第四十九条")
        self.page.locator("#lawDate").fill("2024-07-03")
        self.page.locator("#lawForm button[type='submit']").click()
        expect(self.page.locator("#lawResult")).to_contain_text("2023年修订", timeout=8_000)
        expect(self.page.locator("#lawResult")).to_contain_text("施行：2024-07-01")

        self.page.locator("#lawArticle").fill("第二十八条")
        self.page.locator("#lawDate").fill("2024-07-03")
        self.page.locator("#lawForm button[type='submit']").click()
        expect(self.page.locator("#lawResult")).to_contain_text("缺少请求日期施行的历史版本", timeout=8_000)

        # Three case records are imported through the file chooser.  The
        # pending record remains visible while only full text is searchable.
        case_files = self._write_case_files()
        self.page.locator("#caseFiles").set_input_files(case_files)
        self.page.locator("#caseImportForm button[type='submit']").click()
        expect(self.page.locator("#caseImportResult")).to_contain_text("导入 2 篇", timeout=8_000)
        expect(self.page.locator("#caseImportResult")).to_contain_text("待补 1 篇")
        expect(self.page.locator("#caseRecords")).to_contain_text("合同解除判决")
        expect(self.page.locator("#caseRecords")).to_contain_text("待补正文案例")

        self.page.locator("#caseFiles").set_input_files(case_files[0])
        self.page.locator("#caseImportForm button[type='submit']").click()
        expect(self.page.locator("#caseImportResult")).to_contain_text("重复 1 篇", timeout=8_000)
        expect(self.page.locator("#caseRecords .document-row")).to_have_count(3)
        self.page.locator("#searchInput").fill("合同解除")
        self.page.locator("#searchForm button[type='submit']").click()
        expect(self.page.locator("#searchResult")).to_contain_text("(2024)京01民终9号", timeout=8_000)
        expect(self.page.locator("#searchResult")).to_contain_text("北京市第一中级人民法院")

        # Restricted scholar mode imports two books, then searches only the
        # selected book and content kind.
        self.page.locator("#scholarName").fill("张三")
        self._import_scholar("行政法论", "行政裁量应当说明理由。", "原话")
        self._import_scholar("证据法专题", "作者转述证明责任与程序保障的关系。", "转述")
        self.page.locator("#refreshScholarBooks").click()
        books = self.page.locator("#scholarBooks input[type='checkbox']")
        expect(books).to_have_count(2, timeout=8_000)
        books.nth(0).check()
        self.page.locator("#scholarQuery").fill("行政裁量")
        self.page.locator("#scholarSearchKind").select_option("原话")
        self.page.locator("#scholarSearchButton").click()
        expect(self.page.locator("#scholarResult")).to_contain_text("行政法论", timeout=8_000)
        self.assertNotIn("证据法专题", self.page.locator("#scholarResult").inner_text())

        books.nth(0).uncheck()
        books.nth(1).check()
        self.page.locator("#scholarQuery").fill("证明责任")
        self.page.locator("#scholarSearchKind").select_option("转述")
        self.page.locator("#scholarSearchButton").click()
        expect(self.page.locator("#scholarResult")).to_contain_text("证据法专题", timeout=8_000)
        expect(self.page.locator("#scholarResult")).to_contain_text("转述")
        self.assertNotIn("行政法论", self.page.locator("#scholarResult").inner_text())

        # A browser refresh must reload the persisted case records and scholar
        # catalog from the real backend.
        self.page.reload(wait_until="networkidle")
        expect(self.page.locator("#status")).to_have_text("后端已连接", timeout=8_000)
        expect(self.page.locator("#caseRecords")).to_contain_text("合同解除判决", timeout=8_000)
        self.page.locator("#scholarName").fill("张三")
        self.page.locator("#refreshScholarBooks").click()
        expect(self.page.locator("#scholarBooks input[type='checkbox']")).to_have_count(2, timeout=8_000)

    def test_browser_scholar_pdf_upload_keeps_page_locator(self) -> None:
        pdf_path = self._write_scholar_pdf()
        self.page.locator("#scholarName").fill("周七")
        self.page.locator("#scholarTitle").fill("行政裁量")
        self.page.locator("#scholarEdition").fill("第1版")
        self.page.locator("#scholarVersion").fill("2023")
        self.page.locator("#scholarFile").set_input_files(pdf_path)
        self.page.locator("#scholarKind").select_option("原话")
        self.page.locator("#scholarImportForm button[type='submit']").click()
        expect(self.page.locator("#scholarImportResult")).to_contain_text("已导入 行政裁量", timeout=8_000)
        expect(self.page.locator("#scholarImportResult")).to_contain_text("识别 2 段")
        self.page.locator("#refreshScholarBooks").click()
        books = self.page.locator("#scholarBooks input[type='checkbox']")
        expect(books).to_have_count(1, timeout=8_000)
        books.check()
        self.page.locator("#scholarQuery").fill("proportionality")
        self.page.locator("#scholarSearchKind").select_option("原话")
        self.page.locator("#scholarSearchButton").click()
        expect(self.page.locator("#scholarResult")).to_contain_text("proportionality", timeout=8_000)
        expect(self.page.locator("#scholarResult")).to_contain_text("第2页")

    def test_browser_history_filters_by_keyword_and_creation_date(self) -> None:
        question = "HIS01_HISTORY_FILTER_TOKEN local research"
        self._run_browser_research(question)

        self.page.locator("#historyQuery").fill("HIS01_HISTORY_FILTER_TOKEN")
        with self.page.expect_response(lambda response: "/api/tasks" in response.url and response.request.method == "GET"):
            self.page.locator("#historyFilter button[type='submit']").click()
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        self.assertEqual(self.page.locator("#history [data-task]").count(), 1)

        self.page.locator("#historyFrom").fill("2999-01-01")
        with self.page.expect_response(lambda response: "/api/tasks" in response.url and response.request.method == "GET"):
            self.page.locator("#historyFilter button[type='submit']").click()
        expect(self.page.locator("#history")).to_contain_text("\u8fd8\u6ca1\u6709\u5386\u53f2\u4efb\u52a1", timeout=8_000)
        self.assertEqual(self.page.locator("#history [data-task]").count(), 0)

        today = datetime.now(timezone.utc).date().isoformat()
        self.page.locator("#historyFrom").fill(today)
        self.page.locator("#historyTo").fill(today)
        with self.page.expect_response(lambda response: "/api/tasks" in response.url and response.request.method == "GET"):
            self.page.locator("#historyFilter button[type='submit']").click()
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        self.page.locator("#clearHistoryFilter").click()
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)

    def test_browser_folder_import_and_per_file_results(self) -> None:
        folder = Path(self.temp.name) / "folder-import"
        nested = folder / "nested"
        nested.mkdir(parents=True)
        (folder / "原文.txt").write_text("标题：文件夹原文\n正文：P002_GOOD_TOKEN", encoding="utf-8")
        (nested / "重复原文.txt").write_text("标题：文件夹原文\n正文：P002_GOOD_TOKEN", encoding="utf-8")
        (nested / "第二份.md").write_text("标题：第二份文件夹原文\n正文：P002_SECOND_TOKEN", encoding="utf-8")
        (folder / "不支持.bin").write_bytes(b"binary placeholder")

        self.page.locator("#folderFiles").set_input_files(str(folder))
        expect(self.page.locator("#importSelection")).to_contain_text("已选择 4 个文件", timeout=8_000)
        self.page.locator("#importForm button[type='submit']").click()

        expect(self.page.locator("#importResult")).to_contain_text("导入 2 篇", timeout=8_000)
        expect(self.page.locator("#importResult")).to_contain_text("重复 1 篇")
        expect(self.page.locator("#importResult")).to_contain_text("失败 1 篇")
        rows = self.page.locator("#importItems .import-item")
        expect(rows).to_have_count(4)
        expect(self.page.locator("#importItems")).to_contain_text("原文.txt")
        expect(self.page.locator("#importItems")).to_contain_text("重复原文.txt")
        expect(self.page.locator("#importItems")).to_contain_text("第二份.md")
        expect(self.page.locator("#importItems")).to_contain_text("不支持.bin")
        expect(self.page.locator("#importItems .import-item.success .import-status")).to_have_count(2)
        expect(self.page.locator("#importItems .import-item.success .import-status").first).to_have_text("新增")
        expect(self.page.locator("#importItems .import-item.duplicate .import-status")).to_have_count(1)
        expect(self.page.locator("#importItems .import-item.duplicate .import-status")).to_have_text("重复")
        expect(self.page.locator("#importItems .import-item.failed .import-status")).to_have_count(1)
        expect(self.page.locator("#importItems .import-item.failed .import-status")).to_have_text("失败")
        expect(self.page.locator("#importItems .import-item.failed")).to_contain_text("不支持的文件格式")
        expect(self.page.locator("#documents")).to_contain_text("文件夹原文", timeout=8_000)
        expect(self.page.locator("#documents")).to_contain_text("第二份文件夹原文", timeout=8_000)

        self.page.locator("#folderFiles").set_input_files(str(folder))
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("导入 0 篇", timeout=8_000)
        expect(self.page.locator("#importResult")).to_contain_text("重复 3 篇")
        expect(self.page.locator("#importResult")).to_contain_text("失败 1 篇")
        expect(self.page.locator("#importItems .import-item.duplicate")).to_have_count(3)

    def test_browser_legal_skills_panel_lists_bundled_catalog(self) -> None:
        self.page.locator("details.advanced-tools summary").first.click()
        expect(self.page.locator("#legalSkillsStatus")).to_contain_text("38 项技能", timeout=8_000)
        expect(self.page.locator("[data-legal-skill]")).to_have_count(38)
        self.page.locator('[data-legal-skill][value="deductive-reasoning"]').check()
        expect(self.page.locator("#legalSkillsPreview")).to_contain_text("deductive-reasoning", timeout=8_000)

    def test_browser_web_search_control_is_inside_external_confirmation(self) -> None:
        self.page.locator("#externalAllowed").check()
        expect(self.page.locator("#webSearch")).to_be_visible()
        expect(self.page.locator("#externalConfirmed")).to_be_visible()
        expect(self.page.locator("#externalNotice")).to_contain_text("DuckDuckGo")

    def test_browser_research_flow_and_word_export(self) -> None:
        material = self._write_text_fixture(
            "research-material.txt",
            "标题：行政处理研究材料\n来源：本地测试材料\n正文：现场记录证明行政处理事实依据。\n\n书面证据支持行政处理法律适用。\n\n比例原则要求行政处理保持必要限度。",
        )
        self.page.locator("details.advanced-tools summary").first.click()
        self.page.locator("#lawName").fill("公司法")
        self.page.locator("#lawArticle").fill("第二十八条")
        self.page.locator("#lawDate").fill("2024-06-28")
        self.page.locator("#lawForm button[type='submit']").click()
        expect(self.page.locator("#lawResult")).to_contain_text("2018年版", timeout=8_000)

        self.page.locator("#files").set_input_files(material)
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("导入 1 篇", timeout=8_000)

        question = "根据2024年6月28日材料，分析现场记录、书面证据和比例原则，形成研究意见。"
        self.page.locator("#question").fill(question)
        with self.page.expect_request(lambda request: "/api/research" in request.url and request.method == "POST") as research_request_info:
            self.page.locator("#researchForm button[type='submit']").click()
        research_payload = research_request_info.value.post_data_json
        self.assertFalse(research_payload["external_allowed"])
        self.assertFalse(research_payload["external_confirmed"])
        expect(self.page.locator("#researchResult")).to_contain_text("研究流程", timeout=8_000)
        result_text = self.page.locator("#researchResult").inner_text()
        for step_id in ("S00", "S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "S09"):
            self.assertIn(step_id, result_text)
        expected_statuses = ["completed", "completed", "completed", "blocked", "completed", "completed", "completed", "completed", "completed", "skipped"]
        steps = self.page.locator("#researchResult .step-list li")
        expect(steps).to_have_count(10)
        for index, status in enumerate(expected_statuses):
            expect(steps.nth(index).locator(".step-status")).to_have_text(status)
        self.assertIn("S04 时间效力｜completed", result_text)
        self.assertIn("引用与原文回查", result_text)
        self.assertIn("行政处理研究材料", result_text)
        self.assertIn("现场记录证明行政处理事实依据", result_text)
        self.assertIn("书面证据支持行政处理法律适用", result_text)
        self.assertIn("比例原则要求行政处理保持必要限度", result_text)
        self.assertIn("待核实", result_text)
        citations = self.page.locator("#researchResult .citation")
        expect(citations).to_have_count(3)
        for index, (location, excerpt) in enumerate((
            ("第1段", "现场记录证明行政处理事实依据"),
            ("第2段", "书面证据支持行政处理法律适用"),
            ("第3段", "比例原则要求行政处理保持必要限度"),
        )):
            expect(citations.nth(index)).to_contain_text(location)
            expect(citations.nth(index)).to_contain_text(excerpt)
            expect(citations.nth(index)).to_contain_text("待核实")

        with self.page.expect_download(timeout=8_000) as download_info:
            self.page.locator("#researchResult .button-link").click()
        download = download_info.value
        self.assertTrue(download.suggested_filename.endswith(".docx"))
        downloaded_path = download.path()
        self.assertIsNotNone(downloaded_path)
        with zipfile.ZipFile(downloaded_path) as archive:
            document_xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("行政处理研究材料", document_xml)
        self.assertIn("现场记录证明行政处理事实依据", document_xml)
        self.assertIn("书面证据支持行政处理法律适用", document_xml)
        self.assertIn("比例原则要求行政处理保持必要限度", document_xml)
        self.assertIn("来源与原文定位", document_xml)
        self.assertIn("待核实", document_xml)
        for location in ("第1段", "第2段", "第3段"):
            self.assertIn(location, document_xml)
        report_headings = (
            "研究问题", "关键事实与证据", "法源或资料", "正反分析",
            "初步判断", "待核实与证据缺口", "来源与原文定位",
        )
        heading_positions = [document_xml.index(heading) for heading in report_headings]
        self.assertEqual(heading_positions, sorted(heading_positions))

        self.page.reload(wait_until="networkidle")
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        self.page.locator("#history [data-task]").first.click()
        expect(self.page.locator("#researchResult")).to_contain_text("S00", timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("行政处理研究材料")
        restored_citations = self.page.locator("#researchResult .citation")
        expect(restored_citations).to_have_count(3)
        expect(restored_citations.nth(0)).to_contain_text("第1段")
        expect(restored_citations.nth(0)).to_contain_text("现场记录证明行政处理事实依据")
        expect(restored_citations.nth(1)).to_contain_text("第2段")
        expect(restored_citations.nth(1)).to_contain_text("书面证据支持行政处理法律适用")
        expect(restored_citations.nth(2)).to_contain_text("第3段")
        expect(restored_citations.nth(2)).to_contain_text("比例原则要求行政处理保持必要限度")

    def test_browser_ai01_research_plan_can_be_edited_before_submit(self) -> None:
        question = "Analyze administrative facts and legal application with evidence and counterarguments"
        self.page.locator("#question").fill(question)
        self.page.locator("#previewPlan").click()
        expect(self.page.locator("#planSteps [data-plan-step]")).to_have_count(10, timeout=8_000)
        self.page.locator("#planSteps [data-plan-step][value='S02']").uncheck()
        self.page.locator("#planSteps [data-plan-step][value='S05']").uncheck()
        self.page.locator("#researchForm button[type='submit']").click()
        expect(self.page.locator("#researchResult")).to_contain_text("S02", timeout=8_000)
        expect(self.page.locator("#researchResult .step-status.skipped")).to_have_count(6, timeout=8_000)

    def test_browser_ai01_material_scope_can_be_edited_before_submit(self) -> None:
        first = self._write_text_fixture(
            "ai01-material-one.txt",
            "标题：AI-01 first material\n正文：AI01_MATERIAL_SCOPE_TOKEN first passage.",
        )
        second = self._write_text_fixture(
            "ai01-material-two.txt",
            "标题：AI-01 second material\n正文：AI01_MATERIAL_SCOPE_TOKEN second passage.",
        )
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#files").set_input_files([first, second])
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("导入 2 篇", timeout=8_000)

        question = "AI01_MATERIAL_SCOPE_TOKEN"
        self.page.locator("#question").fill(question)
        self.page.locator("#previewPlan").click()
        expect(self.page.locator("#planMaterials [data-plan-material]")).to_have_count(2, timeout=8_000)
        self.page.locator("#planMaterials [data-plan-material]").nth(1).uncheck()
        with self.page.expect_request(lambda request: "/api/research" in request.url and request.method == "POST") as request_info:
            self.page.locator("#researchForm button[type='submit']").click()
        payload = request_info.value.post_data_json
        self.assertEqual(len(payload["material_ids"]), 1)
        expect(self.page.locator("#researchResult .citation")).to_have_count(1, timeout=8_000)

    def test_browser_case_isolation_for_documents_search_and_research(self) -> None:
        self._create_case("案件甲")
        self._import_private_case_material(
            "case-a.txt", "案件甲资料",
            "当事人：ALPHA_NAME；金额：人民币100000元；ALPHA_ONLY_TOKEN 与合同依据。",
        )
        self._create_case("案件乙")
        self._import_private_case_material(
            "case-b.txt", "案件乙资料",
            "当事人：BETA_NAME；金额：人民币900000元；BETA_ONLY_TOKEN 与付款依据。",
        )

        expect(self.page.locator("#documents")).to_contain_text("案件乙资料")
        self.assertNotIn("案件甲资料", self.page.locator("#documents").inner_text())
        self._search_browser_text("BETA_ONLY_TOKEN", "案件乙资料")
        self._search_browser_text("ALPHA_ONLY_TOKEN", "未找到可靠命中")
        self._search_browser_text("BETA_NAME", "BETA_NAME")
        self._search_browser_text("ALPHA_NAME", "未找到可靠命中")
        self._search_browser_text("900000元", "900000元")
        self._search_browser_text("100000元", "未找到可靠命中")

        self.page.locator("#caseSelect").select_option(label="案件甲")
        expect(self.page.locator("#documents")).to_contain_text("案件甲资料", timeout=8_000)
        self.assertNotIn("案件乙资料", self.page.locator("#documents").inner_text())
        self._search_browser_text("ALPHA_ONLY_TOKEN", "案件甲资料")
        self._search_browser_text("BETA_ONLY_TOKEN", "未找到可靠命中")
        self._search_browser_text("ALPHA_NAME", "ALPHA_NAME")
        self._search_browser_text("BETA_NAME", "未找到可靠命中")
        self._search_browser_text("100000元", "100000元")
        self._search_browser_text("900000元", "未找到可靠命中")

        question_a = "根据案件甲资料中ALPHA_NAME和100000元分析合同履行依据和证据。"
        self._run_browser_research(question_a)
        self.page.locator("#caseSelect").select_option(label="案件乙")
        expect(self.page.locator("#history")).not_to_contain_text(question_a, timeout=8_000)
        question_b = "根据案件乙资料中BETA_NAME和900000元分析付款履行依据和证据。"
        self._run_browser_research(question_b)
        self.assertNotIn(question_a, self.page.locator("#history").inner_text())

        self.page.locator("#caseSelect").select_option(label="案件甲")
        expect(self.page.locator("#history")).to_contain_text(question_a, timeout=8_000)
        self.assertNotIn(question_b, self.page.locator("#history").inner_text())
        self.page.locator("#history [data-task]").first.click()
        expect(self.page.locator("#researchResult")).to_contain_text("ALPHA_ONLY_TOKEN", timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("ALPHA_NAME")
        expect(self.page.locator("#researchResult")).to_contain_text("100000元")
        self.assertNotIn("BETA_ONLY_TOKEN", self.page.locator("#researchResult").inner_text())
        self.assertNotIn("BETA_NAME", self.page.locator("#researchResult").inner_text())
        self.assertNotIn("900000元", self.page.locator("#researchResult").inner_text())
        with self.page.expect_download(timeout=8_000) as download_info:
            self.page.locator("#researchResult .button-link").click()
        download = download_info.value
        downloaded_path = download.path()
        self.assertIsNotNone(downloaded_path)
        with zipfile.ZipFile(downloaded_path) as archive:
            document_xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("ALPHA_ONLY_TOKEN", document_xml)
        self.assertIn("ALPHA_NAME", document_xml)
        self.assertIn("100000元", document_xml)
        self.assertNotIn("BETA_ONLY_TOKEN", document_xml)
        self.assertNotIn("BETA_NAME", document_xml)
        self.assertNotIn("900000元", document_xml)

    def test_browser_external_manifest_is_case_scoped(self) -> None:
        self._create_case("案件甲")
        self._import_private_case_material(
            "external-a.txt", "甲案外发资料",
            "当事人：ALPHA_EXTERNAL_NAME；金额：人民币100000元；ALPHA_EXTERNAL_BROWSER_ONLY。",
        )
        self._create_case("案件乙")
        self._import_private_case_material(
            "external-b.txt", "乙案外发资料",
            "当事人：BETA_EXTERNAL_NAME；金额：人民币900000元；BETA_EXTERNAL_BROWSER_ONLY。",
        )
        self.page.locator("#caseSelect").select_option(label="案件甲")
        self.page.locator("#question").fill("ALPHA_EXTERNAL_BROWSER_ONLY")
        self.page.locator("#externalAllowed").check()
        with self.page.expect_response(lambda response: "/api/research/preview" in response.url and response.request.method == "POST"):
            self.page.locator("#previewExternal").click()
        manifest = self.page.locator("#externalManifest")
        expect(manifest).to_contain_text("本次拟发送 1 条材料", timeout=8_000)
        expect(manifest).to_contain_text("甲案外发资料")
        expect(manifest).to_contain_text("ALPHA_EXTERNAL_BROWSER_ONLY")
        expect(manifest).to_contain_text("100000元")
        self.assertNotIn("乙案外发资料", manifest.inner_text())
        self.assertNotIn("BETA_EXTERNAL_BROWSER_ONLY", manifest.inner_text())
        self.assertNotIn("900000元", manifest.inner_text())
        expect(self.page.locator("#confirmWrap")).to_be_visible()
        self.page.locator("#externalConfirmed").check()
        self.page.locator("#caseSelect").select_option(label="案件乙")
        expect(manifest).to_be_hidden()

    def test_browser_backup_download_and_restore_keeps_private_task_and_citations(self) -> None:
        self._create_case("备份案件")
        case_id = self.page.locator("#caseSelect").input_value()
        public_material = self._write_text_fixture(
            "backup-public.txt", "标题：公开备份资料\n正文：BACKUP_PUBLIC_TOKEN。",
        )
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#files").set_input_files(public_material)
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("导入 1 篇", timeout=8_000)
        self._import_private_case_material(
            "backup-private.txt", "私人备份资料",
            "BACKUP_PRIVATE_TOKEN 与金额100000元。",
        )
        question = "根据备份案件材料分析BACKUP_PRIVATE_TOKEN和证据。"
        self._run_browser_research(question)

        self.page.locator("#backupPrivate").uncheck()
        with self.page.expect_download(timeout=8_000) as public_download_info:
            self.page.locator("#downloadBackup").click()
        public_download = public_download_info.value
        public_path = public_download.path()
        self.assertIsNotNone(public_path)
        public_backup = json.loads(Path(public_path).read_text(encoding="utf-8"))
        self.assertFalse(public_backup["contains_secrets"])
        self.assertTrue(all(item["visibility"] == "public" for item in public_backup["documents"]))
        self.assertNotIn("私人备份资料", {item["title"] for item in public_backup["documents"]})

        self.page.locator("#backupPrivate").check()
        with self.page.expect_download(timeout=8_000) as private_download_info:
            self.page.locator("#downloadBackup").click()
        private_download = private_download_info.value
        private_path = private_download.path()
        self.assertIsNotNone(private_path)
        private_backup = json.loads(Path(private_path).read_text(encoding="utf-8"))
        self.assertIn("私人备份资料", {item["title"] for item in private_backup["documents"]})
        self.assertTrue(any(item["question"] == question for item in private_backup["tasks"]))

        restore_backend = LocalServer(
            ("127.0.0.1", 0), ApiHandler,
            db_path=Path(self.temp.name) / "restore-browser.sqlite",
        )
        restore_thread = threading.Thread(target=restore_backend.serve_forever, daemon=True)
        restore_thread.start()
        restore_page = self.browser.new_page(viewport={"width": 1440, "height": 2200})
        try:
            target_backend = f"http://127.0.0.1:{restore_backend.server_port}"
            restore_url = f"http://127.0.0.1:{self.static.server_port}/classic.html?backend={quote(target_backend, safe='')}"
            restore_page.goto(restore_url, wait_until="networkidle")
            expect(restore_page.locator("#status")).to_have_text("后端已连接", timeout=8_000)
            restore_page.evaluate(
                """async ({backend, id, name}) => {
                    const response = await fetch(backend + '/api/cases', {
                        method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({id, name}),
                    });
                    return await response.json();
                }""",
                {"backend": target_backend, "id": case_id, "name": "备份案件"},
            )
            restore_page.reload(wait_until="networkidle")
            expect(restore_page.locator("#caseSelect")).to_contain_text("备份案件", timeout=8_000)
            restore_page.locator("#caseSelect").select_option(value=case_id)
            restore_page.locator("#backupPrivate").check()
            restore_page.locator("#restoreFile").set_input_files(str(private_path))
            restore_page.locator("#restoreBackup").click()
            expect(restore_page.locator("#backupResult")).to_contain_text("恢复完成", timeout=8_000)
            expect(restore_page.locator("#documents")).to_contain_text("私人备份资料", timeout=8_000)
            expect(restore_page.locator("#history")).to_contain_text(question, timeout=8_000)
            restore_page.locator("#history [data-task]").first.click()
            expect(restore_page.locator("#researchResult")).to_contain_text("BACKUP_PRIVATE_TOKEN", timeout=8_000)
            expect(restore_page.locator("#researchResult")).to_contain_text("引用与原文回查")
        finally:
            restore_page.close()
            restore_backend.shutdown()
            restore_backend.server_close()
            restore_thread.join(timeout=2)

    def test_browser_provider_backup_template_excludes_api_key(self) -> None:
        model_server = self._start_model_server("配置模板连接成功")
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()
        self.page.locator("#providerName").fill("模板供应商")
        self.page.locator("#providerUrl").fill(self._model_base_url(model_server))
        self.page.locator("#providerModel").fill("template-model")
        self.page.locator("#providerKey").fill("template-secret-key")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
            self.page.locator("#providerForm button[type='submit']").click()
        expect(self.page.locator("#providerResult")).to_have_text("连接测试成功", timeout=8_000)

        with self.page.expect_download(timeout=8_000) as download_info:
            self.page.locator("#downloadBackup").click()
        download_path = download_info.value.path()
        self.assertIsNotNone(download_path)
        backup = json.loads(Path(download_path).read_text(encoding="utf-8"))
        self.assertFalse(backup["contains_secrets"])
        self.assertIn("provider_configs", backup)
        configs = [item for item in backup["provider_configs"] if item["name"] == "模板供应商"]
        self.assertEqual(len(configs), 1)
        config = configs[0]
        self.assertEqual(config["model"], "template-model")
        self.assertEqual(config["base_url"], self._model_base_url(model_server))
        self.assertTrue(config["api_key_required"])
        self.assertTrue(config["key_ref"].startswith("memory:"))
        serialized = json.dumps(backup, ensure_ascii=False)
        self.assertNotIn("template-secret-key", serialized)
        self.assertNotIn("api_key", config)

    def test_browser_external_model_success_requires_confirmation_and_uses_manifest(self) -> None:
        model_server = self._start_model_server("外部模型成功答复：已基于确认材料形成研究意见。")
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()
        self.page.locator("#providerName").fill("浏览器成功供应商")
        self.page.locator("#providerUrl").fill(self._model_base_url(model_server))
        self.page.locator("#providerModel").fill("browser-model")
        self.page.locator("#providerKey").fill("browser-success-key")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
            self.page.locator("#providerForm button[type='submit']").click()
        expect(self.page.locator("#providerResult")).to_have_text("连接测试成功", timeout=8_000)
        self.assertEqual(len(model_server.received), 1)
        self._create_case("成功案件")
        self._import_private_case_material(
            "external-success.txt", "成功外发资料",
            "SUCCESS_EXTERNAL_TOKEN 与金额100000元的事实依据。",
        )
        question = "根据SUCCESS_EXTERNAL_TOKEN分析事实依据，形成研究意见。"
        self.page.locator("#question").fill(question)
        self.page.locator("#externalAllowed").check()
        with self.page.expect_response(lambda response: "/api/research/preview" in response.url and response.request.method == "POST"):
            self.page.locator("#previewExternal").click()
        expect(self.page.locator("#externalManifest")).to_contain_text("本次拟发送 1 条材料", timeout=8_000)
        expect(self.page.locator("#externalManifest")).to_contain_text("成功外发资料")
        expect(self.page.locator("#externalManifest")).to_contain_text("SUCCESS_EXTERNAL_TOKEN")
        expect(self.page.locator("#confirmWrap")).to_be_visible()
        expect(self.page.locator("#confirmWrap")).to_contain_text("接收方、用途和拟发送材料范围")
        self.page.once("dialog", lambda dialog: dialog.accept())
        self.page.locator("#researchForm button[type='submit']").click()
        self.assertEqual(len(model_server.received), 1)
        self.page.locator("#externalConfirmed").check()
        with self.page.expect_request(lambda request: "/api/research" in request.url and request.method == "POST") as request_info:
            self.page.locator("#researchForm button[type='submit']").click()
        payload = request_info.value.post_data_json
        self.assertTrue(payload["external_allowed"])
        self.assertTrue(payload["external_confirmed"])
        self.assertTrue(payload["external_material_ids"])
        expect(self.page.locator("#researchResult")).to_contain_text("外部模型成功答复", timeout=12_000)
        expect(self.page.locator("#researchResult")).to_contain_text("成功外发资料")
        expect(self.page.locator("#researchResult")).to_contain_text("SUCCESS_EXTERNAL_TOKEN")
        expect(self.page.locator("#researchResult")).to_contain_text("外发材料清单")
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        self.assertEqual(len(model_server.received), 2)
        model_request = model_server.received[-1]
        self.assertEqual(model_request["path"], "/v1/chat/completions")
        self.assertEqual(model_request["headers"].get("Authorization"), "Bearer browser-success-key")
        self.assertEqual(model_request["payload"]["model"], "browser-model")
        user_message = model_request["payload"]["messages"][-1]["content"]
        self.assertIn("SUCCESS_EXTERNAL_TOKEN", user_message)
        self.assertIn(question, user_message)

    def test_browser_ai05_unsupported_external_fact_is_blocked_with_evidence_status(self) -> None:
        model_server = self._start_model_server("The amount is 999999 yuan.")
        self.backend.provider = ModelProvider(
            base_url=self._model_base_url(model_server), model="guard-model",
            api_key="guard-key", name="guard-provider",
        )
        material = self._write_text_fixture(
            "grounded-amount.txt", "The source records 100000 yuan."
        )
        self.page.locator("#files").set_input_files(material)
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("1", timeout=8_000)

        self.page.locator("#question").fill("100000 yuan")
        self.page.locator("#externalAllowed").check()
        self.page.locator("#previewExternal").click()
        expect(self.page.locator("#externalManifest")).to_contain_text("100000 yuan", timeout=8_000)
        self.page.locator("#externalConfirmed").check()
        self.page.locator("#researchForm button[type='submit']").click()
        expect(self.page.locator("#researchResult")).to_contain_text("Unable to verify", timeout=12_000)
        expect(self.page.locator("#researchResult")).to_contain_text("guard_status blocked")
        expect(self.page.locator("#researchResult")).to_contain_text("citation_status pending")
        expect(self.page.locator("#history")).to_contain_text("blocked", timeout=8_000)

    def test_browser_external_model_failure_preserves_blocked_task_and_citations(self) -> None:
        failing_provider = BrowserFailingProvider()
        self.backend.provider = failing_provider
        material = self._write_text_fixture(
            "external-failure-material.txt",
            "标题：失败测试材料\n来源：浏览器失败测试\n正文：FAIL_EXTERNAL_BROWSER_TOKEN 的事实依据来自现场记录。",
        )
        self.page.locator("#files").set_input_files(material)
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("导入 1 篇", timeout=8_000)

        question = "根据FAIL_EXTERNAL_BROWSER_TOKEN分析材料证据，形成研究意见。"
        self.page.locator("#question").fill(question)
        self.page.locator("#externalAllowed").check()
        self.page.locator("#previewExternal").click()
        expect(self.page.locator("#externalManifest")).to_contain_text("FAIL_EXTERNAL_BROWSER_TOKEN", timeout=8_000)
        self.page.locator("#externalConfirmed").check()
        with self.page.expect_response(lambda response: "/api/research" in response.url and response.request.method == "POST") as response_info:
            self.page.locator("#researchForm button[type='submit']").click()
        response = response_info.value
        self.assertEqual(response.status, 503)
        expect(self.page.locator("#researchResult")).to_contain_text("外部模型服务返回 429", timeout=8_000)
        self.assertEqual(failing_provider.calls, 1)

        self.page.reload(wait_until="networkidle")
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        expect(self.page.locator("#history")).to_contain_text("blocked", timeout=8_000)
        self.page.locator("#history [data-task]").first.click()
        expect(self.page.locator("#researchResult")).to_contain_text("blocked", timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("S00", timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("S07 成稿", timeout=8_000)
        steps = self.page.locator("#researchResult .step-list li")
        expect(steps.nth(0).locator(".step-status")).to_have_text("completed")
        expect(steps.nth(1).locator(".step-status")).to_have_text("completed")
        expect(steps.nth(7).locator(".step-status")).to_have_text("blocked")
        expect(steps.nth(8).locator(".step-status")).to_have_text("completed")
        expect(self.page.locator("#researchResult")).to_contain_text("FAIL_EXTERNAL_BROWSER_TOKEN", timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("引用与原文回查", timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("外发材料清单", timeout=8_000)
        self.assertEqual(failing_provider.calls, 1)

    def test_browser_ai06_response_format_error_preserves_blocked_task_and_citations(self) -> None:
        model_server = self._start_model_server(
            "",
            response_payload={"choices": [{"message": "not-an-object"}]},
        )
        self.backend.provider = ModelProvider(
            base_url=self._model_base_url(model_server), model="format-model",
            api_key="format-key", name="format-provider",
        )
        material = self._write_text_fixture(
            "external-format-material.txt", "AI06_FORMAT_BROWSER_TOKEN source evidence"
        )
        self.page.locator("#files").set_input_files(material)
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("1", timeout=8_000)

        question = "AI06_FORMAT_BROWSER_TOKEN"
        self.page.locator("#question").fill(question)
        self.page.locator("#externalAllowed").check()
        self.page.locator("#previewExternal").click()
        expect(self.page.locator("#externalManifest")).to_contain_text(question, timeout=8_000)
        self.page.locator("#externalConfirmed").check()
        with self.page.expect_response(lambda response: "/api/research" in response.url and response.request.method == "POST") as response_info:
            self.page.locator("#researchForm button[type='submit']").click()
        self.assertEqual(response_info.value.status, 503)
        expect(self.page.locator("#researchResult")).to_contain_text("外部模型服务返回了无法识别的结果", timeout=8_000)
        self.assertEqual(len(model_server.received), 1)

        self.page.reload(wait_until="networkidle")
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        expect(self.page.locator("#history")).to_contain_text("blocked", timeout=8_000)
        self.page.locator("#history [data-task]").first.click()
        expect(self.page.locator("#researchResult")).to_contain_text(question, timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("blocked", timeout=8_000)
        expect(self.page.locator("#researchResult .citation")).to_have_count(1)
        steps = self.page.locator("#researchResult .step-list li")
        expect(steps.nth(0).locator(".step-status")).to_have_text("completed")
        expect(steps.nth(1).locator(".step-status")).to_have_text("completed")
        expect(steps.nth(7).locator(".step-status")).to_have_text("blocked")

    def test_browser_external_model_timeout_marks_blocked_task(self) -> None:
        model_server = self._start_model_server(
            "不会到达浏览器的超时响应", delay_seconds=0.35,
        )
        provider = ModelProvider(
            base_url=self._model_base_url(model_server),
            model="timeout-model",
            api_key="timeout-key",
            name="浏览器超时供应商",
        )
        provider.timeout = 0.05
        self.backend.provider = provider
        material = self._write_text_fixture(
            "external-timeout-material.txt",
            "标题：超时测试材料\n来源：浏览器超时测试\n正文：TIMEOUT_EXTERNAL_BROWSER_TOKEN 的事实依据。",
        )
        self.page.locator("#files").set_input_files(material)
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_contain_text("导入 1 篇", timeout=8_000)

        question = "根据TIMEOUT_EXTERNAL_BROWSER_TOKEN分析材料，形成研究意见。"
        self.page.locator("#question").fill(question)
        self.page.locator("#externalAllowed").check()
        with self.page.expect_response(lambda response: "/api/research/preview" in response.url and response.request.method == "POST"):
            self.page.locator("#previewExternal").click()
        self.page.locator("#externalConfirmed").check()
        with self.page.expect_response(lambda response: "/api/research" in response.url and response.request.method == "POST") as response_info:
            self.page.locator("#researchForm button[type='submit']").click()
        response = response_info.value
        self.assertEqual(response.status, 503)
        expect(self.page.locator("#researchResult")).to_contain_text("外部模型服务请求超时", timeout=8_000)
        expect(self.page.locator("#auditLog")).to_contain_text("失败", timeout=8_000)
        expect(self.page.locator("#auditLog")).to_contain_text("外部模型服务请求超时")
        expect(self.page.locator("#auditLog")).to_contain_text("材料 1 条")
        self.assertEqual(len(model_server.received), 1)

        self.page.reload(wait_until="networkidle")
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        expect(self.page.locator("#history")).to_contain_text("blocked", timeout=8_000)
        self.page.locator("#history [data-task]").first.click()
        expect(self.page.locator("#researchResult")).to_contain_text("blocked", timeout=8_000)
        expect(self.page.locator("#researchResult")).to_contain_text("外部模型服务不可用", timeout=8_000)
        steps = self.page.locator("#researchResult .step-list li")
        expect(steps.nth(7).locator(".step-status")).to_have_text("blocked")
        expect(self.page.locator("#researchResult")).to_contain_text("TIMEOUT_EXTERNAL_BROWSER_TOKEN", timeout=8_000)

    def test_browser_multiple_provider_switch_and_metadata_persistence(self) -> None:
        provider_a = self._start_model_server("供应商A连接测试成功")
        provider_b = self._start_model_server("供应商B连接测试成功")
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()

        self.page.locator("#providerName").fill("供应商A")
        self.page.locator("#providerUrl").fill(self._model_base_url(provider_a))
        self.page.locator("#providerModel").fill("model-a")
        self.page.locator("#providerKey").fill("provider-a-key")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
            self.page.locator("#providerForm button[type='submit']").click()
        expect(self.page.locator("#providerResult")).to_have_text("连接测试成功", timeout=8_000)

        self.page.locator("#providerSelect").select_option(value="")
        self.page.locator("#providerName").fill("供应商B")
        self.page.locator("#providerUrl").fill(self._model_base_url(provider_b))
        self.page.locator("#providerModel").fill("model-b")
        self.page.locator("#providerKey").fill("provider-b-key")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
            self.page.locator("#providerForm button[type='submit']").click()
        expect(self.page.locator("#providerResult")).to_have_text("连接测试成功", timeout=8_000)
        expect(self.page.locator("#statusDetail")).to_contain_text("模型：model-b")
        expect(self.page.locator("#providerSelect option")).to_have_count(3)
        self.assertEqual(len(provider_a.received), 1)
        self.assertEqual(len(provider_b.received), 1)

        # A fresh page reload reads the two non-secret profiles from SQLite.
        self.page.reload(wait_until="networkidle")
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()
        expect(self.page.locator("#providerSelect option")).to_have_count(3, timeout=8_000)
        expect(self.page.locator("#providerSelect")).to_contain_text("供应商A")
        expect(self.page.locator("#providerSelect")).to_contain_text("供应商B")
        expect(self.page.locator("#providerModel")).to_have_value("model-b")
        provider_payload = self.page.evaluate(
            """async backend => await (await fetch(backend + '/api/providers')).json()""",
            self.backend_url,
        )
        self.assertTrue(all(item["key_ref"].startswith("memory:") for item in provider_payload["providers"]))
        self.assertNotIn("provider-a-key", json.dumps(provider_payload, ensure_ascii=False))
        self.assertNotIn("provider-b-key", json.dumps(provider_payload, ensure_ascii=False))

        self.page.locator("#providerSelect").select_option(label="供应商A · model-a")
        self.page.locator("#switchProvider").click()
        expect(self.page.locator("#statusDetail")).to_contain_text("模型：model-a", timeout=8_000)
        answer_a = self.page.evaluate(
            """async backend => await (await fetch(backend + '/api/chat', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({messages: [{role: 'user', content: '切换到 A'}]})
            })).json()""",
            self.backend_url,
        )
        self.assertEqual(answer_a["answer"], "供应商A连接测试成功")
        self.assertEqual(len(provider_a.received), 2)
        self.page.locator("#providerSelect").select_option(label="供应商B · model-b")
        self.page.locator("#switchProvider").click()
        expect(self.page.locator("#statusDetail")).to_contain_text("模型：model-b", timeout=8_000)
        answer_b = self.page.evaluate(
            """async backend => await (await fetch(backend + '/api/chat', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({messages: [{role: 'user', content: '切换到 B'}]})
            })).json()""",
            self.backend_url,
        )
        self.assertEqual(answer_b["answer"], "供应商B连接测试成功")
        self.assertEqual(len(provider_b.received), 2)

        # Starting a second backend on the same database confirms metadata
        # survives a process restart while the API keys remain unavailable.
        persisted_backend = LocalServer(
            ("127.0.0.1", 0), ApiHandler,
            db_path=Path(self.temp.name) / "browser.sqlite",
        )
        persisted_thread = threading.Thread(target=persisted_backend.serve_forever, daemon=True)
        persisted_thread.start()
        persisted_page = self.browser.new_page(viewport={"width": 1440, "height": 2200})
        try:
            persisted_url = f"http://127.0.0.1:{self.static.server_port}/classic.html?backend={quote(f'http://127.0.0.1:{persisted_backend.server_port}', safe='')}"
            persisted_page.goto(persisted_url, wait_until="networkidle")
            expect(persisted_page.locator("#status")).to_have_text("后端已连接", timeout=8_000)
            persisted_page.locator("details.advanced-tools").first.locator("summary").first.click()
            persisted_page.locator("details.settings summary").click()
            expect(persisted_page.locator("#providerSelect option")).to_have_count(3, timeout=8_000)
            expect(persisted_page.locator("#providerSelect")).to_contain_text("供应商A")
            expect(persisted_page.locator("#providerSelect")).to_contain_text("供应商B")
            expect(persisted_page.locator("#providerModel")).to_have_value("model-b")
            database_bytes = b"".join(path.read_bytes() for path in Path(self.temp.name).glob("browser.sqlite*"))
            self.assertNotIn("provider-a-key".encode("utf-8"), database_bytes)
            self.assertNotIn("provider-b-key".encode("utf-8"), database_bytes)
        finally:
            persisted_page.close()
            persisted_backend.shutdown()
            persisted_backend.server_close()
            persisted_thread.join(timeout=2)

    def test_browser_provider_configuration_and_connection_test(self) -> None:
        model_server = self._start_model_server("连接测试成功")
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()
        self.page.locator("#providerName").fill("浏览器供应商")
        self.page.locator("#providerUrl").fill(self._model_base_url(model_server))
        self.page.locator("#providerModel").fill("browser-model")
        self.page.locator("#providerKey").fill("browser-secret-key")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
            self.page.locator("#providerForm button[type='submit']").click()
        expect(self.page.locator("#providerResult")).to_have_text("连接测试成功", timeout=8_000)
        expect(self.page.locator("#status")).to_have_text("后端已连接", timeout=8_000)
        expect(self.page.locator("#statusDetail")).to_contain_text("模型：browser-model")
        self.assertEqual(len(model_server.received), 1)
        self.assertEqual(model_server.received[0]["path"], "/v1/chat/completions")
        self.assertEqual(model_server.received[0]["headers"].get("Authorization"), "Bearer browser-secret-key")
        self.assertEqual(model_server.received[0]["payload"]["model"], "browser-model")
        database_bytes = b"".join(path.read_bytes() for path in Path(self.temp.name).glob("browser.sqlite*"))
        self.assertNotIn("browser-secret-key".encode("utf-8"), database_bytes)

    def test_browser_provider_key_can_be_cleared(self) -> None:
        model_server = self._start_model_server("clear key connection")
        connection_text = "".join(chr(code) for code in (0x8fde, 0x63a5, 0x6d4b, 0x8bd5, 0x6210, 0x529f))
        cleared_text = "".join(chr(code) for code in (0x5bc6, 0x94a5, 0x5df2, 0x6e05, 0x9664))
        unconfigured_text = "".join(chr(code) for code in (0x5916, 0x90e8, 0x6a21, 0x578b, 0x672a, 0x914d, 0x7f6e))
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()
        self.page.locator("#providerName").fill("clear-key-browser-provider")
        self.page.locator("#providerUrl").fill(self._model_base_url(model_server))
        self.page.locator("#providerModel").fill("clear-key-model")
        self.page.locator("#providerKey").fill("clear-key-browser-secret")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
            self.page.locator("#providerForm button[type='submit']").click()
        expect(self.page.locator("#providerResult")).to_have_text(connection_text, timeout=8_000)
        self.page.once("dialog", lambda dialog: dialog.accept())
        with self.page.expect_response(lambda response: "/api/provider/clear-key" in response.url and response.request.method == "POST"):
            self.page.locator("#clearProviderKey").click()
        expect(self.page.locator("#providerResult")).to_contain_text(cleared_text, timeout=8_000)
        expect(self.page.locator("#providerKey")).to_have_value("")
        expect(self.page.locator("#statusDetail")).to_have_text(unconfigured_text, timeout=8_000)
        providers = self.page.evaluate(
            """async backend => await (await fetch(backend + '/api/providers')).json()""",
            self.backend_url,
        )
        config = next(item for item in providers["providers"] if item["name"] == "clear-key-browser-provider")
        self.assertEqual(config["key_ref"], "")
        self.assertEqual(len(model_server.received), 1)

    def test_browser_restart_requires_key_reentry_before_model_call(self) -> None:
        model_server = self._start_model_server("重启后密钥恢复成功")
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()
        self.page.locator("#providerName").fill("重启测试供应商")
        self.page.locator("#providerUrl").fill(self._model_base_url(model_server))
        self.page.locator("#providerModel").fill("restart-model")
        self.page.locator("#providerKey").fill("restart-secret-key")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
            self.page.locator("#providerForm button[type='submit']").click()
        expect(self.page.locator("#providerResult")).to_have_text("连接测试成功", timeout=8_000)
        self.assertEqual(len(model_server.received), 1)

        persisted_backend = LocalServer(
            ("127.0.0.1", 0), ApiHandler,
            db_path=Path(self.temp.name) / "browser.sqlite",
        )
        persisted_thread = threading.Thread(target=persisted_backend.serve_forever, daemon=True)
        persisted_thread.start()
        persisted_page = self.browser.new_page(viewport={"width": 1440, "height": 2200})
        try:
            persisted_url = f"http://127.0.0.1:{self.static.server_port}/classic.html?backend={quote(f'http://127.0.0.1:{persisted_backend.server_port}', safe='')}"
            persisted_page.goto(persisted_url, wait_until="networkidle")
            expect(persisted_page.locator("#status")).to_have_text("后端已连接", timeout=8_000)
            expect(persisted_page.locator("#statusDetail")).to_have_text("外部模型未配置", timeout=8_000)
            persisted_page.locator("details.advanced-tools").first.locator("summary").first.click()
            persisted_page.locator("details.settings summary").click()
            expect(persisted_page.locator("#providerSelect")).to_contain_text("重启测试供应商")
            expect(persisted_page.locator("#providerModel")).to_have_value("restart-model")
            expect(persisted_page.locator("#providerKey")).to_have_value("")

            persisted_page.locator("#providerKey").fill("restart-secret-key")
            with persisted_page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST"):
                persisted_page.locator("#providerForm button[type='submit']").click()
            expect(persisted_page.locator("#providerResult")).to_have_text("连接测试成功", timeout=8_000)
            expect(persisted_page.locator("#statusDetail")).to_contain_text("模型：restart-model")
            self.assertEqual(len(model_server.received), 2)

            answer = persisted_page.evaluate(
                """async backend => await (await fetch(backend + '/api/chat', {
                    method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({messages: [{role: 'user', content: '重启后重新输入密钥'}]})
                })).json()""",
                f"http://127.0.0.1:{persisted_backend.server_port}",
            )
            self.assertEqual(answer["answer"], "重启后密钥恢复成功")
            self.assertEqual(len(model_server.received), 3)
            database_bytes = b"".join(path.read_bytes() for path in Path(self.temp.name).glob("browser.sqlite*"))
            self.assertNotIn("restart-secret-key".encode("utf-8"), database_bytes)
        finally:
            persisted_page.close()
            persisted_backend.shutdown()
            persisted_backend.server_close()
            persisted_thread.join(timeout=2)

    def test_browser_provider_error_classification_is_visible(self) -> None:
        cases = (
            ("密钥错误", 401, "invalid_api_key", "外部模型服务密钥错误"),
            ("模型不存在", 404, "model_not_found", "外部模型服务模型不存在"),
            ("额度不足", 429, "insufficient_quota", "外部模型服务额度不足或请求过频"),
            ("地址错误", 404, "invalid_endpoint", "外部模型服务地址错误"),
        )
        self.page.locator("details.advanced-tools").first.locator("summary").first.click()
        self.page.locator("details.settings summary").click()
        for name, status_code, error_code, expected in cases:
            model_server = self._start_model_server(
                "不会作为模型回答展示", status_code=status_code,
                error_code=error_code, error_message=f"模拟 {name}",
            )
            self.page.locator("#providerSelect").select_option(value="")
            self.page.locator("#providerName").fill(f"错误分类{name}")
            self.page.locator("#providerUrl").fill(self._model_base_url(model_server))
            self.page.locator("#providerModel").fill("error-model")
            self.page.locator("#providerKey").fill("error-classification-key")
            with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST") as response_info:
                self.page.locator("#providerForm button[type='submit']").click()
            self.assertEqual(response_info.value.status, 503)
            expect(self.page.locator("#providerResult")).to_contain_text(expected, timeout=8_000)
            self.assertNotIn("不会作为模型回答展示", self.page.locator("#providerResult").inner_text())
            self.assertEqual(len(model_server.received), 1)

        network_server = self._start_model_server("不会作为模型回答展示")
        network_url = self._model_base_url(network_server)
        network_server.shutdown()
        network_server.server_close()
        self.page.locator("#providerSelect").select_option(value="")
        self.page.locator("#providerName").fill("错误分类网络失败")
        self.page.locator("#providerUrl").fill(network_url)
        self.page.locator("#providerModel").fill("error-model")
        self.page.locator("#providerKey").fill("error-classification-key")
        with self.page.expect_response(lambda response: "/api/provider/test" in response.url and response.request.method == "POST") as response_info:
            self.page.locator("#providerForm button[type='submit']").click()
        self.assertEqual(response_info.value.status, 503)
        expect(self.page.locator("#providerResult")).to_contain_text("外部模型服务网络连接失败", timeout=8_000)
        self.assertNotIn("不会作为模型回答展示", self.page.locator("#providerResult").inner_text())

    def test_browser_external_audit_log_records_metadata_without_prompt_or_body(self) -> None:
        model_server = self._start_model_server("审计测试成功答复")
        self.backend.provider = ModelProvider(
            base_url=self._model_base_url(model_server), model="audit-model",
            api_key="audit-secret-key", name="浏览器审计供应商",
        )
        self._create_case("审计案件")
        self._import_private_case_material(
            "audit-material.txt", "审计外发材料",
            "AUDIT_PRIVATE_BODY_TOKEN 与金额200000元的事实依据。",
        )
        question = "请基于AUDIT_PRIVATE_BODY_TOKEN分析本案外发材料并形成研究意见。"
        self.page.locator("#question").fill(question)
        self.page.locator("#externalAllowed").check()
        with self.page.expect_response(lambda response: "/api/research/preview" in response.url and response.request.method == "POST"):
            self.page.locator("#previewExternal").click()
        self.page.locator("#externalConfirmed").check()
        with self.page.expect_response(lambda response: "/api/research" in response.url and response.request.method == "POST") as response_info:
            self.page.locator("#researchForm button[type='submit']").click()
        self.assertEqual(response_info.value.status, 200)
        audit = self.page.locator("#auditLog")
        expect(audit).to_contain_text("外部模型调用", timeout=8_000)
        expect(audit).to_contain_text("成功", timeout=8_000)
        expect(audit).to_contain_text("浏览器审计供应商", timeout=8_000)
        expect(audit).to_contain_text("audit-model", timeout=8_000)
        expect(audit).to_contain_text("材料 1 条", timeout=8_000)
        self.assertNotIn("AUDIT_PRIVATE_BODY_TOKEN", audit.inner_text())
        self.assertNotIn("audit-secret-key", audit.inner_text())

        case_id = self.page.locator("#caseSelect").input_value()
        audit_payload = self.page.evaluate(
            """async ({backend, caseId}) => {
                const response = await fetch(`${backend}/api/audit?case_id=${encodeURIComponent(caseId)}`);
                return await response.json();
            }""",
            {"backend": self.backend_url, "caseId": case_id},
        )
        self.assertTrue(audit_payload["events"])
        event = audit_payload["events"][0]
        self.assertEqual(event["event_type"], "external_model_call")
        self.assertEqual(event["status"], "success")
        self.assertEqual(event["provider"], "浏览器审计供应商")
        self.assertEqual(event["model"], "audit-model")
        self.assertEqual(event["material_count"], 1)
        self.assertGreaterEqual(event["duration_ms"], 0)
        serialized_audit = json.dumps(audit_payload, ensure_ascii=False)
        self.assertNotIn("AUDIT_PRIVATE_BODY_TOKEN", serialized_audit)
        self.assertNotIn("audit-secret-key", serialized_audit)
        self.assertNotIn(question, serialized_audit)

    def test_browser_backup_integrity_rejects_tampered_file(self) -> None:
        material = self._write_text_fixture(
            "backup-integrity.txt", "title: backup integrity material\nbody: BACKUP_INTEGRITY_ORIGINAL",
        )
        self.page.locator("#visibility").select_option("public")
        self.page.locator("#files").set_input_files(material)
        self.page.locator("#importForm button[type='submit']").click()
        expect(self.page.locator("#importResult")).to_be_visible(timeout=8_000)

        with self.page.expect_download(timeout=8_000) as download_info:
            self.page.locator("#downloadBackup").click()
        backup_path = download_info.value.path()
        self.assertIsNotNone(backup_path)
        backup = json.loads(Path(backup_path).read_text(encoding="utf-8"))
        self.assertEqual(backup["integrity"]["algorithm"], "sha256")

        backup["documents"][0]["title"] = "tampered backup material"
        tampered_path = Path(self.temp.name) / "tampered-backup.json"
        tampered_path.write_text(json.dumps(backup, ensure_ascii=False), encoding="utf-8")
        self.page.locator("#restoreFile").set_input_files(str(tampered_path))
        self.page.locator("#restoreBackup").click()
        expect(self.page.locator("#backupResult")).to_be_visible(timeout=8_000)
        self.assertNotEqual(self.page.locator("#backupResult").inner_text().strip(), "")
        expect(self.page.locator("#documents")).to_contain_text("backup-integrity", timeout=8_000)
        self.assertNotIn("tampered backup material", self.page.locator("#documents").inner_text())

    def test_browser_his03_delete_session_and_material_version_with_impact_confirmation(self) -> None:
        self._create_case("HIS-03 browser case")
        self._import_private_case_material("his03.txt", "HIS-03 material", "HIS03_BROWSER_VERSION_ONE")
        self._import_private_case_material("his03.txt", "HIS-03 material", "HIS03_BROWSER_VERSION_TWO", expect_versioned=True)
        expect(self.page.locator("#documents [data-delete-version]")).to_have_count(2, timeout=8_000)
        expect(self.page.locator("#documents [data-delete-version][data-version='2']")).to_have_count(1)

        question = "Research HIS03_BROWSER_VERSION_TWO"
        self._run_browser_research(question)
        self.page.locator("#history [data-task]").first.click()
        expect(self.page.locator("#researchResult")).to_contain_text("HIS03_BROWSER_VERSION_TWO", timeout=8_000)

        version_dialog = []
        self.page.once("dialog", lambda dialog: (version_dialog.append(dialog.message), dialog.accept()))
        self.page.locator("#documents [data-delete-version][data-version='2']").click()
        self.assertIn("HIS-03 material", version_dialog[0])
        expect(self.page.locator("#documents [data-delete-version]")).to_have_count(1)
        expect(self.page.locator("#documents [data-delete-version]")).to_have_attribute("data-version", "1")

        version_dialog = []
        self.page.once("dialog", lambda dialog: (version_dialog.append(dialog.message), dialog.accept()))
        self.page.locator("#documents [data-delete-version]").click()
        self.assertIn("HIS-03 material", version_dialog[0])
        expect(self.page.locator("#documents")).to_contain_text("\u8fd8\u6ca1\u6709\u5df2\u5bfc\u5165\u8d44\u6599", timeout=8_000)

        self.page.locator("#history [data-task]").first.click()
        expect(self.page.locator("#researchResult")).to_contain_text("HIS03_BROWSER_VERSION_TWO", timeout=8_000)
        task_dialog = []
        self.page.once("dialog", lambda dialog: (task_dialog.append(dialog.message), dialog.dismiss()))
        self.page.locator("#history [data-delete-task]").first.click()
        self.assertIn(question, task_dialog[0])
        expect(self.page.locator("#history")).to_contain_text(question, timeout=8_000)
        task_dialog = []
        self.page.once("dialog", lambda dialog: (task_dialog.append(dialog.message), dialog.accept()))
        self.page.locator("#history [data-delete-task]").first.click()
        self.assertIn(question, task_dialog[0])
        expect(self.page.locator("#history")).to_contain_text("\u8fd8\u6ca1\u6709\u5386\u53f2\u4efb\u52a1", timeout=8_000)


if __name__ == "__main__":
    unittest.main()
