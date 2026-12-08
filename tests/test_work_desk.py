import unittest
from datetime import date, timedelta

import test_quality_lots
from meetings import create_meeting
from quality import today


QUEUE = '/workplace/queue'


class WorkDeskTest(unittest.TestCase):
    def test_pin_is_personal_and_follows_workflow_access(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        first = fixture.receive('NL-DESK-A')
        second = fixture.receive('NL-DESK-B')
        request = fixture.request

        markup = request('qc-staff', QUEUE)[1]
        self.assertIn('Ghi việc cá nhân', markup)
        self.assertLess(markup.index('Hồ sơ cần xử lý'), markup.index('Ghi việc cá nhân'))
        self.assertIn('Ghim', markup)
        self.assertNotIn('class="desk-action" href="/workplace#assign-task"', markup)
        self.assertIn('href="/workplace#assign-task">Chuyển việc cho phòng</a>', markup)
        self.assertIn('href="/workplace#assign-task"', request('admin', QUEUE)[1])
        with fixture.db:
            fixture.db.execute("UPDATE users SET modules=modules || ',department_assignment' WHERE username='qc-lead'")
        self.assertIn('Việc của phòng', request('qc-lead', QUEUE)[1])
        self.assertIn('<h1>Việc của phòng</h1>', request('qc-lead', '/workplace?team=own&status=unassigned')[1])
        self.assertNotIn('<h1>Việc của phòng</h1>', request('qc-staff', '/workplace?team=own')[1])
        request('sales', QUEUE, expected=403, action='pin', target=first)
        request('qc-staff', QUEUE, action='pin', target=second)
        request('qc-staff', QUEUE, action='pin', target=second)
        pinned = QUEUE + '?period=pinned'
        page = request('qc-staff', pinned)[1]
        self.assertIn(second, page)
        self.assertNotIn(first, page)
        self.assertIn('Hồ sơ cần xử lý <small>(1)</small>', page)
        self.assertNotIn(second, request('qc-lead', pinned)[1])
        self.assertIn(second, request('qc-staff', QUEUE + '?q=nguyen+lieu')[1])
        request('qc-staff', QUEUE, action='unpin', target=second)
        self.assertNotIn(second, request('qc-staff', pinned)[1])
        request('qc-staff', QUEUE, action='pin', target=second)
        fixture.action('qc-staff', second, 'test', 0, code='QC-DESK-B', standard='TCCS mẫu',
                       result='pass', conclusion='Đạt')
        self.assertNotIn(second, request('qc-staff', pinned)[1])

    def test_quick_personal_plan_and_calendar_use_the_current_account(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        request = fixture.request
        current = date.fromisoformat(today())
        next_day = (current + timedelta(days=1)).isoformat()
        visible = create_meeting(fixture.db, 'qa-lead', dict(
            kind='internal', title='Lịch trao đổi mẫu', agenda='Xem lại tiến độ', location='Phòng họp',
            start=next_day + 'T10:00', end=next_day + 'T10:30', **{'invite_qc-staff': '1'},
        ))
        private = create_meeting(fixture.db, 'qa-lead', dict(
            kind='internal', title='Lịch nội bộ khác', agenda='Trao đổi', location='Phòng họp',
            start=next_day + 'T11:00', end=next_day + 'T11:30', **{'invite_warehouse': '1'},
        ))
        page = request('qc-staff', QUEUE)[1]
        self.assertIn(f'/meetings/{visible}', page)
        self.assertNotIn(f'/meetings/{private}', page)
        last_week = (current - timedelta(days=7)).isoformat()
        invalid = request('qc-staff', QUEUE, expected=422, action='quick_plan', title='Rà hồ sơ hôm nay', due=last_week)[1]
        self.assertIn('Rà hồ sơ hôm nay', invalid)
        _, saved = request('qc-staff', QUEUE, action='quick_plan', title='Rà hồ sơ hôm nay')
        self.assertIn('Rà hồ sơ hôm nay', saved)
        self.assertNotIn('Rà hồ sơ hôm nay', request('qc-lead', QUEUE)[1])
        plan, starts, due = fixture.db.execute('SELECT id,starts,due FROM personal_plans').fetchone()
        self.assertEqual(starts, due)
        request('qc-lead', QUEUE, expected=403, action='complete_plan', plan=str(plan))
        request('qc-staff', QUEUE, action='complete_plan', plan=str(plan))
        self.assertIn('Hoàn thành', request('qc-staff', '/workplace/plans?history=1')[1])
        self.assertNotIn('Rà hồ sơ hôm nay', request('qc-staff', QUEUE)[1])
