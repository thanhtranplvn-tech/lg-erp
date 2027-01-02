import sqlite3
import unittest
from unittest.mock import patch

import auth
import workplace
import workplace_views


class TaskHandoffTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        auth.initialize_auth(self.db)
        workplace.initialize_workplace(self.db)
        with self.db:
            self.db.executemany("""INSERT INTO users(username,password_hash,department,role,modules,locked)
                VALUES (?,'','qa','member',?,?)""",
                [('worker', 'tasks', 0), ('locked', 'tasks', 1), ('other', 'crm', 0)])
            self.db.execute('CREATE TABLE manufacturing_holidays(day TEXT PRIMARY KEY)')
            self.db.execute("INSERT INTO manufacturing_holidays VALUES ('2027-01-11')")
        self.fields = dict(title='Bàn giao', description='Gửi chứng từ', department='qa', due='2027-01-15')
        clock = patch('products.today', return_value='2027-01-08')  # Friday
        clock.start()
        self.addCleanup(clock.stop)

    def assign(self, scope='*', **fields):
        return workplace.create_task(self.db, 'lead', 'sales', self.fields | fields, direct_scope=scope, standard=True)

    def test_new_form_shows_working_day_and_only_eligible_people(self):
        with patch('workplace_views.today', return_value='2027-01-08'):
            form = workplace_views.board(self.db, 'sales', 'csrf', direct_scope='*', actor='lead')
            limited = workplace_views.board(self.db, 'sales', 'csrf', actor='member')
        self.assertIn('data-response-default="2027-01-12"', form)
        self.assertIn('name="response_due" value="2027-01-12" required', form)
        self.assertIn('value="person:worker"', form)
        for username in ('locked', 'other'):
            self.assertNotIn(f'value="person:{username}"', form)
            self.assertNotIn(f'value="{username}" data-team', form)
        self.assertNotIn('value="person:worker"', limited)
        self.assertNotIn('name="assignee"', limited)

    def test_single_owner_rechecked_on_post_and_suggestion_capped_to_due(self):
        for change in ({}, {'assignee': 'locked'}, {'assignee': 'other'},
                       {'department': 'person:locked'}, {'department': 'person:worker', 'assignee': 'other'},
                       {'department': 'person:worker', 'response_due': ''},
                       {'department': 'person:worker', 'due': '2027-01-07'},
                       {'department': 'person:worker', 'response_due': '2027-01-16'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.assign(**change)
        self.assertFalse(self.db.execute('SELECT 1 FROM workplace_tasks').fetchone())
        task = self.assign(assignee='worker')
        self.assertEqual(('2027-01-12', None), workplace.response_info(self.db, task))
        urgent = self.assign(department='person:worker', due='2027-01-08')
        self.assertEqual(('2027-01-08', None), workplace.response_info(self.db, urgent))
        manual = self.assign(assignee='worker', response_due='2027-01-08')
        self.assertEqual(('2027-01-08', None), workplace.response_info(self.db, manual))

    def test_department_handoff_without_direct_rights_or_fabricated_owner(self):
        for scope in ('', 'sales'):
            with self.assertRaises(PermissionError):
                self.assign(scope, assignee='worker')
            task = self.assign(scope)
            self.assertEqual('', workplace.task_list(self.db, 'qa', task)[0][8])
            workplace.move_task(self.db, task, 'worker', 'qa', 0, {'action':'receive'})
            self.assertEqual('worker', workplace.task_list(self.db, 'qa', task)[0][8])

    def test_department_needs_an_active_recipient_including_secondary_membership(self):
        with self.assertRaisesRegex(ValueError, 'chưa có người'):
            self.assign('', department='ra')
        with self.db:
            self.db.execute("UPDATE users SET modules='tasks,department_membership_ra' WHERE username='worker'")
        task = self.assign('', department='ra')
        workplace.move_task(self.db, task, 'worker', ('qa', 'ra'), 0, {'action': 'receive'})
        self.assertEqual('worker', workplace.task_list(self.db, 'ra', task)[0][8])
        named = self.assign(department='ra', assignee='worker')
        self.assertEqual('worker', workplace.task_list(self.db, 'ra', named)[0][8])

    def test_audit_preserves_original_and_legacy_tasks_stay_editable(self):
        task = self.assign(assignee='worker')
        for change in ({'response_due': ''}, {'due': '2027-01-07'}):
            with self.assertRaises(ValueError):
                workplace.edit_task(self.db, task, 'lead', 'sales', 0, self.fields | change)
        workplace.edit_task(self.db, task, 'lead', 'sales', 0, self.fields | {'due': '2027-01-16'})
        notes = self.db.execute('SELECT note FROM workplace_events WHERE task_id=? ORDER BY id', (task,)).fetchall()
        self.assertIn('Hạn xử lý ban đầu · 2027-01-15', notes[0][0])
        self.assertIn('2027-01-15 → 2027-01-16', notes[1][0])
        old = self.fields | {'due':'2026-12-31'}
        legacy = workplace.create_task(self.db, 'lead', 'sales', old)
        workplace.initialize_workplace(self.db)
        workplace.edit_task(self.db, legacy, 'lead', 'sales', 0, old | {'title': 'Thêm chứng từ'})
        self.assertEqual(('', None), workplace.response_info(self.db, legacy))
        self.assertEqual([], self.db.execute('PRAGMA foreign_key_check').fetchall())
