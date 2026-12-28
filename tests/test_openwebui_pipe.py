"""Local integration tests for the importable Open WebUI Pipe Function."""

from __future__ import annotations

from pathlib import Path
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
INTEGRATIONS = ROOT / "integrations"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if str(INTEGRATIONS) not in sys.path:
    sys.path.insert(0, str(INTEGRATIONS))

from server import ApiHandler, LocalServer  # noqa: E402
from openwebui_law_workbench_pipe import Pipe, _source_markup, _source_markdown  # noqa: E402


class OpenWebUIPipeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.token_patch = patch.dict(os.environ, {"WORKBENCH_OPENWEBUI_TOKEN": "pipe-secret"})
        self.token_patch.start()
        self.temp = tempfile.TemporaryDirectory()
        self.httpd = LocalServer(("127.0.0.1", 0), ApiHandler, db_path=Path(self.temp.name) / "pipe.sqlite")
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        self.case = self.httpd.storage.create_case("Pipe 甲案")
        self.httpd.storage.import_payload(
            {"filename": "pipe.txt", "content": "标题：Pipe 资料\n正文：OPENWEBUI_PIPE_TOKEN。"},
            case_id=self.case["id"], visibility="private",
        )
        self.httpd.storage.grant_case_access(self.case["id"], "pipe-user", "owner")

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()
        self.token_patch.stop()

    async def test_user_valves_and_metadata_reach_backend_and_citations_render(self) -> None:
        pipe = Pipe()
        pipe.valves.WORKBENCH_BASE_URL = self.base + "/openwebui"
        pipe.valves.WORKBENCH_TOKEN = "pipe-secret"
        user = {"id": "pipe-user", "email": "pipe@example.test", "role": "user", "valves": pipe.UserValves(CASE_ID=self.case["id"])}
        body = {"model": "law-workbench", "stream": False, "messages": [{"role": "user", "content": "包装文本"}]}
        metadata = {"base_user_prompt": "OPENWEBUI_PIPE_TOKEN", "chat_id": "pipe-chat-1"}
        result = await pipe.pipe(body, user, metadata)
        self.assertEqual(result["x_workbench"]["case_id"], self.case["id"])
        self.assertIn("OPENWEBUI_PIPE_TOKEN", result["choices"][0]["message"]["content"])
        self.assertEqual(result["sources"][0]["source"]["id"], result["x_workbench"]["citations"][0]["document_id"])
        self.assertIn("来源", result["choices"][0]["message"]["content"])
        self.assertIn(self.case["id"], result["x_workbench"]["citations"][0]["case_id"])

    async def test_pipe_stream_keeps_done_marker_and_adds_sources(self) -> None:
        pipe = Pipe()
        pipe.valves.WORKBENCH_BASE_URL = self.base + "/openwebui"
        pipe.valves.WORKBENCH_TOKEN = "pipe-secret"
        user = {"id": "pipe-user", "email": "pipe@example.test", "role": "user", "valves": pipe.UserValves(CASE_ID=self.case["id"])}
        body = {"model": "law-workbench", "stream": True, "messages": [{"role": "user", "content": "OPENWEBUI_PIPE_TOKEN"}]}
        stream = await pipe.pipe(body, user, {"chat_id": "pipe-chat-stream"})
        chunks = [chunk async for chunk in stream]
        combined = "".join(chunks)
        self.assertIn('"sources"', combined)
        self.assertIn("来源", combined)
        self.assertIn("[DONE]", combined)

    def test_case_options_and_source_markup_are_safe(self) -> None:
        with patch.dict(os.environ, {"WORKBENCH_BRIDGE_ROOT": self.base, "WORKBENCH_OPENWEBUI_TOKEN": "pipe-secret"}):
            options = Pipe.UserValves.list_cases({"id": "pipe-user", "email": "pipe@example.test", "role": "user"})
        self.assertIn({"value": "", "label": "公开资料"}, options)
        self.assertIn({"value": self.case["id"], "label": "Pipe 甲案"}, options)
        markup = _source_markup({"citations": [{
            "passage_id": "passage-1", "document_id": "document-1", "title": '<script>alert("x")</script>',
            "location": "第 1 段", "text": "<unsafe>引用原文</unsafe>",
        }]})
        self.assertIn('resource-id="document-1"', markup)
        self.assertIn('resource-type="collection"', markup)
        self.assertNotIn("<script>", markup)
        self.assertIn("&lt;unsafe&gt;", markup)

    def test_source_markdown_keeps_citations_readable(self) -> None:
        markdown = _source_markdown({"citations": [{
            "passage_id": "passage-1", "title": "资料 <一>", "location": "第 1 段",
            "text": "第一行\n第二行",
        }]})
        self.assertIn("资料 <一>（第 1 段）", markdown)
        self.assertIn("  > 第一行\n  > 第二行", markdown)
        self.assertNotIn("&lt;一&gt;", markdown)


if __name__ == "__main__":
    unittest.main()
