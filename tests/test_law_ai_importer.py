"""Tests for the optional local law_ai Law-Book adapter."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from law_ai_importer import discover_law_books, import_law_books  # noqa: E402
from storage import Storage  # noqa: E402


class LawAiImporterTests(unittest.TestCase):
    def test_imports_local_law_book_with_category_and_effective_date(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            law_book = root / "Law-Book" / "3-民法商法"
            law_book.mkdir(parents=True)
            (law_book / "公司法（2018-10-26）.md").write_text(
                "# 公司法\n\n第二十八条 公司应当依法经营。", encoding="utf-8"
            )
            (law_book / "跳过.txt").write_text("ignored", encoding="utf-8")
            source, files = discover_law_books(root)
            self.assertEqual(source, law_book.parent)
            self.assertEqual(len(files), 1)
            db = root / "data" / "workbench.sqlite3"
            storage = Storage(db)
            try:
                report = import_law_books(storage, root)
                self.assertEqual(report["discovered"], 1)
                self.assertEqual(report["imported"], 1)
                document = storage.list_documents()[0]
                self.assertEqual(document["category"], "3-民法商法")
                self.assertEqual(document["source"], "billvsme/law_ai Law-Book")
                self.assertEqual(document["effective_date"], "2018-10-26")
                self.assertEqual(storage.search("第二十八条")["status"], "matched")
            finally:
                storage.close()

    def test_dry_run_does_not_write_and_limit_is_respected(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Law-Book" / "1-宪法").mkdir(parents=True)
            for index in range(2):
                (root / "Law-Book" / "1-宪法" / f"法律{index}.md").write_text(
                    f"正文：材料 {index}", encoding="utf-8"
                )
            storage = Storage(root / "workbench.sqlite3")
            try:
                report = import_law_books(storage, root, limit=1, dry_run=True)
                self.assertEqual(report["discovered"], 1)
                self.assertEqual(report["items"][0]["status"], "planned")
                self.assertEqual(storage.list_documents(), [])
            finally:
                storage.close()


if __name__ == "__main__":
    unittest.main()
