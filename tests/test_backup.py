from pathlib import Path
import tempfile
import unittest
import sys
ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
from storage import Storage

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.source = Storage(Path(self.temp.name) / 'source.sqlite')
        self.public_case = self.source.create_case('甲案')
        self.source.import_payload({'filename':'public.txt','content':'标题：公开资料\n正文：公共原文证据。'}, visibility='public')
        self.source.import_payload({'filename':'private.txt','content':'标题：私人资料\n正文：私人原文证据。'}, case_id=self.public_case['id'], visibility='private')
        self.source.create_card('证据对照','逐争点列出证据和原文。', source='测试')

    def tearDown(self):
        self.source.close()
        self.temp.cleanup()

    def test_public_backup_excludes_private_material(self):
        backup = self.source.export_backup()
        self.assertEqual(len(backup['documents']), 1)
        self.assertEqual(backup['documents'][0]['visibility'], 'public')
        self.assertFalse(backup['contains_secrets'])
        self.assertFalse(backup['originals']['binary_included'])
        self.assertTrue(backup['documents'][0]['versions'][0]['original_path'])
        target = Storage(Path(self.temp.name) / 'target.sqlite')
        try:
            counts = target.restore_backup(backup)
            self.assertEqual(counts['documents_added'], 1)
            self.assertEqual(len(target.list_documents()), 1)
            self.assertEqual(len(target.list_cards()), 1)
        finally:
            target.close()

    def test_private_backup_requires_explicit_restore_scope(self):
        backup = self.source.export_backup(include_private=True, case_ids=[self.public_case['id']])
        self.assertEqual(len(backup['documents']), 2)
        target = Storage(Path(self.temp.name) / 'target-private.sqlite')
        try:
            counts = target.restore_backup(backup, include_private=False)
            self.assertEqual(counts['private_skipped'], 1)
            self.assertEqual(len(target.list_documents()), 1)
            counts = target.restore_backup(backup, include_private=True, case_ids=[self.public_case['id']])
            self.assertEqual(counts['documents_added'], 1)
            self.assertEqual(len(target.list_documents(self.public_case['id'])), 2)
        finally:
            target.close()

if __name__ == '__main__':
    unittest.main()
