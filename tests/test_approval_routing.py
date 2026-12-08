import sqlite3
import unittest
from contextlib import closing

from auth import add_user, initialize_auth
from leave_requests import decide_leave, initialize_leave, leave_page, submit_leave
from salary_advances import advance_page, advance_scope, initialize_advances, save_advance


class ApprovalRoutingTest(unittest.TestCase):
    def test_unassigned_steps_are_atomic_and_visible_without_exposing_private_details(self):
        with closing(sqlite3.connect(':memory:')) as db:
            initialize_auth(db)
            initialize_leave(db)
            initialize_advances(db)
            staff = ('staff', 'member', '', 'Nhân viên thử', 'qc', 'Nhân viên')
            lead = ('head', 'member', 'finance', 'Trưởng phòng thử', 'finance-hr', 'Trưởng phòng')
            ceo = ('director', 'member', '', 'Tổng Giám đốc thử', 'management', 'Tổng Giám đốc')
            admin = ('administrator', 'admin', '', 'Quản trị thử', 'management', 'Quản trị viên')
            for user in (staff, lead, ceo, admin):
                add_user(db, user[0], 'approval-fixture-only', user[1], active=user not in (lead, ceo),
                         profile=user[3:], modules=user[2])
            leave = dict(action='apply', kind='annual', start='2027-04-05', reason='Nội dung riêng tư')
            advance = dict(action='submit', amount='7500000', wanted='2027-04-05', reason=leave['reason'])
            staff_advance = advance_scope(staff, set())
            lead_advance = advance_scope(lead, {'finance'})

            with self.assertRaisesRegex(ValueError, 'Chưa có người đủ quyền duyệt'):
                submit_leave(db, staff, leave)
            with self.assertRaisesRegex(ValueError, 'Chưa có người đủ quyền duyệt'):
                save_advance(db, staff_advance, advance)
            self.assertEqual(db.execute('SELECT count(*) FROM leave_requests').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM salary_advances').fetchone()[0], 0)

            with db:
                db.execute("UPDATE users SET active=1 WHERE username='head'")
            submit_leave(db, staff, leave)
            save_advance(db, staff_advance, advance)
            self.assertIn('Trưởng phòng thử', leave_page(db, staff, 'token'))
            self.assertIn('Trưởng phòng thử', advance_page(db, staff_advance, 'token'))

            leave_decision = dict(action='approve', request_id='1', stage='hr')
            advance_decision = dict(action='review', id='1', revision='0')
            with self.assertRaisesRegex(ValueError, 'Chưa có người đủ quyền duyệt'):
                decide_leave(db, lead, leave_decision)
            with self.assertRaisesRegex(ValueError, 'Chưa có người đủ quyền duyệt'):
                save_advance(db, lead_advance, advance_decision)
            self.assertEqual(db.execute('SELECT stage FROM leave_requests').fetchone()[0], 'hr')
            self.assertEqual(db.execute('SELECT state,revision FROM salary_advances').fetchone(), ('finance', 0))
            self.assertEqual(db.execute('SELECT count(*) FROM leave_decisions').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM salary_advance_events').fetchone()[0], 1)
            self.assertIn('Người nhận sau khi duyệt', leave_page(db, lead, 'token'))
            self.assertIn('Người nhận sau khi duyệt', advance_page(db, lead_advance, 'token'))

            with db:
                db.execute("UPDATE users SET active=0 WHERE username='head'")
            for page in (leave_page(db, staff, 'token'), advance_page(db, staff_advance, 'token')):
                self.assertIn('Chưa có người đủ quyền duyệt', page)
            for page in (leave_page(db, admin, 'token'), advance_page(db, advance_scope(admin, set()), 'token')):
                self.assertIn('Hồ sơ thiếu người duyệt', page)
                self.assertNotIn(leave['reason'], page)
                self.assertNotIn('7.500.000', page)

            with db:
                db.execute("UPDATE users SET active=1 WHERE username IN ('head','director')")
            decide_leave(db, lead, leave_decision)
            save_advance(db, lead_advance, advance_decision)
            self.assertIn('Tổng Giám đốc thử', leave_page(db, staff, 'token'))
            self.assertIn('Tổng Giám đốc thử', advance_page(db, staff_advance, 'token'))
            self.assertNotIn('Hồ sơ thiếu người duyệt', leave_page(db, admin, 'token'))
            self.assertNotIn('Hồ sơ thiếu người duyệt', advance_page(db, advance_scope(admin, set()), 'token'))
