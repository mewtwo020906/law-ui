from pathlib import Path
import base64
import tempfile
import sys
import unittest
ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
from storage import Storage

class CaseImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Storage(Path(self.temp.name) / 'cases.sqlite')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_full_case_metadata_body_locator_and_deduplication(self):
        item = {
            'filename': '判决.txt',
            'content': '标题：合同解除判决\n案号：(2024)京01民终123号\n法院：北京市第一中级人民法院\n裁判日期：2024年6月28日\n来源：人民法院案例库\n原链接：https://example.test/case\n正文：甲方可以在违约时解除合同。',
        }
        first = self.store.import_case_payload(item)
        self.assertEqual(first['status'], 'imported')
        self.assertEqual(first['body_status'], 'full')
        records = self.store.list_case_records()
        self.assertEqual(records[0]['case_number'], '(2024)京01民终123号')
        self.assertEqual(records[0]['court'], '北京市第一中级人民法院')
        self.assertEqual(self.store.search('解除合同')['hits'][0]['case_number'], '(2024)京01民终123号')
        duplicate = self.store.import_case_payload(item)
        self.assertEqual(duplicate['status'], 'duplicate')

    def test_summary_and_link_only_are_explicitly_marked(self):
        summary = self.store.import_case_payload({
            'filename': '摘要.txt', 'is_summary': True,
            'metadata': {'title': '某案摘要', 'case_number': '(2023)沪01民终2号', 'court': '上海市第一中级人民法院'},
            'content': '本案摘要只记载争议焦点。',
        })
        self.assertEqual(summary['body_status'], 'summary')
        hit = self.store.search('争议焦点')['hits'][0]
        self.assertEqual(hit['body_status'], 'summary')
        self.assertIn('摘要', hit['verification'])
        pending = self.store.import_case_payload({
            'filename': '待补.json', 'metadata': {'title': '待补正文案例', 'case_number': '(2022)粤01民初8号', 'url': 'https://example.test/pending'},
        })
        self.assertEqual(pending['status'], 'pending')
        self.assertIsNone(pending['document_id'])
        self.assertEqual(len(self.store.search('待补正文案例')['hits']), 0)

    def test_metadata_only_refresh_does_not_discard_full_text(self):
        full = self.store.import_case_payload({
            'filename': 'full.txt', 'content': '标题：同一案件\n案号：(2024)京01民终7号\n正文：解除合同应有依据。',
        })
        pending = self.store.import_case_payload({
            'filename': 'link.json', 'metadata': {
                'title': '同一案件', 'case_number': '(2024)京01民终7号',
                'url': 'https://example.test/full',
            },
        })
        self.assertEqual(pending['case_record_id'], full['case_record_id'])
        self.assertEqual(self.store.list_case_records()[0]['body_status'], 'full')
        self.assertTrue(self.store.search('解除合同')['hits'])

    def test_summary_metadata_is_searchable_but_marked_for_verification(self):
        imported = self.store.import_case_payload({
            'filename': 'summary.json',
            'metadata': {'title': '摘要案例', 'summary': '摘要指出举证责任由主张方承担。'},
        })
        self.assertEqual(imported['body_status'], 'summary')
        hit = self.store.search('举证责任')['hits'][0]
        self.assertIn('摘要', hit['verification'])

    def test_private_pending_record_creates_case_scope(self):
        imported = self.store.import_case_payload(
            {'filename': 'link.txt', 'metadata': {'title': '私人待补案例'}},
            case_id='case_private', visibility='private',
        )
        self.assertEqual(imported['status'], 'pending')
        self.assertEqual(self.store.list_cases()[0]['id'], 'case_private')
        self.assertEqual(self.store.list_case_records('case_private')[0]['case_id'], 'case_private')

    def test_scanned_pdf_is_rejected_in_case_import(self):
        try:
            import fitz
        except ImportError:
            self.skipTest('requires PyMuPDF to create a scanned PDF fixture')
        document = fitz.open()
        document.new_page()
        raw = document.tobytes()
        document.close()
        with self.assertRaisesRegex(ValueError, '文字层.*OCR'):
            self.store.import_case_payload({
                'filename': 'scanned-case.pdf',
                'content_base64': base64.b64encode(raw).decode('ascii'),
            })
        self.assertEqual(self.store.list_case_records(), [])

    def test_case_metadata_moves_with_backup(self):
        self.store.import_case_payload({"filename": "case.txt", "content": "标题：可迁移案例\n案号：(2024)京01民终9号\n正文：原文。"})
        backup = self.store.export_backup()
        self.assertEqual(len(backup["case_records"]), 1)
        target = Storage(Path(self.temp.name) / "target.sqlite")
        try:
            target.restore_backup(backup)
            self.assertEqual(target.list_case_records()[0]["case_number"], "(2024)京01民终9号")
        finally:
            target.close()

if __name__ == '__main__':
    unittest.main()
