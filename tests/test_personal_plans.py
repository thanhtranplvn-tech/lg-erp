import sqlite3
import unittest

from auth import initialize_auth
from personal_plans import initialize_personal_plans, plan_counts, save_personal_plan, unread_invitations


class PersonalPlanTest(unittest.TestCase):
    def test_close_preserves_progress_and_expires_pending_invites(self):
        with sqlite3.connect(':memory:') as db:
            initialize_auth(db)
            initialize_personal_plans(db)
            db.executemany("INSERT INTO users(username,role,password_hash) VALUES (?,'member','fixture')",
                           [('owner',), ('helper',), ('pending',)])
            db.commit()
            day = '2099-01-01'
            save_personal_plan(db, 'owner', dict(action='create', title='Kế hoạch A', starts=day, due=day,
                                                 invite_helper='1', invite_pending='1'))
            save_personal_plan(db, 'helper', dict(action='accepted', plan='1'))
            save_personal_plan(db, 'owner', dict(action='progress', plan='1', progress='40'))
            self.assertEqual(plan_counts(db, 'helper', day), (1, 0))
            self.assertEqual(unread_invitations(db, 'pending'), 1)
            with self.assertRaises(ValueError):
                save_personal_plan(db, 'owner', dict(action='close', plan='1'))
            with self.assertRaises(PermissionError):
                save_personal_plan(db, 'helper', dict(action='close', plan='1', note='Dừng'))
            save_personal_plan(db, 'owner', dict(action='close', plan='1', note='Dừng dự án'))
            self.assertEqual(db.execute('SELECT status,progress,resolution_note FROM personal_plans').fetchone(),
                             ('closed', 40, 'Dừng dự án'))
            self.assertEqual(plan_counts(db, 'owner', day), (0, 0))
            self.assertEqual(plan_counts(db, 'helper', day), (0, 0))
            self.assertEqual(plan_counts(db, 'pending', day), (0, 0))
            self.assertEqual(unread_invitations(db, 'pending'), 0)
            with self.assertRaises(PermissionError):
                save_personal_plan(db, 'pending', dict(action='accepted', plan='1'))

    def test_legacy_progress_remains_completed_after_migration(self):
        with sqlite3.connect(':memory:') as db:
            db.execute("""CREATE TABLE personal_plans (
                id INTEGER PRIMARY KEY, owner TEXT, title TEXT, description TEXT, starts TEXT, due TEXT, progress INTEGER
            )""")
            db.execute("INSERT INTO personal_plans VALUES (1,'owner','Kế hoạch cũ','','2026-12-04','2026-12-04',100)")
            db.commit()
            initialize_personal_plans(db)
            initialize_personal_plans(db)
            self.assertEqual(db.execute('SELECT status,progress FROM personal_plans').fetchone(), ('complete', 100))

    def test_complete_marks_plan_as_done(self):
        with sqlite3.connect(':memory:') as db:
            initialize_auth(db)
            initialize_personal_plans(db)
            db.execute("INSERT INTO users(username,role,password_hash) VALUES ('owner','member','fixture')")
            db.commit()
            date = '2099-01-01'
            identity = save_personal_plan(db, 'owner', dict(action='create', title='Kế hoạch B', starts=date, due=date))
            save_personal_plan(db, 'owner', dict(action='complete', plan=str(identity)))
            self.assertEqual(db.execute('SELECT status,progress FROM personal_plans').fetchone(), ('complete', 100))
            self.assertEqual(plan_counts(db, 'owner', date), (0, 0))
