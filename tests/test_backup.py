from pathlib import Path
import io
import json
import zipfile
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
        self.source.grant_case_access(self.public_case['id'], 'backup-user', 'owner')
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
        self.assertEqual(backup['case_members'][0]['user_id'], 'backup-user')
        target = Storage(Path(self.temp.name) / 'target-private.sqlite')
        try:
            counts = target.restore_backup(backup, include_private=False)
            self.assertEqual(counts['private_skipped'], 1)
            self.assertEqual(len(target.list_documents()), 1)
            counts = target.restore_backup(backup, include_private=True, case_ids=[self.public_case['id']])
            self.assertEqual(counts['documents_added'], 1)
            self.assertEqual(target.list_case_access(self.public_case['id'])[0]['user_id'], 'backup-user')
            self.assertEqual(len(target.list_documents(self.public_case['id'])), 2)
        finally:
            target.close()

    def test_zip_package_migrates_originals_exports_and_records_to_new_directory(self):
        imported = self.source.import_payload({
            'filename': '迁移原件.txt', 'content': '标题：迁移原件\n正文：MIGRATION_ORIGINAL_TOKEN。',
        }, visibility='public')
        task = self.source.create_task('迁移导出任务')
        record = self.source.create_export_record(task['id'])
        export_bytes = b'portable-word-export'
        export_path = self.source.resolve_export_path(record['relative_path'])
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_bytes(export_bytes)
        self.source.finish_export_record(record['id'], status='completed', file_size=len(export_bytes))

        package = self.source.create_backup_package()
        with zipfile.ZipFile(io.BytesIO(package), 'r') as archive:
            names = archive.namelist()
            self.assertIn('manifest.json', names)
            self.assertTrue(all(':' not in name and '\\' not in name for name in names))
            manifest = json.loads(archive.read('manifest.json').decode('utf-8'))
            self.assertTrue(manifest['package']['artifacts'])
            self.assertTrue(manifest['originals']['binary_included'])
            self.assertEqual(len(manifest['export_records']), 1)
            self.assertTrue(all(item['visibility'] == 'public' for item in manifest['documents']))

        target = Storage(Path(self.temp.name) / 'new-machine' / 'workbench.sqlite')
        try:
            counts = target.restore_backup_package(package)
            self.assertEqual(counts['documents_added'], 2)
            self.assertEqual(counts['export_records_added'], 1)
            restored_document = next(item for item in target.list_documents() if item['title'] == '迁移原件')
            restored_original = target.resolve_original_path(restored_document['original_path'])
            self.assertEqual(restored_original.read_text(encoding='utf-8'), '标题：迁移原件\n正文：MIGRATION_ORIGINAL_TOKEN。')
            restored_record = target.list_export_records()[0]
            self.assertEqual(restored_record['status'], 'completed')
            self.assertEqual(target.resolve_export_path(restored_record['relative_path']).read_bytes(), export_bytes)
        finally:
            target.close()

if __name__ == '__main__':
    unittest.main()
