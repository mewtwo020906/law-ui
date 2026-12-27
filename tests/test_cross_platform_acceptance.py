"""Windows and macOS target-deployment acceptance fixtures.

The OS-specific tests use the same reverse-proxy identity contract as the
Open WebUI Pipe. They run on the matching target OS and remain skipped on the
other platform. The migration test runs everywhere because the ZIP format is
intentionally shared by Windows and macOS.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch
from urllib import error, request


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
PLATFORM = ROOT / "platform"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

from server import ApiHandler, LocalServer  # noqa: E402
from storage import Storage  # noqa: E402
import package as package_builder  # noqa: E402


class AcceptanceProvider:
    def status(self) -> dict:
        return {"configured": True, "provider": "acceptance", "model": "acceptance-model"}

    def chat(self, messages: list[dict], *, max_tokens: int = 1200) -> str:
        return "目标部署登录权限验收通过"


class TargetDeploymentAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory_fixture = json.loads(
            (ROOT / "tests" / "fixtures" / "openwebui_directory_group.json").read_text(encoding="utf-8")
        )
        self.directory_members = list(self.directory_fixture["members"])
        self.assertEqual(self.directory_fixture["expected_grant"]["principal_type"], "group")
        self.assertEqual(self.directory_fixture["expected_grant"]["permission"], "read")
        self.assertNotIn("user_grant", self.directory_fixture)
        self.assertNotIn(self.directory_fixture["unauthorized_member"], self.directory_members)
        self.token_patch = patch.dict(os.environ, {"WORKBENCH_OPENWEBUI_TOKEN": "target-acceptance-token"})
        self.token_patch.start()
        self.temp = tempfile.TemporaryDirectory(prefix="workbench-target-acceptance-")
        self.httpd = LocalServer(("127.0.0.1", 0), ApiHandler, db_path=Path(self.temp.name) / "target.sqlite")
        self.httpd.provider = AcceptanceProvider()
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"

        self.case_a = self.httpd.storage.create_case("目录组甲案")
        self.case_b = self.httpd.storage.create_case("目录组乙案")
        self.httpd.storage.import_payload(
            {"filename": "directory-a.txt", "content": "目录甲材料 DIRECTORY_A_TOKEN"},
            case_id=self.case_a["id"], visibility="private",
        )
        self.httpd.storage.import_payload(
            {"filename": "directory-b.txt", "content": "目录乙材料 DIRECTORY_B_TOKEN"},
            case_id=self.case_b["id"], visibility="private",
        )
        self.httpd.storage.grant_case_access(self.case_a["id"], self.directory_members[0], "owner")
        self.httpd.storage.grant_case_access(self.case_b["id"], self.directory_members[1], "owner")

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()
        self.token_patch.stop()

    def call(self, method: str, route: str, payload: object | None = None, *, user_id: str, role: str = "user") -> tuple[int, dict]:
        body = None
        headers = {
            "Authorization": "Bearer target-acceptance-token",
            "X-OpenWebUI-User-ID": user_id,
            "X-OpenWebUI-User-Email": f"{user_id}@directory.example.test",
            "X-OpenWebUI-User-Role": role,
        }
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(self.base + route, data=body, headers=headers, method=method)
        try:
            with request.urlopen(req, timeout=3) as response:
                raw = response.read()
                return response.status, json.loads(raw.decode("utf-8"))
        except error.HTTPError as exc:
            raw = exc.read()
            return exc.code, json.loads(raw.decode("utf-8"))

    def assert_directory_permissions(self) -> None:
        status, payload = self.call("GET", "/openwebui/v1/cases", user_id=self.directory_members[0])
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in payload["cases"]], [self.case_a["id"]])

        status, payload = self.call("GET", "/openwebui/v1/cases", user_id=self.directory_members[1])
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in payload["cases"]], [self.case_b["id"]])

        status, payload = self.call(
            "GET", "/openwebui/v1/cases", user_id=self.directory_fixture["unauthorized_member"],
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["cases"], [])

        body = {
            "model": "law-workbench",
            "messages": [{"role": "user", "content": "DIRECTORY_A_TOKEN"}],
            "metadata": {"case_id": self.case_a["id"], "user_id": self.directory_members[1]},
        }
        status, payload = self.call("POST", "/openwebui/v1/chat/completions", body, user_id=self.directory_members[1])
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "case_access_denied")

        body["metadata"]["user_id"] = self.directory_members[0]
        status, payload = self.call("POST", "/openwebui/v1/chat/completions", body, user_id=self.directory_members[0])
        self.assertEqual(status, 200)
        self.assertEqual(payload["x_workbench"]["user_id"], self.directory_members[0])
        self.assertEqual(payload["x_workbench"]["case_id"], self.case_a["id"])

    @unittest.skipUnless(os.name == "nt", "Windows target acceptance")
    def test_windows_directory_login_and_case_permissions(self) -> None:
        self.assert_directory_permissions()

    @unittest.skipUnless(sys.platform == "darwin", "macOS target acceptance")
    def test_macos_directory_login_and_case_permissions(self) -> None:
        self.assert_directory_permissions()

    def test_cross_platform_migration_preserves_permissions_originals_and_exports(self) -> None:
        source_dir = Path(self.temp.name) / "source"
        source = Storage(source_dir / "workbench.sqlite3")
        try:
            case = source.create_case("换机权限案件")
            source.grant_case_access(case["id"], self.directory_members[0], "owner")
            source.import_payload(
                {"filename": "换机原始资料.txt", "content": "原始文件 CROSS_PLATFORM_ORIGINAL"},
                case_id=case["id"], visibility="private",
            )
            task = source.create_task("换机导出记录")
            record = source.create_export_record(task["id"])
            export_bytes = b"cross-platform-export"
            export_path = source.resolve_export_path(record["relative_path"])
            export_path.parent.mkdir(parents=True, exist_ok=True)
            export_path.write_bytes(export_bytes)
            source.finish_export_record(record["id"], status="completed", file_size=len(export_bytes))
            package = source.create_backup_package(include_private=True, case_ids=[case["id"]])
        finally:
            source.close()

        # Exercise both bundle targets against the same portable migration
        # package. Path assertions ensure no Windows drive or macOS absolute
        # path leaks into the archive.
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            names = archive.namelist()
            self.assertTrue(all("\\" not in name and not Path(name).is_absolute() for name in names))

        for target in ("windows", "macos"):
            with tempfile.TemporaryDirectory(prefix=f"workbench-{target}-restore-") as folder:
                target_storage = Storage(Path(folder) / "workbench.sqlite3")
                try:
                    counts = target_storage.restore_backup_package(
                        package, include_private=True, case_ids=[case["id"]],
                    )
                    self.assertEqual(counts["case_members_added"], 1)
                    self.assertEqual(counts["export_records_added"], 1)
                    restored_case = target_storage.list_cases(self.directory_members[0], "user")
                    self.assertEqual([item["name"] for item in restored_case], ["换机权限案件"])
                    document = target_storage.list_documents(case["id"])[0]
                    original = target_storage.resolve_original_path(document["original_path"])
                    self.assertIn("CROSS_PLATFORM_ORIGINAL", original.read_text(encoding="utf-8"))
                    export = target_storage.list_export_records()[0]
                    self.assertEqual(target_storage.resolve_export_path(export["relative_path"]).read_bytes(), export_bytes)
                finally:
                    target_storage.close()

                bundle = package_builder.build_bundle(target, Path(folder) / "bundle")
                self.assertTrue(bundle.is_file())


if __name__ == "__main__":
    unittest.main()
