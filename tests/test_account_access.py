import sqlite3
import unittest
from contextlib import closing

import auth
from account_access_views import account_access_page


class AccountAccessTest(unittest.TestCase):
    def test_lock_revokes_sessions_and_keeps_registration_separate(self):
        password = 'access-fixture-only'
        with closing(sqlite3.connect(':memory:')) as db:
            auth.initialize_auth(db)
            for username, role, active in (
                ('admin-main', 'admin', True),
                ('admin-spare', 'admin', True),
                ('employee', 'member', True),
                ('applicant', 'member', False),
            ):
                auth.add_user(db, username, password, role, active=active, profile=(username, 'qc', 'Kiểm thử'))
            token = auth.login(db, 'employee', password)
            admin = ('admin-main', 'admin', '', 'Quản trị', 'qc', '')
            self.assertNotIn('value="applicant"', account_access_page(db, admin, 'test-token'))
            self.assertNotIn('value="admin-main"', account_access_page(db, admin, 'test-token'))
            self.assertIsNotNone(auth.session_user(db, token))
            with self.assertRaises(PermissionError):
                auth.set_account_lock(db, 'employee', 'admin-spare', 'lock', 'Lý do kiểm thử')
            with self.assertRaises(ValueError):
                auth.set_account_lock(db, 'admin-main', 'admin-main', 'lock', 'Lý do kiểm thử')
            with self.assertRaises(ValueError):
                auth.set_account_lock(db, 'admin-main', 'applicant', 'restore', 'Lý do kiểm thử')
            with self.assertRaises(ValueError):
                auth.set_account_lock(db, 'admin-main', 'employee', 'lock', '')

            auth.set_account_lock(db, 'admin-main', 'employee', 'lock', 'Kết thúc công việc')
            self.assertIsNone(auth.session_user(db, token))
            self.assertIsNone(auth.login(db, 'employee', password))
            with self.assertRaises(auth.PendingApproval):
                auth.login(db, 'applicant', password)
            self.assertEqual([member[0] for member in auth.members(db)], ['applicant'])
            self.assertNotIn('value="employee"', account_access_page(db, admin, 'test-token'))
            locked_page = account_access_page(db, admin, 'test-token', view='locked')
            self.assertIn('value="employee"', locked_page)
            self.assertIn('Kết thúc công việc', locked_page)
            self.assertIn('value="restore"', locked_page)
            with self.assertRaises(ValueError):
                auth.update_member(db, 'employee', ('Nhân viên đã khóa', 'qc', 'Kiểm thử'), '', approve=True)
            self.assertEqual(db.execute("SELECT active,locked FROM users WHERE username='employee'").fetchone(), (0, 1))

            auth.set_account_lock(db, 'admin-main', 'employee', 'restore', 'Quay lại làm việc')
            self.assertIsNone(auth.session_user(db, token))
            self.assertIsNotNone(auth.login(db, 'employee', password))
            self.assertEqual(db.execute("""SELECT actor,action,reason FROM account_lock_events
                                           WHERE username='employee' ORDER BY id""").fetchall(), [
                ('admin-main', 'lock', 'Kết thúc công việc'),
                ('admin-main', 'restore', 'Quay lại làm việc'),
            ])
            auth.set_account_lock(db, 'admin-main', 'admin-spare', 'lock', 'Đóng tài khoản dự phòng')
            with self.assertRaises(PermissionError):
                auth.set_account_lock(db, 'admin-spare', 'employee', 'lock', 'Lý do kiểm thử')
            self.assertEqual(db.execute("SELECT count(*) FROM users WHERE role='admin' AND active=1").fetchone()[0], 1)

    def test_migrating_legacy_status_preserves_waiting_registration(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("""
                CREATE TABLE users (id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,
                                    role TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1);
                INSERT INTO users(username,password_hash,role,active) VALUES ('pending','fixture','member',0);
            """)
            auth.initialize_auth(db)
            auth.initialize_auth(db)
            self.assertEqual(db.execute("SELECT active,locked FROM users WHERE username='pending'").fetchone(), (0, 0))
            self.assertEqual([member[0] for member in auth.members(db)], ['pending'])
