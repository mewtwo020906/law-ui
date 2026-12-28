"""Coverage for the safe WeChat mini-program source importer."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib import request
import zipfile


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from server import ApiHandler, LocalServer  # noqa: E402
from wechat_importer import build_import_plan  # noqa: E402


def source_zip() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("mini/project.config.json", json.dumps({"projectname": "导入演示", "appid": "wx-demo"}))
        archive.writestr("mini/app.json", json.dumps({"pages": ["pages/index/index"], "subpackages": [{"root": "pkg", "pages": ["detail/detail"]}]}))
        archive.writestr("mini/pages/index/index.wxml", "<view>解除通知</view>")
        archive.writestr("mini/pages/index/index.js", "Page({ data: { title: 'demo' } })")
        archive.writestr("mini/assets/logo.png", b"PNG bytes")
        archive.writestr("mini/node_modules/ignored.js", "ignored")
        archive.writestr("mini/app.wxapkg", b"compiled")
    return output.getvalue()


class WechatImporterTests(unittest.TestCase):
    def test_zip_plan_extracts_source_and_project_pages(self) -> None:
        plan = build_import_plan([{"filename": "demo.zip", "content_base64": base64.b64encode(source_zip()).decode("ascii")}])
        self.assertEqual(plan["project"]["name"], "导入演示")
        self.assertEqual(plan["project"]["appid"], "wx-demo")
        self.assertEqual(plan["summary"]["pages"], 2)
        self.assertTrue(any(item["filename"] == "mini/assets/logo.png" for item in plan["skipped"]))
        self.assertTrue(any("wxapkg" in item["filename"] for item in plan["skipped"]))
        self.assertTrue(any(item["filename"].endswith("index.wxml") for item in plan["documents"]))
        self.assertIn("文件路径：mini/pages/index/index.wxml", next(item["content"] for item in plan["documents"] if item["filename"].endswith("index.wxml")))

    def test_traversal_path_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, r"小程序文件路径不能包含 \.\."):
            build_import_plan([{"filename": "../outside.js", "content": "bad"}])

    def test_api_imports_searchable_documents_and_reports_summary(self) -> None:
        temp = tempfile.TemporaryDirectory()
        httpd = LocalServer(("127.0.0.1", 0), ApiHandler, db_path=Path(temp.name) / "api.sqlite")
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            payload = json.dumps({
                "files": [{"filename": "demo.zip", "content_base64": base64.b64encode(source_zip()).decode("ascii")}],
                "visibility": "public",
            }, ensure_ascii=False).encode("utf-8")
            req = request.Request(f"http://127.0.0.1:{httpd.server_port}/api/wechat-miniprogram/import", data=payload,
                                  headers={"Content-Type": "application/json"}, method="POST")
            with request.urlopen(req, timeout=3) as response:
                result = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 200)
            self.assertEqual(result["project"]["name"], "导入演示")
            self.assertGreaterEqual(result["counts"]["imported"], 5)
            self.assertGreater(result["summary"]["skipped_files"], 0)
            self.assertTrue(httpd.storage.search("解除通知")["hits"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()


