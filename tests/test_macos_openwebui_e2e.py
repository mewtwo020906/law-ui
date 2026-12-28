"""Real macOS Docker and Open WebUI Pipe acceptance.

This test is intentionally opt-in. It runs only on macOS when
``WORKBENCH_MACOS_OPENWEBUI_E2E=1`` is set, because it needs Docker Desktop,
an already configured Open WebUI container, a saved Pipe, and a real test
account. Credentials are read from environment variables and never written to
the evidence record.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

try:
    from playwright.sync_api import sync_playwright, expect
except ImportError:  # pragma: no cover - optional browser dependency
    sync_playwright = None
    expect = None


ROOT = Path(__file__).resolve().parents[1]
STARTER = ROOT / "platform" / "start_openwebui.command"
CHROME_PATHS = (
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)
CHROME_PATH = next((path for path in CHROME_PATHS if path.is_file()), None)


def _evidence_dir() -> Path:
    value = os.environ.get("WORKBENCH_MACOS_OPENWEBUI_EVIDENCE_DIR", "").strip()
    path = Path(value).expanduser() if value else ROOT / "records" / "macos-openwebui"
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def _container_exists(name: str) -> bool:
    docker = shutil.which("docker")
    if not docker:
        return False
    result = subprocess.run(
        [docker, "ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=10,
    )
    return result.returncode == 0 and name in result.stdout.split()


def _resolve_container(requested: str) -> str | None:
    candidates = [requested]
    if requested == "law-workbench-openwebui":
        candidates.extend(["workbench-openwebui", "open-webui"])
    return next((name for name in candidates if _container_exists(name)), None)


@unittest.skipUnless(
    sys.platform == "darwin"
    and sync_playwright is not None
    and os.environ.get("WORKBENCH_MACOS_OPENWEBUI_E2E") == "1",
    "set WORKBENCH_MACOS_OPENWEBUI_E2E=1 on macOS to run the real Docker/Pipe acceptance",
)
class MacOSOpenWebUIRealEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.email = os.environ.get("OPENWEBUI_EMAIL", "").strip()
        self.password = os.environ.get("OPENWEBUI_PASSWORD", "")
        if not self.email or not self.password:
            self.fail("请通过 OPENWEBUI_EMAIL 和 OPENWEBUI_PASSWORD 注入现场测试账号")
        self.base_url = os.environ.get("OPENWEBUI_URL", "http://127.0.0.1:3000").rstrip("/")
        self.case_label = os.environ.get("WORKBENCH_OPENWEBUI_CASE_LABEL", "页面联调甲案")
        self.prompt = os.environ.get("WORKBENCH_OPENWEBUI_PROMPT", "请只使用当前案件材料，列出来源。")
        requested_container = os.environ.get("WORKBENCH_OPENWEBUI_CONTAINER", "law-workbench-openwebui")
        self.container = _resolve_container(requested_container) or requested_container
        self.evidence_dir = _evidence_dir()
        self.evidence = {
            "platform": sys.platform,
            "container": self.container,
            "openwebui_url": self.base_url,
            "chrome_path": str(CHROME_PATH) if CHROME_PATH else None,
            "case_label": self.case_label,
            "pipe_visible": False,
            "case_option_visible": False,
            "case_selected": False,
            "stream_content_type": None,
            "citation_visible": False,
            "completed": False,
        }
        if CHROME_PATH is None:
            self.fail("未找到原生 Google Chrome")
        if not STARTER.is_file():
            self.fail(f"找不到 macOS 启动入口：{STARTER}")
        if not shutil.which("docker"):
            self.fail("未找到 Docker CLI，请先安装并启动 Docker Desktop")
        if not _container_exists(self.container):
            self.fail(f"未找到已配置的 Open WebUI 容器：{requested_container}")

    def _run_check(self) -> None:
        result = subprocess.run(
            [str(STARTER), "--check", "--no-browser"],
            cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=75,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
        payload = json.loads(result.stdout.splitlines()[0])
        self.assertTrue(payload["openwebui_health"])
        self.assertEqual(payload["container"], self.container)
        self.base_url = str(payload.get("openwebui") or self.base_url).rstrip("/")
        self.evidence["openwebui_url"] = self.base_url
        self.evidence["launcher_check"] = payload

    @staticmethod
    def _fill_first(page, selectors: list[str], value: str) -> bool:
        for selector in selectors:
            locator = page.locator(selector)
            if locator.count():
                locator.first.fill(value)
                return True
        return False

    def _login_if_needed(self, page) -> None:
        if page.locator("#chat-input").count():
            return
        filled_email = self._fill_first(page, [
            "input[type='email']", "input[name='email']", "input[autocomplete='email']",
        ], self.email)
        filled_password = self._fill_first(page, [
            "input[type='password']", "input[name='password']", "input[autocomplete='current-password']",
        ], self.password)
        self.assertTrue(filled_email and filled_password, "Open WebUI 登录表单控件未找到")
        login = page.get_by_role("button", name=re.compile("登录|Sign in|Log in", re.I))
        self.assertGreater(login.count(), 0, "Open WebUI 登录按钮未找到")
        login.first.click()
        page.wait_for_timeout(1500)
        page.locator("#chat-input").wait_for(timeout=15_000)

    def _select_model_and_case(self, page) -> None:
        model_button = page.locator("#model-selector-model-button")
        selected_model = model_button.inner_text() if model_button.count() else ""
        if model_button.count() and "法律研究工作台" not in selected_model:
            model_button.click()
            model = page.get_by_text("法律研究工作台", exact=True)
            if model.count():
                model.last.click()
        visible_labels = page.get_by_text("法律研究工作台", exact=True).all_text_contents()
        self.evidence["pipe_visible"] = (
            "法律研究工作台" in selected_model
            or bool(visible_labels)
            or "法律研究工作台" in (model_button.inner_text() if model_button.count() else "")
        )
        self.assertTrue(self.evidence["pipe_visible"], "未找到法律研究工作台 Pipe")

        valves = page.locator("#model-valves-button")
        if not valves.count():
            valves = page.get_by_role("button", name="配置项")
        self.assertGreater(valves.count(), 0, "未找到 Pipe 配置项按钮")
        valves.first.click()
        selects = page.locator("select")
        selected = False
        for index in range(selects.count()):
            select = selects.nth(index)
            options = select.locator("option").all_text_contents()
            if "公开资料" in options:
                self.assertIn(self.case_label, options, f"案件下拉缺少 {self.case_label}")
            if self.case_label in options:
                self.evidence["case_option_visible"] = True
                select.select_option(label=self.case_label)
                selected = True
                break
        self.assertTrue(self.evidence["case_option_visible"], f"案件下拉没有 {self.case_label}")
        self.assertTrue(selected, f"无法选择案件 {self.case_label}")
        save = page.get_by_role("button", name="保存")
        self.assertGreater(save.count(), 0, "未找到 Pipe 配置保存按钮")
        save.last.click()
        page.wait_for_timeout(500)
        self.evidence["case_selected"] = True

    def test_docker_pipe_case_citation_and_stream(self) -> None:
        self._run_check()
        process = subprocess.Popen(
            [str(STARTER), "--no-browser"], cwd=str(ROOT),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
        try:
            time.sleep(2)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=False, executable_path=str(CHROME_PATH), args=["--disable-gpu"],
                )
                try:
                    page = browser.new_page(viewport={"width": 1440, "height": 1100})
                    response_types: list[str] = []

                    def on_response(response) -> None:
                        if "/api/chat/completions" in response.url:
                            response_types.append(response.headers.get("content-type", ""))

                    page.on("response", on_response)
                    page.goto(self.base_url, wait_until="domcontentloaded")
                    self._login_if_needed(page)
                    self._select_model_and_case(page)
                    page.locator("#chat-input").fill(self.prompt)
                    page.locator("#chat-input").press("Enter")
                    response = page.locator(".response-content-container").last
                    response.wait_for(timeout=90_000)
                    expect(response).to_contain_text("来源", timeout=90_000)
                    text = response.inner_text()
                    self.evidence["citation_visible"] = "[1]" in text and "来源" in text
                    self.assertTrue(self.evidence["citation_visible"], "页面没有显示来源引用")
                    self.assertTrue(any("text/event-stream" in value for value in response_types), response_types)
                    self.evidence["stream_content_type"] = next(
                        (value for value in response_types if "text/event-stream" in value), None
                    )
                    self.evidence["completed"] = True
                    page.screenshot(path=str(self.evidence_dir / "openwebui-macos-e2e.png"), full_page=True)
                finally:
                    browser.close()
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            self.evidence["launcher_exit_code"] = process.returncode
            (self.evidence_dir / "openwebui-macos-e2e.json").write_text(
                json.dumps(self.evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )


if __name__ == "__main__":
    unittest.main()
