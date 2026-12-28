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
        self.assertIn("vant/index.html", router)
        self.assertIn("query.get('demo')", app)
        self.assertIn("set('demo', '1')", app)
        self.assertIn("demoModeToggle", app)
        self.assertNotIn("fetch(", demo_script)
        self.assertNotIn("/api/", demo_script)

    def test_vant_bundle_is_local_and_has_demo_mode(self) -> None:
        package = (ROOT / "frontend-vant" / "package.json").read_text(encoding="utf-8-sig")
        app = (ROOT / "frontend-vant" / "src" / "App.vue").read_text(encoding="utf-8-sig")
        bundle = ROOT / "frontend" / "vant"
        self.assertIn('"vant"', package)
        self.assertIn("<van-nav-bar", app)
        self.assertIn("query.get('demo')", app)
        self.assertTrue((bundle / "index.html").is_file())
        self.assertTrue(list((bundle / "assets").glob("*.js")))
        self.assertTrue(list((bundle / "assets").glob("*.css")))
        self.assertIn("模型设置", app)
        self.assertIn("保存并测试", app)
        self.assertIn("/api/providers", app)
        self.assertIn("/api/provider", app)
        self.assertIn("/api/provider/test", app)
        self.assertIn("/api/providers/switch", app)
        self.assertIn("/api/provider/clear-key", app)
        self.assertIn("导入微信小程序", app)
        self.assertIn("导入本地资料", app)
        self.assertIn("选择 ZIP 源码包", app)
        self.assertIn("选择项目文件夹", app)
        self.assertIn("大文件会自动分批发送", app)
        self.assertIn("/api/import", app)
        self.assertIn("/api/wechat-miniprogram/import", app)
        self.assertIn("webkitdirectory", app)
        self.assertIn("wxapkg", app)
        self.assertIn("高价值技能", app)
        self.assertIn("legal-element-extraction", app)
        self.assertIn("strategic-risk-prioritization", app)
        self.assertIn("/api/legal-skills", app)
        self.assertIn("skill_ids", app)
        self.assertIn("验收要点", app)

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
