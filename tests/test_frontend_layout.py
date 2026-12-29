from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class FrontendLayoutTests(unittest.TestCase):
    def test_default_entry_uses_layui_workbench(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn("const target = 'classic.html'", html)

    def test_layui_workspace_has_left_navigation_and_panels(self):
        html = (ROOT / "frontend" / "classic.html").read_text(encoding="utf-8")
        self.assertIn("https://unpkg.com/layui@2.13.0/dist/css/layui.css", html)
        self.assertIn("https://unpkg.com/layui@2.13.0/dist/layui.js", html)
        for panel in ("workspace", "research", "history", "skills", "tools"):
            self.assertIn(f'data-workbench-panel="{panel}"', html)
            self.assertIn(f'data-workbench-target="{panel}"', html)
        self.assertIn('id="selectAllLegalSkills"', html)
        self.assertIn('id="wechatImportSection"', html)
        self.assertIn('/api/wechat-miniprogram/import', (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8'))
        for removed in ("scholar-card", "migration-card", "law-code-card", "audit-card"):
            self.assertNotIn(removed, html)
        css = (ROOT / "frontend" / "style.css").read_text(encoding="utf-8")
        self.assertIn('.workbench-header { position: relative !important;', css)

if __name__ == "__main__":
    unittest.main()
