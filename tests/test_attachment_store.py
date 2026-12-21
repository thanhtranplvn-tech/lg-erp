import io
import os
from pathlib import Path
from contextlib import closing
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import attachment_store as store
import storage_views
import storage_migrate
from avatars import display_photo


class AttachmentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'source.db'
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY);
            CREATE TABLE workplace_task_files(id INTEGER PRIMARY KEY, file_name TEXT, file_data BLOB);
            CREATE TABLE legal_document_versions(id INTEGER PRIMARY KEY, content BLOB);
        """)
        store.initialize(self.db)
        store.initialize(self.db)

    def test_check_restored_copy_verifies_objects_and_references(self):
        with self.db:
            key = store.put(self.db, b'x' * 2048)
            self.db.execute('INSERT INTO legal_document_versions VALUES (1,?)', (key,))
        self.assertEqual(store.check_restored_copy(self.path), (1, 1))
        with self.db:
            self.db.execute('UPDATE attachment_objects SET refs=2')
        with self.assertRaises(sqlite3.IntegrityError):
            store.check_restored_copy(self.path)

    def test_cross_module_dedup_update_and_last_delete(self):
        db = self.db
        raw = b'%PDF-1.4' + b'abc' * 8192
        with db:
            key = store.put(db, memoryview(raw))
            db.execute('INSERT INTO workplace_task_files VALUES(1,?,?)', ('A.pdf', key))
            db.execute('INSERT INTO legal_document_versions VALUES(2,?)', (store.put(db, raw),))
            db.execute("INSERT INTO workplace_task_files SELECT 3,'C.pdf',file_data FROM workplace_task_files")
        refs, codec, size = db.execute('SELECT refs,codec,length(payload) FROM attachment_objects').fetchone()
        self.assertEqual((refs, codec), (3, 'zlib'))
        self.assertLess(size, len(raw))
        store.verify(db)
        with db:
            db.execute('DELETE FROM workplace_task_files WHERE id=1')
            db.execute('UPDATE workplace_task_files SET file_data=NULL WHERE id=3')
        self.assertEqual(store.load(db, key), raw)
        self.assertEqual(db.execute('SELECT refs FROM attachment_objects').fetchone(), (1,))
        with db:
            db.execute('DELETE FROM legal_document_versions')
        self.assertEqual(db.execute('SELECT count(*) FROM attachment_objects').fetchone()[0], 0)
        with self.assertRaises(sqlite3.DataError):
            store.load(db, key)

    def test_raw_small_and_transaction_rollback(self):
        raw = os.urandom(4096)
        db = self.db
        for data in (None, b'', b'123', b'1' * 1023):
            self.assertEqual(store.load(db, store.put(db, data)), data)
        with self.assertRaises(TypeError):
            store.put(db, 1)
        with self.assertRaises(sqlite3.IntegrityError), db:
            db.execute('INSERT INTO legal_document_versions VALUES(1,?)', (store.put(db, raw),))
            db.execute('INSERT INTO legal_document_versions VALUES(2,999999)')
        self.assertEqual(db.execute('SELECT count(*) FROM attachment_objects').fetchone()[0], 0)
        with db:
            key = store.put(db, raw)
            db.execute('INSERT INTO legal_document_versions VALUES(1,?)', (key,))
        self.assertEqual(db.execute('SELECT codec FROM attachment_objects').fetchone()[0], 'raw')
        self.assertEqual(store.load(db, key), raw)
        with db:
            db.execute("UPDATE attachment_objects SET payload=zeroblob(4096)")
        with self.assertRaises(sqlite3.DataError):
            store.load(db, key)

    def test_legacy_export_reversible_and_no_overwrite(self):
        raw = (b'%PDF-1.7 signed snapshot ' * 20000)
        with self.db:
            self.db.execute('INSERT INTO workplace_task_files VALUES(1,?,?)', ('contract.pdf', raw))
            self.db.execute('INSERT INTO legal_document_versions VALUES(2,?)', (raw,))
        before = self.path.read_bytes()
        dest = self.path.with_name('compact.db')
        restored = self.path.with_name('restored.db')
        self.assertEqual(storage_migrate.export(self.path, dest), 2)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertLess(dest.stat().st_size, len(before))
        with self.assertRaises(ValueError):
            storage_migrate.export(self.path, dest)
        with closing(sqlite3.connect(dest)) as db:
            store.verify(db)
            self.assertEqual(store.convert(db), 0)
            key = db.execute('SELECT content FROM legal_document_versions').fetchone()[0]
            self.assertEqual(store.load(db, key), raw)
            self.assertEqual(db.execute('SELECT refs FROM attachment_objects').fetchone(), (2,))
        self.assertEqual(storage_migrate.export(dest, restored, restore=True), 2)
        with closing(sqlite3.connect(restored)) as db:
            self.assertEqual(db.execute('SELECT file_name,file_data FROM workplace_task_files').fetchone(),
                             ('contract.pdf', raw))
            self.assertEqual(db.execute('SELECT content FROM legal_document_versions').fetchone()[0], raw)
            store.verify(db)

    def test_alert_thresholds_and_private_aggregate(self):
        admin = ('admin', 'admin', '', '', '', '')
        staff = ('staff', 'member', '', '', 'sales', '')
        for used, level in [(69, 0), (70, 70), (84, 70), (85, 85), (94, 85), (95, 95), (100, 95)]:
            with patch('storage_views.shutil.disk_usage', return_value=SimpleNamespace(used=used, free=100-used)):
                self.assertEqual(storage_views.capacity(self.db)[1], level)
                self.assertEqual(storage_views.indicator(self.db, staff, detail=True), '')
                self.assertEqual(bool(storage_views.indicator(self.db, admin)), bool(level))
                panel = storage_views.indicator(self.db, admin, detail=True)
                self.assertIn(f'disk-{level}', panel)
                self.assertNotIn(str(self.path), panel)

    def test_large_display_photo_only(self):
        from PIL import Image, features
        if not features.check('webp'):
            self.skipTest('Pillow without WebP')
        buffer = io.BytesIO()
        Image.new('RGB', (1280, 960), 'white').save(buffer, format='PNG', compress_level=0)
        raw = buffer.getvalue()
        mime, data = display_photo(('portrait.png', raw), 'Ảnh', 800)
        self.assertEqual(mime, 'image/webp')
        with Image.open(io.BytesIO(data)) as img:
            self.assertEqual(img.size, (800, 600))
        self.assertLess(len(data), len(raw))
        with self.db:
            ref = store.put(self.db, raw)
            self.db.execute('INSERT INTO legal_document_versions VALUES(1,?)', (ref,))
        self.assertEqual(store.load(self.db, ref), raw)
