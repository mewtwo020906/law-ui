"""Offline API coverage for the optional DuckDuckGo web-search path."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib import error, request
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import server as server_module  # noqa: E402
from server import ApiHandler, LocalServer  # noqa: E402
from web_search import stable_result_id  # noqa: E402


class FakeProvider:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    def status(self) -> dict:
        return {"configured": True, "provider": "测试模型", "model": "test-model"}

    def chat(self, messages: list[dict], *, max_tokens: int = 1200) -> str:
        self.calls.append(messages)
        return "基于待核网页摘要形成研究草稿。"


class WebSearchApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.httpd = LocalServer(("127.0.0.1", 0), ApiHandler, db_path=Path(self.temp.name) / "web.sqlite")
        self.httpd.provider = FakeProvider()
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def call(self, method: str, route: str, payload: object | None = None) -> tuple[int, dict]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = request.Request(self.base + route, data=body, headers={"Content-Type": "application/json"}, method=method)
        try:
            with request.urlopen(req, timeout=3) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    @staticmethod
    def fake_results() -> list[dict[str, str]]:
        return [{
            "title": "公司法官方说明",
            "url": "https://example.test/company-law",
            "snippet": "这是来自网页的待核摘要，不是工作台本地法源。",
        }]

    def test_web_preview_requires_external_confirmation(self) -> None:
        with patch.object(server_module, "search_web", return_value=self.fake_results()) as search:
            status, payload = self.call("POST", "/api/research/preview", {
                "question": "公司法网页检索", "external_allowed": True,
                "external_confirmed": False, "web_search": True,
            })
        self.assertEqual(status, 400)
        self.assertIn("确认", payload["error"])
        search.assert_not_called()

    def test_web_preview_and_confirmed_research_keep_web_material_audited(self) -> None:
        with patch.object(server_module, "search_web", return_value=self.fake_results()):
            status, preview = self.call("POST", "/api/research/preview", {
                "question": "公司法网页检索", "external_allowed": True,
                "external_confirmed": True, "web_search": True,
            })
            self.assertEqual(status, 200)
            self.assertEqual(len(preview["web_materials"]), 1)
            web_id = preview["web_materials"][0]["passage_id"]
            self.assertEqual(web_id, stable_result_id(self.fake_results()[0]))
            status, result = self.call("POST", "/api/research", {
                "question": "公司法网页检索", "external_allowed": True,
                "external_confirmed": True, "web_search": True,
                "external_material_ids": [web_id],
            })
        self.assertEqual(status, 200)
        task = result["task"]
        self.assertEqual(task["citations"], [])
        self.assertEqual(task["external_materials"][0]["source_type"], "web_search")
        self.assertEqual(task["answer_meta"]["web_search"]["status"], "success")
        self.assertIn("待核摘要", self.httpd.provider.calls[-1][-1]["content"])
        events = self.httpd.storage.list_audit_events()
        self.assertTrue(any(event["event_type"] == "external_web_search" and event["status"] == "success" for event in events))
        self.assertTrue(any(event["event_type"] == "external_web_search_preview" for event in events))
        self.assertNotIn("公司法网页检索", json.dumps(events, ensure_ascii=False))
        self.assertNotIn("待核摘要", json.dumps(events, ensure_ascii=False))

    def test_web_search_is_not_called_when_external_mode_is_disabled(self) -> None:
        with patch.object(server_module, "search_web", return_value=self.fake_results()) as search:
            status, payload = self.call("POST", "/api/research", {
                "question": "公司法网页检索", "external_allowed": False,
                "external_confirmed": False, "web_search": True,
            })
        self.assertEqual(status, 400)
        self.assertIn("开启外部模型", payload["error"])
        search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
