import sqlite3
import unittest

import account_removal as removal
import auth


class AccountRemovalTest(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=ON')
        auth.initialize_auth(db)
        with db:
            db.executemany("""INSERT INTO users(username,password_hash,role,full_name,active)
                              VALUES (?,'unused',?,'Trần An',?)""", [
                ('boss', 'admin', 1), ('second-admin', 'admin', 1), ('keep', 'member', 1),
                ('extra', 'member', 1), ('registration', 'member', 0)])

    def form(self, username='extra'):
        row = removal.member(self.db, 'boss', username)
        return dict(username=username, confirm=username, revision=removal.revision(row))

    def test_only_intended_account_removed_and_name_reserved(self):
        db = self.db
        with db:
            db.execute("INSERT INTO sessions SELECT username,id,4102444800 FROM users")
        review = removal.review_page(db, 'boss', 'extra', 'csrf')
        self.assertIn('Tài khoản trùng họ tên', review)
        self.assertIn('keep', review)
        self.assertIn('Xóa vĩnh viễn', review)
        form = self.form()
        with self.assertRaises(ValueError):
            removal.remove(db, 'boss', dict(form, confirm='keep'))
        self.assertEqual('active', removal.remove(db, 'boss', form))
        self.assertEqual(db.execute("SELECT username FROM users WHERE username IN ('keep','extra')").fetchall(), [('keep',)])
        self.assertEqual(db.execute("SELECT token_hash FROM sessions WHERE token_hash IN ('keep','extra')").fetchall(), [('keep',)])
        self.assertEqual(db.execute('SELECT username,actor FROM account_deletions').fetchall(), [('extra','boss')])
        with self.assertRaises(LookupError):
            removal.remove(db, 'boss', form)
        with self.assertRaises(ValueError):
            auth.add_user(db, 'EXTRA', 'account-test-only')
        self.assertEqual('pending', removal.remove(db, 'boss', self.form('registration')))

    def test_no_self_admin_or_member_deletion_and_old_form_expires(self):
        db = self.db
        form = self.form()
        with self.assertRaises(PermissionError):
            removal.remove(db, 'keep', form)
        with self.assertRaises(PermissionError):
            removal.remove(db, 'boss', dict(form, username='boss'))
        with self.assertRaises(LookupError):
            removal.remove(db, 'boss', dict(form, username='second-admin'))
        auth.set_account_lock(db, 'boss', 'extra', 'lock', 'duplicate login')
        with self.assertRaises(ValueError):
            removal.remove(db, 'boss', form)
        self.assertEqual('locked', removal.remove(db, 'boss', self.form()))
        self.assertIn('duplicate login', db.execute('SELECT lock_history FROM account_deletions').fetchone()[0])

    def test_recheck_plain_text_and_cascade_dependencies_before_deleting(self):
        db = self.db
        form = self.form()
        db.executescript("""
            CREATE TABLE customers(owner TEXT);
            INSERT INTO customers VALUES ('extra');
            CREATE TABLE other(person TEXT REFERENCES users(username) ON DELETE CASCADE);
            INSERT INTO other VALUES ('extra');
        """)
        for table in ('customers', 'other'):
            review = removal.review_page(db, 'boss', 'extra', 'csrf')
            identity = removal.member(db, 'boss', 'extra')[0]
            self.assertEqual(removal.dependencies(db, 'extra', identity), table)
            self.assertIn('Chưa thể xóa vĩnh viễn', review)
            self.assertNotIn('name="confirm"', review)
            with self.assertRaises(ValueError):
                removal.remove(db, 'boss', form)
            self.assertEqual(db.execute(f'SELECT * FROM {table}').fetchall(), [('extra',)])
            with db:
                db.execute(f'DELETE FROM {table}')
        self.assertEqual(db.execute('SELECT count(*) FROM account_deletions').fetchone()[0], 0)
