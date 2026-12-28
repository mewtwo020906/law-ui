"""Contract tests for the local SQLite repository."""

from __future__ import annotations

import tempfile
import base64
import hashlib
import io
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from storage import Storage, extract_bytes  # noqa: E402


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.store = Storage(Path(self.temp.name) / "workbench.sqlite")
        self.public = self.store.create_case("公开资料")
        self.private = self.store.create_case("甲案")

    def tearDown(self) -> None:
        self.store.close()
        self.temp.cleanup()

    def test_imports_text_with_locator_and_searches_case_scope(self) -> None:
        imported = self.store.import_payload({
            "filename": "解除.txt",
            "content": "标题：合同解除通知\n类别：法条\n来源：测试来源\n正文：甲方可以在对方违约时解除合同。",
        }, case_id=self.private["id"], visibility="private")
        self.assertEqual(imported["status"], "imported")
        docs = self.store.list_documents(self.private["id"])
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["title"], "合同解除通知")
        hit = self.store.search("解除合同", case_id=self.private["id"])
        self.assertEqual(hit["status"], "matched")
        self.assertEqual(hit["hits"][0]["document_id"], imported["document_id"])
        other = self.store.create_case("乙案")
        self.store.import_payload({"filename": "other.txt", "content": "甲方可以解除合同。"}, case_id=other["id"], visibility="private")
        self.assertEqual(len(self.store.search("解除合同", case_id=self.private["id"])["hits"]), 1)

    def test_search_compacts_spaces_between_cjk_characters(self) -> None:
        self.store.import_payload({
            "filename": "word-layout.txt",
            "content": "标题：Word 资料\n正文：开 题 报 告 中 的 原 文。",
        })
        result = self.store.search("开题报告")
        self.assertEqual(result["status"], "matched")
        self.assertTrue(result["hits"])

    def test_duplicate_source_is_idempotent_and_updates_create_versions(self) -> None:
        item = {"filename": "same.txt", "content": "标题：同一来源\n来源：测试\n正文：第一版"}
        first = self.store.import_payload(item, case_id=self.private["id"], visibility="private")
        duplicate = self.store.import_payload(item, case_id=self.private["id"], visibility="private")
        self.assertEqual(first["status"], "imported")
        self.assertEqual(duplicate["status"], "duplicate")
        updated = self.store.import_payload({"filename": "same.txt", "content": "标题：同一来源\n来源：测试\n正文：第二版"}, case_id=self.private["id"], visibility="private")
        self.assertEqual(updated["status"], "versioned")
        self.assertEqual(updated["document_id"], first["document_id"])

    def test_document_list_shows_only_latest_public_version(self) -> None:
        item = {"filename": "public.txt", "content": "标题：公开材料\n正文：第一版"}
        first = self.store.import_payload(item, visibility="public")
        self.store.import_payload({"filename": "public.txt", "content": "标题：公开材料\n正文：第二版"}, visibility="public")
        documents = self.store.list_documents()
        rows = [row for row in documents if row["id"] == first["document_id"]]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["version_no"], 2)

    def test_task_progress_and_external_flags_round_trip(self) -> None:
        task = self.store.create_task("分析合同解除条件", case_id=self.private["id"], external_allowed=True, external_confirmed=True)
        self.assertTrue(task["external_allowed"])
        self.assertTrue(task["external_confirmed"])
        finished = self.store.finish_task(task["id"], answer="待核实", citations=[], error="缺少法源")
        self.assertEqual(finished["status"], "completed")
        self.assertEqual(finished["error"], "缺少法源")
        self.assertTrue(all(step["status"] == "blocked" for step in finished["steps"]))
        self.assertEqual(self.store.list_tasks("解除", self.private["id"])[0]["id"], task["id"])

    def test_no_hit_is_explicit(self) -> None:
        result = self.store.search("完全不存在的资料", case_id=self.private["id"])
        self.assertEqual(result["status"], "no_hit")
        self.assertEqual(result["hits"], [])

    def test_scanned_pdf_requires_ocr_and_is_not_stored(self) -> None:
        try:
            import fitz
        except ImportError:
            self.skipTest("requires PyMuPDF to create a scanned PDF fixture")
        document = fitz.open()
        document.new_page()
        raw = document.tobytes()
        document.close()
        with self.assertRaisesRegex(ValueError, "文字层.*OCR"):
            self.store.import_file("scanned.pdf", raw, visibility="public")
        self.assertEqual(self.store.list_documents(), [])

    def test_empty_text_reports_a_specific_body_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "没有可检索的正文"):
            self.store.import_payload({"filename": "empty.txt", "content": "  \n\t"})

    def test_text_pdf_still_imports_with_page_locator(self) -> None:
        try:
            import fitz
        except ImportError:
            self.skipTest("requires PyMuPDF to create a text PDF fixture")
        document = fitz.open()
        document.new_page().insert_text((72, 72), "TEXT_PDF_LOCATOR_TOKEN")
        raw = document.tobytes()
        document.close()
        imported = self.store.import_file("text.pdf", raw, visibility="public")
        self.assertEqual(imported["status"], "imported")
        result = self.store.search("TEXT_PDF_LOCATOR_TOKEN")
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["hits"][0]["page"], 1)

    def test_original_bytes_are_saved_with_metadata_and_survive_reopen(self) -> None:
        raw = "标题：原件保存\n正文：原始字节需要保留。".encode("utf-8")
        imported = self.store.import_file("材料目录/原件.txt", raw, visibility="public")
        self.assertEqual(imported["original_size"], len(raw))
        self.assertEqual(imported["original_sha256"], hashlib.sha256(raw).hexdigest())
        original_path = self.store.resolve_original_path(imported["original_path"])
        self.assertEqual(original_path.read_bytes(), raw)
        document = self.store.list_documents()[0]
        self.assertEqual(document["original_path"], imported["original_path"])
        self.assertEqual(document["versions"][0]["original_sha256"], imported["original_sha256"])
        database_path = self.store.path
        self.store.close()
        self.store = Storage(database_path)
        reopened = self.store.get_document_original(imported["document_id"], imported["version_id"])
        self.assertEqual(self.store.resolve_original_path(reopened["original_path"]).read_bytes(), raw)
        with self.assertRaisesRegex(ValueError, "原始文件路径无效"):
            self.store.resolve_original_path("../outside.txt")

    def test_pending_case_with_raw_bytes_keeps_original_sidecar(self) -> None:
        raw = b" \n\t"
        imported = self.store.import_case_payload({
            "filename": "待补.bin", "content_base64": base64.b64encode(raw).decode("ascii"),
            "metadata": {"title": "带原件的待补案例"},
        })
        self.assertEqual(imported["status"], "pending")
        self.assertEqual(imported["original_size"], len(raw))
        self.assertEqual(self.store.resolve_original_path(imported["original_path"]).read_bytes(), raw)
        record = self.store.list_case_records()[0]
        self.assertEqual(record["original_sha256"], hashlib.sha256(raw).hexdigest())

    def test_export_records_persist_status_and_case_scope(self) -> None:
        task = self.store.create_task("export record task", case_id=self.private["id"])
        record = self.store.create_export_record(task["id"], self.private["id"])
        self.assertEqual(record["status"], "pending")
        completed = self.store.finish_export_record(
            record["id"], status="completed", file_size=123,
            citations_count=2, warnings=["待核实内容需要人工复核"],
        )
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["file_size"], 123)
        self.assertEqual(completed["warnings"], ["待核实内容需要人工复核"])
        self.assertEqual(self.store.list_export_records(), [])
        listed = self.store.list_export_records(self.private["id"], task["id"])
        self.assertEqual([item["id"] for item in listed], [record["id"]])
        self.assertEqual(self.store.get_export_record(record["id"], self.private["id"])["task_id"], task["id"])
        failed = self.store.create_export_record(task["id"], self.private["id"])
        self.store.finish_export_record(failed["id"], status="failed", error="writer failed")
        self.assertEqual(self.store.get_export_record(failed["id"], self.private["id"])["error"], "writer failed")
        database_path = self.store.path
        self.store.close()
        self.store = Storage(database_path)
        reopened = self.store.get_export_record(record["id"], self.private["id"])
        self.assertEqual(reopened["status"], "completed")
        self.assertEqual(reopened["relative_path"], f"{record['id']}/{record['filename']}")

    def test_private_tasks_are_scoped_to_the_selected_case(self) -> None:
        task = self.store.create_task("甲案内部问题", case_id=self.private["id"])
        self.assertIsNone(self.store.get_task(task["id"]))
        self.assertIsNone(self.store.get_task(task["id"], "case_other"))
        self.assertEqual(self.store.get_task(task["id"], self.private["id"])["id"], task["id"])
        self.assertEqual(self.store.list_tasks(case_id=self.private["id"])[0]["id"], task["id"])

    def test_task_history_filters_by_keyword_and_creation_date(self) -> None:
        early = self.store.create_task("HIS01 early keyword", case_id=self.private["id"])
        late = self.store.create_task("HIS01 late keyword", case_id=self.private["id"])
        with self.store.db:
            self.store.db.execute("UPDATE tasks SET created_at=? WHERE id=?", ("2025-01-10T10:00:00+00:00", early["id"]))
            self.store.db.execute("UPDATE tasks SET created_at=? WHERE id=?", ("2025-02-10T10:00:00+00:00", late["id"]))
        january = self.store.list_tasks("HIS01", self.private["id"], "2025-01-01", "2025-01-31")
        self.assertEqual([task["id"] for task in january], [early["id"]])
        february = self.store.list_tasks("HIS01", self.private["id"], "2025-02-10", "2025-02-10")
        self.assertEqual([task["id"] for task in february], [late["id"]])
        with self.assertRaises(ValueError):
            self.store.list_tasks(case_id=self.private["id"], created_from="2025-03-01", created_to="2025-02-01")
        with self.assertRaises(ValueError):
            self.store.list_tasks(case_id=self.private["id"], created_from="not-a-date")

    def test_writing_cards_are_stored_without_case_facts(self) -> None:
        card = self.store.create_card("争点对照", "逐争点列出证据、原文和缺口。", "用户确认范文",
                                      applicable_document="研究报告", issues=["事实依据"],
                                      steps=["列出证据"], forbidden=["把缺证据写成已证事实"], confirmed=True)
        self.assertEqual(self.store.list_cards()[0]["id"], card["id"])
        self.assertTrue(card["confirmed"])
        self.assertIn("逐争点对照本案证据与原文段，缺证据明确标注", card["steps"])
        self.assertEqual(self.store.match_cards("研究报告事实依据")[0]["id"], card["id"])

    def test_task_accepts_actual_research_steps(self) -> None:
        steps = [{"id": "S00", "name": "识别任务和案件边界", "status": "pending", "reason": "按问题调度"}]
        task = self.store.create_task("简单查询", steps=steps)
        self.assertEqual(task["steps"], steps)

    def test_docx_import_has_standard_library_fallback(self) -> None:
        output = io.BytesIO()
        document_xml = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body><w:p><w:r><w:t>macOS Word 原文检索测试</w:t></w:r></w:p></w:body>
        </w:document>'''.encode("utf-8")
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("word/document.xml", document_xml)
        with patch.dict(sys.modules, {"docx": None}):
            metadata, body, file_format = extract_bytes("mac-test.docx", output.getvalue())
        self.assertEqual(file_format, "docx")
        self.assertEqual(metadata["title"], "mac-test")
        self.assertIn("macOS Word 原文检索测试", body)

    def test_concurrent_imports_are_serialised(self) -> None:
        failures: list[Exception] = []

        def worker(index: int) -> None:
            try:
                self.store.import_payload({"filename": f"{index}.txt", "content": f"标题：资料{index}\n正文：独立正文{index}"})
            except Exception as exc:  # pragma: no cover - assertion below reports it
                failures.append(exc)

        threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=3)
        self.assertEqual(failures, [])
        self.assertEqual(len(self.store.list_documents()), 8)


if __name__ == "__main__":
    unittest.main()
