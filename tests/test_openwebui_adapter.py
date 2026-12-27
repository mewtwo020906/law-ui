"""Open WebUI façade acceptance tests for case, citation and external boundaries."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib import error, request


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from server import ApiHandler, LocalServer  # noqa: E402


class CountingProvider:
    def __init__(self) -> None:
        self.last_messages: list[dict] = []
        self.calls = 0

    def status(self) -> dict:
        return {"configured": True, "provider": "测试供应商", "model": "test-model"}

    def chat(self, messages: list[dict], *, max_tokens: int = 1200) -> str:
        self.calls += 1
        self.last_messages = messages
        return "外部模型答复 [passage_id:local]"


class OpenWebUIAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.token_patch = patch.dict(os.environ, {"WORKBENCH_OPENWEBUI_TOKEN": "adapter-secret"})
        self.token_patch.start()
        self.temp = tempfile.TemporaryDirectory()
        self.httpd = LocalServer(("127.0.0.1", 0), ApiHandler, db_path=Path(self.temp.name) / "adapter.sqlite")
        self.httpd.provider = CountingProvider()
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"

        self.case_a = self.httpd.storage.create_case("甲案")
        self.case_b = self.httpd.storage.create_case("乙案")
        self.httpd.storage.import_payload(
            {"filename": "甲案.txt", "content": "标题：甲案材料\n正文：OPENWEBUI_CASE_A_TOKEN。"},
            case_id=self.case_a["id"], visibility="private",
        )
        self.httpd.storage.import_payload(
            {"filename": "乙案.txt", "content": "标题：乙案材料\n正文：OPENWEBUI_CASE_B_TOKEN。"},
            case_id=self.case_b["id"], visibility="private",
        )
        self.httpd.storage.grant_case_access(self.case_a["id"], "owui-user-a", "owner")
        self.httpd.storage.grant_case_access(self.case_b["id"], "owui-user-b", "owner")

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()
        self.token_patch.stop()

    def call(self, method: str, route: str, payload: object | None = None, headers: dict[str, str] | None = None) -> tuple[int, bytes, dict | None]:
        body = None
        request_headers = dict(headers or {})
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        req = request.Request(self.base + route, data=body, headers=request_headers, method=method)
        try:
            with request.urlopen(req, timeout=3) as response:
                raw = response.read()
                return response.status, raw, json.loads(raw.decode("utf-8")) if "json" in response.headers.get("Content-Type", "") else None
        except error.HTTPError as exc:
            raw = exc.read()
            return exc.code, raw, json.loads(raw.decode("utf-8")) if "json" in exc.headers.get("Content-Type", "") else None

    def chat(self, question: str, *, case_id: str | None = None, metadata: dict | None = None,
             user_id: str = "owui-user-a", user_role: str = "member", **extra: object) -> tuple[int, dict]:
        body = {"model": "law-workbench", "messages": [{"role": "user", "content": question}]}
        if case_id is not None:
            body["metadata"] = {"case_id": case_id, "user_id": user_id, "user_role": user_role, **(metadata or {})}
        elif metadata is not None:
            body["metadata"] = metadata
        body.update(extra)
        status, _, payload = self.call("POST", "/openwebui/v1/chat/completions", body, {
            "Authorization": "Bearer adapter-secret",
            "X-OpenWebUI-User-ID": user_id,
            "X-OpenWebUI-User-Email": f"{user_id}@example.test",
            "X-OpenWebUI-User-Role": user_role,
        })
        self.assertIsNotNone(payload)
        return status, payload

    def test_models_endpoint_exposes_one_workbench_model(self) -> None:
        status, _, payload = self.call("GET", "/openwebui/v1/models", headers={"Authorization": "Bearer adapter-secret"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["object"], "list")
        self.assertEqual([item["id"] for item in payload["data"]], ["law-workbench"])

    def test_case_scoped_answer_and_citations_never_cross_cases(self) -> None:
        status, payload = self.chat("OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"], metadata={"citations": [{"passage_id": "fake"}]})
        self.assertEqual(status, 200)
        extension = payload["x_workbench"]
        self.assertEqual(extension["case_id"], self.case_a["id"])
        self.assertTrue(extension["citations"])
        self.assertTrue(all(item["case_id"] == self.case_a["id"] for item in extension["citations"]))
        self.assertNotIn("fake", json.dumps(extension, ensure_ascii=False))
        content = payload["choices"][0]["message"]["content"]
        self.assertIn("OPENWEBUI_CASE_A_TOKEN", content)
        self.assertNotIn("OPENWEBUI_CASE_B_TOKEN", content)
        self.assertEqual(payload["sources"][0]["source"]["id"], extension["citations"][0]["document_id"])
        self.assertIn("OPENWEBUI_CASE_A_TOKEN", payload["sources"][0]["document"][0])

        status, payload = self.chat("OPENWEBUI_CASE_B_TOKEN", case_id=self.case_b["id"], user_id="owui-user-b")
        self.assertEqual(status, 200)
        self.assertEqual(payload["x_workbench"]["case_id"], self.case_b["id"])
        self.assertTrue(all(item["case_id"] == self.case_b["id"] for item in payload["x_workbench"]["citations"]))
        self.assertNotIn("OPENWEBUI_CASE_A_TOKEN", payload["choices"][0]["message"]["content"])
        status, payload = self.chat("OPENWEBUI_CASE_B_TOKEN", case_id=self.case_b["id"], user_id="owui-user-a")
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "case_access_denied")

    def test_external_material_ids_must_match_current_case_preview(self) -> None:
        a_hit = self.httpd.storage.search("OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"])["hits"][0]
        b_hit = self.httpd.storage.search("OPENWEBUI_CASE_B_TOKEN", case_id=self.case_b["id"])["hits"][0]
        status, payload = self.chat(
            "OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"],
            external_allowed=True, external_confirmed=True,
            metadata={"external_material_ids": [b_hit["passage_id"]]},
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "invalid_request")
        self.assertEqual(self.httpd.provider.calls, 0)
        self.assertEqual(self.httpd.storage.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)

        status, payload = self.chat(
            "OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"],
            external_allowed=True, external_confirmed=True,
            metadata={"external_material_ids": [a_hit["passage_id"]]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(self.httpd.provider.calls, 1)
        self.assertTrue(all(item["case_id"] == self.case_a["id"] for item in payload["x_workbench"]["external_materials"]))

    def test_external_transmission_requires_confirmation_and_reviewed_list(self) -> None:
        status, payload = self.chat("OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"], external_allowed=True)
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "external_confirmation_required")
        self.assertEqual(self.httpd.provider.calls, 0)
        self.assertEqual(self.httpd.storage.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)

        status, payload = self.chat(
            "OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"],
            external_allowed=True, external_confirmed=True,
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "external_materials_required")
        self.assertEqual(self.httpd.provider.calls, 0)

        status, payload = self.chat(
            "OPENWEBUI_NO_LOCAL_MATCH", case_id=self.case_a["id"],
            external_allowed=True, external_confirmed=True,
            metadata={"external_material_ids": ["missing-passage"]},
        )
        self.assertEqual(status, 400)
        self.assertIn("可靠", payload["error"]["message"])
        self.assertEqual(self.httpd.provider.calls, 0)
        self.assertEqual(self.httpd.storage.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)

    def test_conversation_cannot_switch_case(self) -> None:
        conversation = "openwebui-conversation-1"
        status, _ = self.chat("OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"], metadata={"conversation_id": conversation})
        self.assertEqual(status, 200)
        status, payload = self.chat("OPENWEBUI_CASE_B_TOKEN", case_id=self.case_b["id"], metadata={"conversation_id": conversation}, user_id="owui-user-b")
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "conversation_case_mismatch")

    def test_same_user_can_reopen_history_but_other_user_cannot_reuse_it(self) -> None:
        conversation = "openwebui-history-user-a"
        metadata = {"conversation_id": conversation}
        status, first = self.chat("OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"], metadata=metadata)
        self.assertEqual(status, 200)
        self.assertEqual(first["x_workbench"]["case_id"], self.case_a["id"])
        self.assertEqual(first["x_workbench"]["user_id"], "owui-user-a")

        status, reopened = self.chat("OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"], metadata=metadata)
        self.assertEqual(status, 200)
        self.assertEqual(reopened["x_workbench"]["case_id"], self.case_a["id"])
        self.assertEqual(reopened["x_workbench"]["user_id"], "owui-user-a")

        status, payload = self.chat(
            "OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"], metadata=metadata, user_id="owui-user-b",
        )
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "case_access_denied")

    def test_case_list_is_filtered_for_members_and_admin(self) -> None:
        def list_cases(user_id: str, role: str = "member") -> list[str]:
            status, _, payload = self.call("GET", "/openwebui/v1/cases", headers={
                "Authorization": "Bearer adapter-secret",
                "X-OpenWebUI-User-ID": user_id,
                "X-OpenWebUI-User-Role": role,
            })
            self.assertEqual(status, 200)
            return [item["id"] for item in payload["cases"]]

        self.assertEqual(list_cases("owui-user-a"), [self.case_a["id"]])
        self.assertEqual(list_cases("owui-user-b"), [self.case_b["id"]])
        self.assertEqual(set(list_cases("owui-admin", "admin")), {self.case_a["id"], self.case_b["id"]})
        status, payload = self.chat("OPENWEBUI_CASE_A_TOKEN", case_id=self.case_a["id"], user_id="owui-admin", user_role="admin")
        self.assertEqual(status, 200)
        self.assertEqual(payload["x_workbench"]["user_id"], "owui-admin")

    def test_private_case_rejects_untrusted_or_mismatched_identity(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            status, _, payload = self.call("POST", "/openwebui/v1/chat/completions", {
                "model": "law-workbench", "messages": [{"role": "user", "content": "OPENWEBUI_CASE_A_TOKEN"}],
                "metadata": {"case_id": self.case_a["id"], "user_id": "owui-user-a"},
            })
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "identity_untrusted")

        status, _, payload = self.call("POST", "/openwebui/v1/chat/completions", {
            "model": "law-workbench", "messages": [{"role": "user", "content": "OPENWEBUI_CASE_A_TOKEN"}],
            "metadata": {"case_id": self.case_a["id"], "user_id": "owui-user-b"},
        }, {
            "Authorization": "Bearer adapter-secret", "X-OpenWebUI-User-ID": "owui-user-a",
            "X-OpenWebUI-User-Role": "member",
        })
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "identity_mismatch")

    def test_proxy_identity_requires_shared_token_and_explicit_headers(self) -> None:
        status, _, payload = self.call("GET", "/openwebui/v1/cases", headers={
            "X-OpenWebUI-User-ID": "owui-user-a",
        })
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"]["code"], "unauthorized")

        status, _, payload = self.call("GET", "/openwebui/v1/cases", headers={
            "Authorization": "Bearer wrong-token",
            "X-OpenWebUI-User-ID": "owui-user-a",
            "X-OpenWebUI-User-Role": "member",
        })
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"]["code"], "unauthorized")

        status, _, payload = self.call("GET", "/openwebui/v1/cases", headers={
            "Authorization": "Bearer adapter-secret",
            "X-Forwarded-User": "owui-user-a",
        })
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "case_identity_required")

        status, _, payload = self.call("GET", "/openwebui/v1/cases", headers={
            "Authorization": "Bearer adapter-secret",
            "X-OpenWebUI-User-ID": "owui-user-a",
            "X-OpenWebUI-User-Role": "member",
        })
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in payload["cases"]], [self.case_a["id"]])

    def test_case_membership_management_requires_admin_identity(self) -> None:
        member_headers = {
            "Authorization": "Bearer adapter-secret",
            "X-OpenWebUI-User-ID": "owui-user-a",
            "X-OpenWebUI-User-Role": "member",
        }
        status, _, payload = self.call("GET", f"/api/cases/{self.case_a['id']}/members", headers=member_headers)
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "case_members_forbidden")

        admin_headers = {
            "Authorization": "Bearer adapter-secret",
            "X-OpenWebUI-User-ID": "owui-admin",
            "X-OpenWebUI-User-Role": "admin",
        }
        status, _, payload = self.call("POST", f"/api/cases/{self.case_a['id']}/members", {
            "user_id": "owui-user-b", "role": "viewer",
        }, admin_headers)
        self.assertEqual(status, 200)
        self.assertEqual(payload["member"]["role"], "viewer")
        status, _, payload = self.call("GET", f"/api/cases/{self.case_a['id']}/members", headers=admin_headers)
        self.assertEqual(status, 200)
        self.assertEqual({row["user_id"] for row in payload["members"]}, {"owui-user-a", "owui-user-b"})

        status, _, payload = self.call("GET", "/api/cases")
        self.assertEqual(status, 200)
        self.assertEqual({row["id"] for row in payload["cases"]}, {self.case_a["id"], self.case_b["id"]})
        status, _, payload = self.call("GET", "/api/cases", headers={"Authorization": "Bearer adapter-secret"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "case_identity_required")

    def test_stream_response_keeps_workbench_extension(self) -> None:
        status, raw, payload = self.call("POST", "/openwebui/v1/chat/completions", {
            "model": "law-workbench", "stream": True,
            "messages": [{"role": "user", "content": "OPENWEBUI_CASE_A_TOKEN"}],
            "metadata": {"case_id": self.case_a["id"]},
        }, {"Authorization": "Bearer adapter-secret", "X-OpenWebUI-User-ID": "owui-user-a", "X-OpenWebUI-User-Role": "member"})
        self.assertEqual(status, 200)
        self.assertIsNone(payload)
        self.assertIn(b"data: [DONE]", raw)
        self.assertIn(b'"sources"', raw)
        self.assertIn(b"x_workbench", raw)

    def test_optional_bearer_token_is_enforced(self) -> None:
        with patch.dict("os.environ", {"WORKBENCH_OPENWEBUI_TOKEN": "adapter-secret"}):
            status, _, payload = self.call("GET", "/openwebui/v1/models")
            self.assertEqual(status, 401)
            self.assertEqual(payload["error"]["code"], "unauthorized")
            status, _, payload = self.call(
                "GET", "/openwebui/v1/models", headers={"Authorization": "Bearer adapter-secret"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(payload["data"][0]["id"], "law-workbench")


if __name__ == "__main__":
    unittest.main()
