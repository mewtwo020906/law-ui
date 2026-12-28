"""Integration coverage for the storage-backed API routes."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib import error, request
from urllib.parse import urlencode


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from model_provider import ProviderNotConfigured  # noqa: E402
from exporter import ExportError  # noqa: E402
from web_search import WebSearchError  # noqa: E402
from server import ApiHandler, LocalServer  # noqa: E402


class FakeProvider:
    def __init__(self) -> None:
        self.last_messages = []

    def status(self) -> dict:
        return {"configured": False, "provider": "测试", "model": None}

    def chat(self, messages: list[dict], *, max_tokens: int = 1200) -> str:
        self.last_messages = messages
        return "外部模型答复"


class FailingProvider(FakeProvider):
    def chat(self, messages: list[dict], *, max_tokens: int = 1200) -> str:
        raise ProviderNotConfigured("模型密钥无效")


class HallucinatingProvider(FakeProvider):
    def chat(self, messages: list[dict], *, max_tokens: int = 1200) -> str:
        self.last_messages = messages
        return "The amount is 999999 yuan."


class CountingFailureProvider(FakeProvider):
    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message
        self.calls = 0

    def chat(self, messages: list[dict], *, max_tokens: int = 1200) -> str:
        self.last_messages = messages
        self.calls += 1
        raise ProviderNotConfigured(self.message)


class WorkbenchApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.httpd = LocalServer(("127.0.0.1", 0), ApiHandler, db_path=Path(self.temp.name) / "api.sqlite")
        self.httpd.provider = FakeProvider()
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def call(self, method: str, route: str, payload: object | None = None) -> tuple[int, bytes, dict | None]:
        body = None
        headers = {}
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(self.base + route, data=body, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=3) as response:
                raw = response.read()
                content_type = response.headers.get("Content-Type", "")
                return response.status, raw, json.loads(raw.decode("utf-8")) if "json" in content_type else None
        except error.HTTPError as exc:
            raw = exc.read()
            return exc.code, raw, json.loads(raw.decode("utf-8")) if "json" in exc.headers.get("Content-Type", "") else None

    def test_import_search_research_and_export(self) -> None:
        status, _, payload = self.call("POST", "/api/cases", {"name": "甲案"})
        self.assertEqual(status, 201)
        case_id = payload["case"]["id"]
        status, _, payload = self.call("POST", "/api/import", {
            "case_id": case_id,
            "visibility": "private",
            "files": [{"filename": "通知.txt", "content": "标题：解除通知\n正文：甲方可以在违约时解除合同。"}],
        })
        self.assertEqual(status, 200)
        self.assertEqual(payload["counts"]["imported"], 1)
        status, _, documents = self.call("GET", "/api/documents?" + urlencode({"case_id": case_id}))
        self.assertEqual(status, 200)
        document = documents["documents"][0]
        version = document["versions"][0]
        self.assertGreater(version["original_size"], 0)
        status, raw, _ = self.call("GET", f"/api/documents/{document['id']}/versions/{version['id']}/original?" + urlencode({"case_id": case_id}))
        self.assertEqual(status, 200)
        self.assertIn("标题：解除通知".encode("utf-8"), raw)
        original_path = self.httpd.storage.resolve_original_path(version["original_path"])
        original_path.write_bytes(raw + b"tampered")
        status, _, integrity_error = self.call("GET", f"/api/documents/{document['id']}/versions/{version['id']}/original?" + urlencode({"case_id": case_id}))
        self.assertEqual(status, 409)
        self.assertEqual(integrity_error["error"], "original_integrity_failed")
        status, _, _ = self.call("GET", f"/api/documents/{document['id']}/versions/{version['id']}/original")
        self.assertEqual(status, 404)
        status, _, payload = self.call("GET", "/api/search?" + urlencode({"q": "解除合同", "case_id": case_id}))
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "matched")
        status, _, payload = self.call("POST", "/api/research", {"question": "解除合同", "case_id": case_id})
        self.assertEqual(status, 200)
        self.assertEqual(payload["task"]["status"], "completed")
        task_id = payload["task"]["id"]
        status, _, _ = self.call("GET", f"/api/tasks/{task_id}/export")
        self.assertEqual(status, 404)
        status, raw, _ = self.call("GET", f"/api/tasks/{task_id}/export?" + urlencode({"case_id": case_id}))
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"PK"))
        status, _, exports = self.call("GET", "/api/exports?" + urlencode({"task_id": task_id, "case_id": case_id}))
        self.assertEqual(status, 200)
        self.assertEqual(len(exports["exports"]), 1)
        export_record = exports["exports"][0]
        self.assertEqual(export_record["status"], "completed")
        self.assertTrue((self.httpd.storage.export_dir / export_record["relative_path"]).is_file())
        status, raw, _ = self.call("GET", f"/api/exports/{export_record['id']}/download?" + urlencode({"case_id": case_id}))
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"PK"))
        status, _, info = self.call("GET", "/api/info")
        self.assertEqual(status, 200)
        self.assertIn("export_records", info["features"])
        self.assertIn("original_file_storage", info["features"])

    def test_export_failure_keeps_failed_record(self) -> None:
        task = self.httpd.storage.create_task("导出失败记录")
        with patch("server.export_docx", side_effect=ExportError("writer failed")):
            status, _, payload = self.call("GET", f"/api/tasks/{task['id']}/export")
        self.assertEqual(status, 500)
        self.assertEqual(payload["error"], "writer failed")
        records = self.httpd.storage.list_export_records(task_id=task["id"])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["status"], "failed")
        self.assertEqual(records[0]["error"], "writer failed")

    def test_import_reports_scanned_pdf_ocr_guidance(self) -> None:
        try:
            import fitz
        except ImportError:
            self.skipTest("requires PyMuPDF to create a scanned PDF fixture")
        document = fitz.open()
        document.new_page()
        raw = document.tobytes()
        document.close()
        status, _, payload = self.call("POST", "/api/import", {
            "files": [{"filename": "scanned.pdf", "content_base64": base64.b64encode(raw).decode("ascii")}],
            "visibility": "public",
        })
        self.assertEqual(status, 200)
        self.assertEqual(payload["counts"], {"imported": 0, "versioned": 0, "duplicate": 0, "failed": 1})
        self.assertEqual(payload["items"][0]["status"], "failed")
        self.assertIn("\u6587\u5b57\u5c42", payload["items"][0]["reason"])
        self.assertIn("OCR", payload["items"][0]["reason"])
        self.assertEqual(self.httpd.storage.list_documents(), [])

    def test_import_returns_per_file_status_and_reason(self) -> None:
        files = [
            {"filename": "材料目录/原文.txt", "content": "标题：文件夹原文\n正文：P002_GOOD_TOKEN"},
            {"filename": "材料目录/重复.txt", "content": "标题：文件夹原文\n正文：P002_GOOD_TOKEN"},
            {"filename": "材料目录/不支持.bin", "content": "binary placeholder"},
        ]
        status, _, payload = self.call("POST", "/api/import", {"files": files, "visibility": "public"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["counts"], {"imported": 1, "versioned": 0, "duplicate": 1, "failed": 1})
        results = {item["filename"]: item for item in payload["items"]}
        self.assertEqual(results["材料目录/原文.txt"]["status"], "imported")
        self.assertEqual(results["材料目录/重复.txt"]["status"], "duplicate")
        self.assertEqual(results["材料目录/不支持.bin"]["status"], "failed")
        self.assertIn("不支持的文件格式", results["材料目录/不支持.bin"]["reason"])

    def test_large_import_request_is_accepted_and_searchable(self) -> None:
        filler = "正文：MAC_SEARCH_TOKEN\n" + ("可检索内容。" * 1_400_000)
        status, _, payload = self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [
                {"filename": "mac-large-a.txt", "content": filler},
                {"filename": "mac-large-b.txt", "content": filler.replace("MAC_SEARCH_TOKEN", "MAC_SEARCH_TOKEN_B")},
            ],
        })
        self.assertEqual(status, 200)
        self.assertEqual(payload["counts"]["failed"], 0)
        self.assertEqual(payload["counts"]["imported"], 2)
        self.assertTrue(self.httpd.storage.search("MAC_SEARCH_TOKEN")["hits"])

    def test_task_history_api_filters_by_keyword_and_creation_date(self) -> None:
        case = self.httpd.storage.create_case("HIS01 API\u6848\u4ef6")
        early = self.httpd.storage.create_task("HIS01 API \u65e9\u671f", case_id=case["id"])
        late = self.httpd.storage.create_task("HIS01 API \u665a\u671f", case_id=case["id"])
        with self.httpd.storage.db:
            self.httpd.storage.db.execute("UPDATE tasks SET created_at=? WHERE id=?", ("2025-01-10T10:00:00+00:00", early["id"]))
            self.httpd.storage.db.execute("UPDATE tasks SET created_at=? WHERE id=?", ("2025-02-10T10:00:00+00:00", late["id"]))
        route = "/api/tasks?" + urlencode({"case_id": case["id"], "q": "HIS01", "created_from": "2025-01-01", "created_to": "2025-01-31"})
        status, _, payload = self.call("GET", route)
        self.assertEqual(status, 200)
        self.assertEqual([task["id"] for task in payload["tasks"]], [early["id"]])
        status, _, payload = self.call("GET", "/api/tasks?" + urlencode({"created_from": "2025-03-01", "created_to": "2025-02-01"}))
        self.assertEqual(status, 400)
        self.assertIn("\u5f00\u59cb\u65e5\u671f", payload["error"])

    def test_external_call_requires_explicit_confirmation(self) -> None:
        status, _, payload = self.call("POST", "/api/research", {"question": "测试", "external_allowed": True})
        self.assertEqual(status, 400)
        self.assertIn("确认", payload["error"])
        self.assertEqual(self.httpd.provider.last_messages, [])

    def test_external_call_blocks_without_reliable_materials(self) -> None:
        status, _, payload = self.call("POST", "/api/research", {
            "question": "no local material match",
            "external_allowed": True,
            "external_confirmed": True,
        })
        self.assertEqual(status, 400)
        self.assertIn("\u6ca1\u6709\u53ef\u9760", payload["error"])
        self.assertEqual(self.httpd.provider.last_messages, [])
        self.assertEqual(self.httpd.storage.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)

    def test_web_search_requires_external_confirmation(self) -> None:
        with patch("server.search_web") as search:
            status, _, payload = self.call("POST", "/api/research/preview", {
                "question": "网页检索确认测试", "external_allowed": True,
                "external_confirmed": False, "web_search": True,
            })
        self.assertEqual(status, 400)
        self.assertIn("确认", payload["error"])
        search.assert_not_called()

    def test_confirmed_web_search_is_previewed_audited_and_guarded(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "web-local.txt", "content": "标题：本地材料\n正文：WEB_LOCAL_TOKEN。"}],
        })
        web_result = [{
            "title": "网页法源", "url": "https://example.com/law",
            "snippet": "网页摘要 WEB_SEARCH_TOKEN。", "source": "DuckDuckGo",
        }]
        with patch("server.search_web", return_value=web_result):
            status, _, preview = self.call("POST", "/api/research/preview", {
                "question": "WEB_LOCAL_TOKEN", "external_allowed": True,
                "external_confirmed": True, "web_search": True,
            })
            self.assertEqual(status, 200)
            self.assertEqual(preview["web_search"]["status"], "success")
            self.assertEqual(len(preview["web_materials"]), 1)
            material_ids = [item["passage_id"] for item in preview["materials"]]
            status, _, payload = self.call("POST", "/api/research", {
                "question": "WEB_LOCAL_TOKEN", "external_allowed": True,
                "external_confirmed": True, "web_search": True,
                "external_material_ids": material_ids,
            })
        self.assertEqual(status, 200)
        task = payload["task"]
        self.assertEqual(task["answer_meta"]["web_search"]["status"], "success")
        self.assertTrue(any(item["source_type"] == "web_search" for item in task["external_materials"]))
        status, _, audit = self.call("GET", "/api/audit")
        self.assertEqual(status, 200)
        self.assertTrue(any(event["event_type"] == "external_web_search" for event in audit["events"]))

    def test_web_search_failure_is_audited_and_does_not_call_model(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "web-failure.txt", "content": "标题：本地材料\n正文：WEB_FAILURE_TOKEN。"}],
        })
        with patch("server.search_web", side_effect=WebSearchError("DuckDuckGo 网页检索失败")) as search:
            status, _, payload = self.call("POST", "/api/research", {
                "question": "WEB_FAILURE_TOKEN", "external_allowed": True,
                "external_confirmed": True, "web_search": True,
            })
        self.assertEqual(status, 502)
        self.assertIn("DuckDuckGo", payload["error"])
        search.assert_called_once()
        status, _, audit = self.call("GET", "/api/audit")
        self.assertEqual(status, 200)
        self.assertTrue(any(event["event_type"] == "external_web_search" and event["status"] == "failed" for event in audit["events"]))
        self.assertEqual(self.httpd.provider.last_messages, [])

    def test_legal_skills_catalog_and_detail_are_read_only(self) -> None:
        status, _, payload = self.call("GET", "/api/legal-skills")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["skills"]), 38)
        self.assertTrue(any(item["id"] == "deductive-reasoning" for item in payload["skills"]))
        status, _, detail = self.call("GET", "/api/legal-skills/deductive-reasoning")
        self.assertEqual(status, 200)
        self.assertEqual(detail["skill"]["id"], "deductive-reasoning")
        self.assertIn("name: deductive-reasoning", detail["skill"]["content"])

    def test_selected_legal_skill_is_injected_only_after_external_confirmation(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "skill-material.txt", "content": "标题：技能材料\n正文：SKILL_CONTEXT_TOKEN。"}],
        })
        status, _, payload = self.call("POST", "/api/research", {
            "question": "SKILL_CONTEXT_TOKEN", "skill_ids": ["deductive-reasoning"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(payload["task"]["answer_meta"]["legal_skills"][0]["id"], "deductive-reasoning")
        self.assertEqual(self.httpd.provider.last_messages, [])
        status, _, payload = self.call("POST", "/api/research", {
            "question": "SKILL_CONTEXT_TOKEN", "skill_ids": ["deductive-reasoning"],
            "external_allowed": True, "external_confirmed": True,
        })
        self.assertEqual(status, 200)
        system_prompt = self.httpd.provider.last_messages[0]["content"]
        self.assertIn("Selected read-only legal skills", system_prompt)
        self.assertIn("deductive-reasoning", system_prompt)

    def test_provider_api_key_is_not_returned_or_written_to_disk(self) -> None:
        secret = "browser-secret-key-should-stay-memory-only"
        status, _, payload = self.call("POST", "/api/provider", {
            "name": "测试供应商", "base_url": "https://provider.example/v1",
            "model": "test-model", "api_key": secret,
        })
        self.assertEqual(status, 200)
        self.assertTrue(payload["provider"]["configured"])
        self.assertNotIn(secret, json.dumps(payload, ensure_ascii=False))
        status, _, health = self.call("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertNotIn(secret, json.dumps(health, ensure_ascii=False))
        for path in Path(self.temp.name).rglob("*"):
            if path.is_file():
                self.assertNotIn(secret.encode("utf-8"), path.read_bytes())

    def test_provider_key_ref_is_server_generated_and_secret_free(self) -> None:
        secret = "key-ref-secret-must-not-persist"
        status, _, payload = self.call("POST", "/api/provider", {
            "name": "key-ref-boundary", "base_url": "https://provider.example/v1",
            "model": "test-model", "api_key": secret, "key_ref": secret,
        })
        self.assertEqual(status, 200)
        self.assertNotIn(secret, json.dumps(payload, ensure_ascii=False))
        status, _, providers = self.call("GET", "/api/providers")
        self.assertEqual(status, 200)
        config = next(item for item in providers["providers"] if item["id"] == payload["provider_id"])
        self.assertTrue(config["key_ref"].startswith("memory:"))
        self.assertNotIn(secret, json.dumps(providers, ensure_ascii=False))
        for path in Path(self.temp.name).rglob("*"):
            if path.is_file():
                self.assertNotIn(secret.encode("utf-8"), path.read_bytes())

    def test_provider_key_can_be_cleared_without_removing_metadata(self) -> None:
        secret = "clear-key-api-secret"
        status, _, payload = self.call("POST", "/api/provider", {
            "name": "clear-key-provider", "base_url": "https://provider.example/v1",
            "model": "clear-model", "api_key": secret,
        })
        self.assertEqual(status, 200)
        provider_id = payload["provider_id"]
        status, _, cleared = self.call("POST", "/api/provider/clear-key", {"provider_id": provider_id})
        self.assertEqual(status, 200)
        self.assertTrue(cleared["key_cleared"])
        self.assertFalse(cleared["provider"]["configured"])
        self.assertNotIn(secret, json.dumps(cleared, ensure_ascii=False))
        status, _, providers = self.call("GET", "/api/providers")
        self.assertEqual(status, 200)
        config = next(item for item in providers["providers"] if item["id"] == provider_id)
        self.assertEqual(config["name"], "clear-key-provider")
        self.assertEqual(config["base_url"], "https://provider.example/v1")
        self.assertEqual(config["model"], "clear-model")
        self.assertEqual(config["key_ref"], "")
        status, _, failure = self.call("POST", "/api/provider/test", {})
        self.assertEqual(status, 503)
        self.assertNotIn(secret, json.dumps(failure, ensure_ascii=False))

    def test_provider_connection_test_reports_provider_error(self) -> None:
        self.httpd.provider = FailingProvider()
        status, _, payload = self.call("POST", "/api/provider/test", {})
        self.assertEqual(status, 503)
        self.assertIn("模型密钥无效", payload["error"])

    def test_external_manifest_is_case_scoped_and_persisted(self) -> None:
        status, _, payload = self.call("POST", "/api/cases", {"name": "甲案"})
        self.assertEqual(status, 201)
        case_id = payload["case"]["id"]
        self.call("POST", "/api/import", {
            "case_id": case_id, "visibility": "private",
            "files": [{"filename": "private.txt", "content": "标题：甲案材料\n正文：ALPHA_EXTERNAL_ONLY 与甲案金额100000元。"}],
        })
        status, _, preview = self.call("POST", "/api/research/preview", {
            "question": "ALPHA_EXTERNAL_ONLY", "case_id": case_id,
        })
        self.assertEqual(status, 200)
        self.assertEqual(len(preview["materials"]), 1)
        material = preview["materials"][0]
        self.assertEqual(material["case_id"], case_id)
        self.assertEqual(material["visibility"], "private")
        self.assertIn("ALPHA_EXTERNAL_ONLY", material["excerpt"])
        status, _, payload = self.call("POST", "/api/research", {
            "question": "ALPHA_EXTERNAL_ONLY", "case_id": case_id,
            "external_allowed": True, "external_confirmed": True,
        })
        self.assertEqual(status, 200)
        task = payload["task"]
        self.assertEqual(task["external_materials"][0]["case_id"], case_id)
        self.assertIn("ALPHA_EXTERNAL_ONLY", self.httpd.provider.last_messages[-1]["content"])

    def test_external_send_rejects_empty_manifest_when_materials_match(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "preview.txt", "content": "标题：预览材料\n正文：PREVIEW_REQUIRED_TOKEN。"}],
        })
        status, _, payload = self.call("POST", "/api/research", {
            "question": "PREVIEW_REQUIRED_TOKEN", "external_allowed": True,
            "external_confirmed": True, "external_material_ids": [],
        })
        self.assertEqual(status, 400)
        self.assertIn("预览", payload["error"])

    def test_ai01_research_plan_can_be_previewed_and_edited(self) -> None:
        question = "请分析行政处理的事实依据、法律适用、争点和反方论证并形成研究意见"
        status, _, preview = self.call("POST", "/api/research/preview", {"question": question})
        self.assertEqual(status, 200)
        self.assertEqual(len(preview["steps"]), 10)
        self.assertEqual(preview["step_ids"], [f"S0{i}" for i in range(10)])

        selected = ["S00", "S01", "S07", "S08"]
        status, _, preview = self.call("POST", "/api/research/preview", {
            "question": question, "steps": selected,
        })
        self.assertEqual(status, 200)
        self.assertEqual(preview["step_ids"], selected)
        self.assertEqual(
            [step["id"] for step in preview["steps"] if step["status"] == "skipped"],
            ["S02", "S03", "S04", "S05", "S06", "S09"],
        )

        status, _, result = self.call("POST", "/api/research", {
            "question": question, "steps": selected,
        })
        self.assertEqual(status, 200)
        self.assertEqual(
            [step["id"] for step in result["task"]["steps"] if step["status"] != "skipped"],
            selected,
        )
        status, _, payload = self.call("POST", "/api/research", {
            "question": question, "steps": ["S99"],
        })
        self.assertEqual(status, 400)
        self.assertIn("未知研究步骤", payload["error"])

    def test_ai01_material_scope_filters_preview_and_research(self) -> None:
        status, _, payload = self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [
                {"filename": "scope-one.txt", "content": "SCOPE_TOKEN shared material one"},
                {"filename": "scope-two.txt", "content": "SCOPE_TOKEN shared material two"},
            ],
        })
        self.assertEqual(status, 200)
        status, _, preview = self.call("POST", "/api/research/preview", {"question": "SCOPE_TOKEN"})
        self.assertEqual(status, 200)
        self.assertEqual(len(preview["materials"]), 2)
        selected_id = preview["materials"][1]["passage_id"]
        status, _, scoped = self.call("POST", "/api/research/preview", {
            "question": "SCOPE_TOKEN", "material_ids": [selected_id],
        })
        self.assertEqual(status, 200)
        self.assertEqual([item["passage_id"] for item in scoped["materials"]], [selected_id])
        status, _, result = self.call("POST", "/api/research", {
            "question": "SCOPE_TOKEN", "material_ids": [selected_id],
            "steps": ["S00", "S01", "S07", "S08"],
        })
        self.assertEqual(status, 200)
        self.assertEqual([item["passage_id"] for item in result["task"]["citations"]], [selected_id])
        status, _, error_payload = self.call("POST", "/api/research", {
            "question": "SCOPE_TOKEN", "material_ids": ["missing-passage"],
        })
        self.assertEqual(status, 400)
        self.assertIn("所选材料已变化", error_payload["error"])

    def test_ai03_ai04_metadata_and_ai05_unsupported_fact_are_persisted(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "grounded.txt", "content": "The source records 100000 yuan."}],
        })
        self.httpd.provider = HallucinatingProvider()
        status, _, payload = self.call("POST", "/api/research", {
            "question": "100000 yuan",
            "external_allowed": True, "external_confirmed": True,
        })
        self.assertEqual(status, 200)
        task = payload["task"]
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(task["answer_meta"]["guard_status"], "blocked")
        self.assertEqual(task["answer_meta"]["model_call_status"], "success")
        self.assertTrue(task["answer_meta"]["local_facts"])
        self.assertTrue(task["answer_meta"]["sources"])
        self.assertTrue(task["answer_meta"]["external_materials"])
        self.assertTrue(task["answer_meta"]["counterarguments"])
        self.assertEqual(task["answer_meta"]["sections"]["counterarguments"][0]["status"], "pending_review")
        self.assertTrue(task["answer_meta"]["missing_data"])
        self.assertIn("Unable to verify", task["answer"])

    def test_ai04_external_answer_without_citation_is_pending(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "citation.txt", "content": "A plain summary source."}],
        })
        status, _, payload = self.call("POST", "/api/research", {
            "question": "Summarize the source.",
            "external_allowed": True, "external_confirmed": True,
        })
        self.assertEqual(status, 200)
        self.assertEqual(payload["task"]["answer_meta"]["citation_status"], "pending")
        self.assertEqual(payload["task"]["answer_meta"]["guard_status"], "passed")

    def _assert_ai06_failure_preserves_research(self, message: str, token: str) -> None:
        provider = CountingFailureProvider(message)
        self.httpd.provider = provider
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": f"{token}.txt", "content": f"{token} source evidence"}],
        })
        status, _, payload = self.call("POST", "/api/research", {
            "question": token, "external_allowed": True, "external_confirmed": True,
        })
        self.assertEqual(status, 503)
        self.assertFalse(payload["ok"])
        status, _, payload = self.call("GET", "/api/tasks?" + urlencode({"q": token}))
        self.assertEqual(status, 200)
        task = payload["tasks"][0]
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(task["answer_meta"]["model_call_status"], "failed")
        self.assertEqual(len(task["citations"]), 1)
        self.assertIn(token, task["citations"][0]["text"])
        by_id = {step["id"]: step for step in task["steps"]}
        self.assertEqual(by_id["S00"]["status"], "completed")
        self.assertEqual(by_id["S01"]["status"], "completed")
        self.assertEqual(by_id["S07"]["status"], "blocked")
        self.assertEqual(provider.calls, 1)

    def test_ai06_model_failure_preserves_search_and_citations(self) -> None:
        self._assert_ai06_failure_preserves_research("provider failure", "AI06_FAILURE_TOKEN")

    def test_ai06_timeout_preserves_search_and_citations(self) -> None:
        self._assert_ai06_failure_preserves_research("external model request timeout", "AI06_TIMEOUT_TOKEN")

    def test_ai06_response_format_error_preserves_search_and_citations(self) -> None:
        self._assert_ai06_failure_preserves_research("external model response format error", "AI06_FORMAT_TOKEN")

    def test_external_failure_marks_task_blocked(self) -> None:
        self.httpd.provider = FailingProvider()
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "external-failure.txt", "content": "EXTERNAL_FAILURE_TOKEN source evidence"}],
        })
        status, _, payload = self.call("POST", "/api/research", {
            "question": "EXTERNAL_FAILURE_TOKEN", "external_allowed": True, "external_confirmed": True,
        })
        self.assertEqual(status, 503)
        self.assertFalse(payload["ok"])
        status, _, payload = self.call("GET", "/api/tasks?" + urlencode({"q": "EXTERNAL_FAILURE_TOKEN"}))
        self.assertEqual(status, 200)
        self.assertEqual(payload["tasks"][0]["status"], "blocked")

    def test_backup_and_restore_routes_return_portable_json(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "public.txt", "content": "标题：备份资料\n正文：可恢复原文。"}],
        })
        status, raw, _ = self.call("GET", "/api/backup")
        self.assertEqual(status, 200)
        backup = json.loads(raw.decode("utf-8"))
        self.assertEqual(backup["type"], "law-workbench-backup")
        status, _, payload = self.call("POST", "/api/restore", {"backup": backup})
        self.assertEqual(status, 200)
        self.assertIn("documents_added", payload["counts"])

    def test_backup_package_route_returns_zip_and_accepts_base64_restore(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "package.txt", "content": "标题：迁移包资料\n正文：PACKAGE_ROUTE_TOKEN。"}],
        })
        status, raw, _ = self.call("GET", "/api/backup?format=zip")
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"PK"))
        status, _, payload = self.call("POST", "/api/restore", {
            "backup_package_base64": base64.b64encode(raw).decode("ascii"),
        })
        self.assertEqual(status, 200)
        self.assertIn("documents_added", payload["counts"])

    def test_backup_integrity_digest_rejects_tampering_before_restore(self) -> None:
        self.call("POST", "/api/import", {
            "visibility": "public",
            "files": [{"filename": "integrity.txt", "content": "标题：完整性资料\n正文：原始正文。"}],
        })
        status, raw, _ = self.call("GET", "/api/backup")
        self.assertEqual(status, 200)
        backup = json.loads(raw.decode("utf-8"))
        self.assertEqual(backup["integrity"]["algorithm"], "sha256")
        self.assertRegex(backup["integrity"]["digest"], r"^[0-9a-f]{64}$")

        backup["documents"][0]["title"] = "篡改后的标题"
        status, _, payload = self.call("POST", "/api/restore", {"backup": backup})
        self.assertEqual(status, 400)
        self.assertIn("完整性校验失败", payload["error"])
        status, _, payload = self.call("GET", "/api/documents")
        self.assertEqual(status, 200)
        self.assertEqual([item["title"] for item in payload["documents"]], ["完整性资料"])

    def test_backup_without_integrity_digest_is_rejected(self) -> None:
        status, raw, _ = self.call("GET", "/api/backup")
        self.assertEqual(status, 200)
        backup = json.loads(raw.decode("utf-8"))
        del backup["integrity"]
        status, _, payload = self.call("POST", "/api/restore", {"backup": backup})
        self.assertEqual(status, 400)
        self.assertIn("缺少完整性校验摘要", payload["error"])

    def test_complex_research_records_matched_writing_card(self) -> None:
        status, _, payload = self.call("POST", "/api/cards", {
            "name": "行政事实审查", "content": "按争点列出证据和反方依据。",
            "issues": ["事实依据"], "confirmed": True,
        })
        self.assertEqual(status, 201)
        status, _, payload = self.call("POST", "/api/research", {
            "question": "根据本案材料，分析行政处理的事实依据和法律适用，形成一版带出处的研究意见。",
        })
        self.assertEqual(status, 200)
        s07 = next(step for step in payload["task"]["steps"] if step["id"] == "S07")
        self.assertIn("行政事实审查", s07["writing_cards"])

    def test_case_record_import_route_reports_pending_and_metadata(self) -> None:
        status, _, payload = self.call("POST", "/api/case-records/import", {
            "files": [
                {"filename": "判决.txt", "content": "标题：案例一\n案号：(2024)京01民终1号\n法院：北京市第一中级人民法院\n正文：合同解除条件。"},
                {"filename": "待补.txt", "metadata": {"title": "案例二", "case_number": "(2023)沪01民初2号"}},
            ]
        })
        self.assertEqual(status, 200)
        self.assertEqual(payload["counts"]["imported"], 1)
        self.assertEqual(payload["counts"]["pending"], 1)
        status, _, payload = self.call("GET", "/api/case-records")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["records"]), 2)
        public_record_id = next(item for item in payload["records"] if item["title"] == "案例一")["id"]
        status, raw, _ = self.call("GET", f"/api/case-records/{public_record_id}/original")
        self.assertEqual(status, 200)
        self.assertIn("标题：案例一".encode("utf-8"), raw)
        status, _, private_case = self.call("POST", "/api/cases", {"name": "原件私案"})
        self.assertEqual(status, 201)
        private_case_id = private_case["case"]["id"]
        status, _, payload = self.call("POST", "/api/case-records/import", {
            "case_id": private_case_id, "visibility": "private",
            "files": [{"filename": "private-case.txt", "content": "标题：私人原件案例\n正文：私人原件内容。"}],
        })
        self.assertEqual(status, 200)
        private_record_id = payload["items"][0]["case_record_id"]
        status, _, _ = self.call("GET", f"/api/case-records/{private_record_id}/original")
        self.assertEqual(status, 404)
        status, raw, _ = self.call("GET", f"/api/case-records/{private_record_id}/original?" + urlencode({"case_id": private_case_id}))
        self.assertEqual(status, 200)
        self.assertIn("私人原件内容".encode("utf-8"), raw)

    def test_official_historical_source_routes(self) -> None:
        status, _, response = self.call("GET", "/api/law-sources?law_name=%E5%85%AC%E5%8F%B8%E6%B3%95&on_date=2024-06-28&article=%E7%AC%AC%E4%BA%8C%E5%8D%81%E5%85%AB%E6%9D%A1")
        self.assertEqual(status, 200)
        self.assertEqual(response["source"]["status"], "blocked")
        payload = {
            "law_name": "公司法", "article": "第二十八条", "version_label": "2018年版",
            "effective_from": "2018-01-01", "effective_to": "2024-06-30",
            "text": "2018版第二十八条原文", "source_url": "https://flk.npc.gov.cn/detail2.html",
            "verified": True,
        }
        status, _, response = self.call("POST", "/api/law-sources/register", payload)
        self.assertEqual(status, 201)
        self.assertEqual(response["source"]["status"], "registered")
        status, _, response = self.call("POST", "/api/law-sources/query", {
            "law_name": "公司法", "on_date": "2024-06-28", "article": "第二十八条",
        })
        self.assertEqual(status, 200)
        self.assertEqual(response["source"]["status"], "matched")
        status, _, response = self.call("GET", "/api/law-sources?law_name=%E5%85%AC%E5%8F%B8%E6%B3%95&on_date=2024-07-03&article=%E7%AC%AC%E4%BA%8C%E5%8D%81%E5%85%AB%E6%9D%A1")
        self.assertEqual(status, 200)
        self.assertEqual(response["source"]["status"], "missing_version")


    def test_his03_soft_delete_hides_session_and_versions_preserves_snapshots(self) -> None:
        status, _, payload = self.call("POST", "/api/cases", {"name": "HIS-03"})
        self.assertEqual(status, 201)
        case_id = payload["case"]["id"]
        first = {"filename": "history.txt", "content": "title: history\n正文：HIS03_VERSION_ONE_TOKEN"}
        status, _, payload = self.call("POST", "/api/import", {"case_id": case_id, "visibility": "private", "files": [first]})
        self.assertEqual(status, 200)
        document_id = payload["items"][0]["document_id"]
        first_version_id = payload["items"][0]["version_id"]
        second = {"filename": "history.txt", "content": "title: history\n正文：HIS03_VERSION_TWO_TOKEN"}
        status, _, payload = self.call("POST", "/api/import", {"case_id": case_id, "visibility": "private", "files": [second]})
        self.assertEqual(status, 200)
        second_version_id = payload["items"][0]["version_id"]
        status, _, payload = self.call("POST", "/api/research", {"case_id": case_id, "question": "HIS03_VERSION_TWO_TOKEN"})
        self.assertEqual(status, 200)
        task_id = payload["task"]["id"]
        self.assertEqual(payload["task"]["citations"][0]["version_id"], second_version_id)

        status, _, deleted = self.call("DELETE", f"/api/documents/{document_id}/versions/{second_version_id}?case_id={case_id}")
        self.assertEqual(status, 200)
        self.assertFalse(deleted["document_deleted"])
        self.assertEqual(deleted["remaining_versions"], 1)
        status, _, docs = self.call("GET", f"/api/documents?case_id={case_id}")
        self.assertEqual(status, 200)
        self.assertEqual(docs["documents"][0]["version_id"], first_version_id)
        status, _, search = self.call("POST", "/api/search", {"q": "HIS03_VERSION_TWO_TOKEN", "case_id": case_id})
        self.assertEqual(search["status"], "no_hit")
        status, _, search = self.call("POST", "/api/search", {"q": "HIS03_VERSION_ONE_TOKEN", "case_id": case_id})
        self.assertEqual(search["status"], "matched")

        status, _, deleted = self.call("DELETE", f"/api/tasks/{task_id}?case_id={case_id}")
        self.assertEqual(status, 200)
        self.assertEqual(deleted["task"]["citations"][0]["version_id"], second_version_id)
        status, _, tasks = self.call("GET", f"/api/tasks?case_id={case_id}")
        self.assertEqual(tasks["tasks"], [])
        status, _, _ = self.call("GET", f"/api/tasks/{task_id}?case_id={case_id}")
        self.assertEqual(status, 404)

        status, _, deleted = self.call("DELETE", f"/api/documents/{document_id}/versions/{first_version_id}?case_id={case_id}")
        self.assertEqual(status, 200)
        self.assertTrue(deleted["document_deleted"])
        status, _, docs = self.call("GET", f"/api/documents?case_id={case_id}")
        self.assertEqual(docs["documents"], [])


if __name__ == "__main__":
    unittest.main()
