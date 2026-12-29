"""Static checks for the real, backend-connected frontend entry."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FormalFrontendTests(unittest.TestCase):
    def test_default_entry_is_the_single_formal_entry(self) -> None:
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn("const target = 'classic.html'", html)
        self.assertNotIn("demo", html.lower())
        self.assertNotIn("vant/index.html", html)

    def test_formal_frontend_has_no_mock_mode(self) -> None:
        html = (ROOT / "frontend" / "classic.html").read_text(encoding="utf-8")
        app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        for asset in ("demo.html", "demo.js", "demo.css"):
            self.assertFalse((ROOT / "frontend" / asset).exists(), asset)
        self.assertNotIn("demo", html.lower())
        self.assertNotIn("demo", app.lower())
        self.assertIn("initFormalMode();", app)
        self.assertIn("/api/health", app)

    def test_formal_frontend_has_real_mini_program_import(self) -> None:
        html = (ROOT / "frontend" / "classic.html").read_text(encoding="utf-8")
        app = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="wechatImportSection"', html)
        self.assertIn('id="wechatZipInput"', html)
        self.assertIn('id="wechatFolderInput"', html)
        self.assertIn('/api/wechat-miniprogram/import', app)
        self.assertIn('选择 ZIP 源码包', html)


if __name__ == "__main__":
    unittest.main()
