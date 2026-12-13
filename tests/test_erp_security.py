import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from importlib.util import find_spec
from unittest.mock import patch

import auth
import secure_backup


@unittest.skipUnless(find_spec("cryptography"), "Cần python3-cryptography để kiểm tra bản sao")
class BackupTest(unittest.TestCase):
    def test_recovery_commands_without_erp_runtime(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            keyfile, folder = root / 'backup.key', root / 'archives'
            source, target = root / 'live.sqlite3', root / 'check.sqlite3'
            secure_backup.init_key(keyfile, folder)
            with closing(sqlite3.connect(source)) as db:
                auth.initialize_auth(db)
                db.execute("INSERT INTO users(username,password_hash,role) VALUES('test','fake','admin')")
                db.commit()
            archive = secure_backup.backup(source, folder, secure_backup.load_key(keyfile))
            cli = [sys.executable, '-I', '-B', secure_backup.__file__, '--key', keyfile]
            for command in (['verify', archive], ['restore', archive, target]):
                result = subprocess.run(cli + command, capture_output=True, encoding='utf-8', timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Đã', result.stdout)
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(db.execute('SELECT username FROM users').fetchone(), ('test',))

    def test_full_erp_schema_and_committed_wal(self):
        import app
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / 'live.sqlite3'
            with patch.object(app, 'ThreadingHTTPServer'):
                app.create_server(source, 0)
            key = os.urandom(32)
            with closing(sqlite3.connect(source)) as live:
                live.execute('PRAGMA journal_mode=WAL')
                live.execute("INSERT INTO users(username,password_hash,role) VALUES('before','dummy','admin')")
                live.commit()
                live.execute("INSERT INTO users(username,password_hash,role) VALUES('later','dummy','member')")
                archive = secure_backup.backup(source, folder / 'saved', key)
                live.commit()
            restored = folder / 'restored.sqlite3'
            secure_backup.restore(archive, restored, key)
            with closing(sqlite3.connect(restored)) as db:
                self.assertEqual(db.execute('SELECT username FROM users').fetchall(), [('before',)])
                self.assertEqual(db.execute('SELECT count(*) FROM legal_extra_files').fetchone(), (0,))
                from account_home_views import account_home
                admin = ('before', 'admin', '', '', '', '')
                member = ('later', 'member', '', '', '', '')
                self.assertIn('Sao lưu mã hóa', account_home(db, admin, 'fixture'))
                self.assertNotIn('Sao lưu mã hóa', account_home(db, member, 'fixture'))
            with patch.object(app, 'ThreadingHTTPServer'):
                app.create_server(restored, 0)

    def test_install_again_and_reject_lost_or_replaced_key(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            key, folder = root / 'keys' / 'backup.key', root / 'backups'
            secure_backup.init_key(key, folder)
            original = secure_backup.load_key(key)
            secure_backup.init_key(key, folder)
            self.assertEqual(original, secure_backup.load_key(key))
            key.write_bytes(os.urandom(32))
            with self.assertRaises(ValueError):
                secure_backup.init_key(key, folder)
            key.unlink()
            with self.assertRaises(ValueError):
                secure_backup.init_key(key, folder)
            self.assertFalse(key.exists())

    def test_missing_source_low_space_and_stale_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            key = os.urandom(32)
            source, folder = root / 'db.sqlite3', root / 'safe'
            with self.assertRaises(ValueError):
                secure_backup.backup(source, folder, key)
            self.assertFalse(source.exists())
            with closing(sqlite3.connect(source)) as db:
                auth.initialize_auth(db)
            with patch('shutil.disk_usage') as usage:
                usage.return_value.free = 1
                with self.assertRaises(OSError):
                    secure_backup.backup(source, folder, key)
            self.assertEqual(list(folder.iterdir()), [])
            (root / 'output-wal').touch()
            with self.assertRaises(FileExistsError):
                secure_backup.restore(source, root / 'output', key)

    def test_failure_leaves_no_plaintext_or_partial_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, folder = root / 'live.sqlite3', root / 'backups'
            with closing(sqlite3.connect(source)) as db:
                auth.initialize_auth(db)
            with patch.object(secure_backup, 'verify', side_effect=ValueError):
                with self.assertRaises(ValueError):
                    secure_backup.backup(source, folder, os.urandom(32))
            self.assertEqual(list(folder.iterdir()), [])

    def test_keep_week_and_unrelated_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            other = root / 'old.lgenc'
            other.touch()
            os.utime(other, (1, 1))
            for i in range(10):
                path = root / f'life-gift-20260101T000000Z-{i:016x}.lgenc'
                path.touch()
                os.utime(path, (100 + i, 100 + i))
            secure_backup.rotate(root, path)
            self.assertTrue(other.exists())
            self.assertEqual(len(list(root.glob('life-gift-*.lgenc'))), 7)

    def test_status_fresh_stale_and_missing(self):
        import account_home_views as views
        with tempfile.TemporaryDirectory() as temp, patch.object(views, 'BACKUP_STATUS', Path(temp)):
            self.assertIn('Chưa có thông tin', views.backup_status())
            (Path(temp) / 'attempt').touch()
            self.assertIn('Chưa xác nhận', views.backup_status())
            (Path(temp) / 'finished').touch()
            self.assertIn('chưa thành công', views.backup_status())
            (Path(temp) / 'success').touch()
            self.assertIn('khôi phục thử', views.backup_status())
            with patch('time.time', return_value=time.time() + 27 * 3600):
                self.assertIn('Quá 26 giờ', views.backup_status())

    def test_authenticated_restore_does_not_overwrite(self):
        from cryptography.exceptions import InvalidTag
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, target = root / 'live.sqlite3', root / 'restored.sqlite3'
            key = os.urandom(32)
            with closing(sqlite3.connect(source)) as db:
                auth.initialize_auth(db)
                db.execute("INSERT INTO users(username,password_hash,role) VALUES('fixture','dummy','admin')")
                db.execute("INSERT INTO sessions VALUES('test',1,9999999999)")
                db.execute('CREATE TABLE files(data BLOB)')
                db.execute('INSERT INTO files VALUES(?)', (b'private sample' * 100000,))
                db.commit()
                output = secure_backup.backup(source, root / 'archives', key)
                self.assertEqual(db.execute('SELECT count(*) FROM sessions').fetchone()[0], 1)
            self.assertNotIn(b'private sample', output.read_bytes())
            with self.assertRaises(InvalidTag):
                secure_backup.restore(output, target, os.urandom(32))
            self.assertFalse(target.exists())
            secure_backup.restore(output, target, key)
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(db.execute('SELECT length(data) FROM files').fetchone()[0], 1400000)
                self.assertEqual(db.execute('SELECT count(*) FROM sessions').fetchone()[0], 0)
            with self.assertRaises(FileExistsError):
                secure_backup.restore(output, source, key)
            raw = bytearray(output.read_bytes())
            raw[128] ^= 1
            output.write_bytes(raw)
            with self.assertRaises(InvalidTag):
                secure_backup.restore(output, root / 'bad.sqlite3', key)
            self.assertFalse((root / 'bad.sqlite3').exists())
