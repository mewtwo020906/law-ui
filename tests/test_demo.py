"""Validation for the static mock-data interface."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest
import os


ROOT = Path(__file__).resolve().parents[1]


class DemoTests(unittest.TestCase):
    def test_demo_assets_are_self_contained(self) -> None:
        html = (ROOT / "frontend" / "demo.html").read_text(encoding="utf-8")
        script = (ROOT / "frontend" / "demo.js").read_text(encoding="utf-8")
        self.assertIn('src="demo.js"', html)
        self.assertIn('href="demo.css"', html)
        self.assertIn("不会连接后端", html)
        self.assertIn("模拟研究结果", script)
        self.assertNotIn("fetch(", script)
        self.assertNotIn("/api/", script)

    def test_formal_frontend_exposes_switchable_demo_mode(self) -> None:
        html = (ROOT / "frontend" / "classic.html").read_text(encoding="utf-8")
        router = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        demo_script = (ROOT / "frontend" / "demo.js").read_text(encoding="utf-8")
        self.assertIn('id="demoModeToggle"', html)
        self.assertIn('href="demo.css"', html)
        self.assertIn('src="demo.js"', html)
        self.assertIn("classic.html", router)
        self.assertNotIn("vant/index.html", router)
        self.assertIn("query.get('demo')", app)
        self.assertIn("set('demo', '1')", app)
        self.assertIn("demoModeToggle", app)
        self.assertNotIn("fetch(", demo_script)
        self.assertNotIn("/api/", demo_script)

    def test_classic_frontend_has_mini_program_import(self) -> None:
        html = (ROOT / "frontend" / "classic.html").read_text(encoding="utf-8")
        app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="wechatImportSection"', html)
        self.assertIn('id="wechatZipInput"', html)
        self.assertIn('id="wechatFolderInput"', html)
        self.assertIn('/api/wechat-miniprogram/import', app)
        self.assertIn('选择 ZIP 源码包', html)

    def test_demo_server_check_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "platform" / "demo.py"), "--check"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONUTF8": "1"}, timeout=10,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Demo 文件检查通过", result.stdout)


if __name__ == "__main__":
    unittest.main()
