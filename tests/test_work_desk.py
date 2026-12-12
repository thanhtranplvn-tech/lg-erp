import unittest
from datetime import date, timedelta

import test_quality_lots
from daily_queue_views import queue_filters, queue_page
from work_actions import DecisionAction
from meetings import create_meeting
from quality import today


QUEUE = '/workplace/queue'


class WorkDeskTest(unittest.TestCase):
    def test_empty_queue_distinguishes_done_from_filtered(self):
        unfiltered = queue_page([], '2026-12-12', queue_filters({}), [], 'demo')
        self.assertIn('Anh/chị đã xử lý hết việc cần làm.', unfiltered)
        for query in ({'q':['ABC']}, {'period':['today']}, {'work':['decisions']}):
            page = queue_page([], '2026-12-12', queue_filters(query), [], 'demo')
            self.assertIn('Không tìm thấy việc phù hợp với bộ lọc.', page)

    def test_urgent_work_precedes_future_pins_and_filters_keep_context(self):
        entries = [
            ('/workplace/4', 'Việc chưa có hạn', 'Theo dõi', None),
            ('/workplace/3', 'Việc đã ghim', 'Theo dõi', '2026-12-15'),
            ('/workplace/2', 'Việc hôm nay', 'Tiếp nhận', '2026-12-12'),
            DecisionAction('/quotations/1', 'Báo giá mẫu', 'Duyệt PDF báo giá', '2026-12-10'),
        ]
        pinned = ['/workplace/3']
        page = queue_page(entries, '2026-12-12', queue_filters({}), pinned, 'demo')
        self.assertLess(page.index('Báo giá mẫu'), page.index('Việc hôm nay'))
        self.assertLess(page.index('Việc hôm nay'), page.index('Việc đã ghim'))
        self.assertIn('Quá hạn 2 ngày', page)
        self.assertIn('1 chờ tôi quyết định', page)
        self.assertIn('work=decisions#desk-queue"', page)
        self.assertIn('action="/workplace/queue#desk-queue" method="get"', page)
        paged = queue_page(entries * 7, '2026-12-12', queue_filters({}), [], 'demo')
        self.assertIn('page=2#desk-queue"', paged)
        filtered = queue_page(entries, '2026-12-12', queue_filters({'period': ['pinned']}), pinned, 'demo')
        self.assertIn('<details class="desk-filter" open>', filtered)
        self.assertIn('Việc đã ghim', filtered)
        self.assertNotIn('Báo giá mẫu', filtered)

    def test_pin_is_personal_and_follows_workflow_access(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        first = fixture.receive('NL-DESK-A')
        second = fixture.receive('NL-DESK-B')
        request = fixture.request

        markup = request('qc-staff', QUEUE)[1]
        self.assertIn('data-avatar="man"', markup)
        station = markup.split('<div class="desk-station">', 1)[1].split('</header>', 1)[0]
        self.assertIn('popovertarget="desk-avatar-choice"', station)
        self.assertIn('aria-label="Đổi nhân vật"', station)
        self.assertIn('id="desk-avatar-choice" class="desk-avatar-choice" popover="auto"', station)
        selected = request('qc-staff', QUEUE, action='set_avatar', avatar='woman')[1]
        self.assertIn('data-avatar="woman"', selected)
        self.assertIn('value="woman" aria-pressed="true"', selected)
        self.assertIn('data-avatar="man"', request('qc-lead', QUEUE)[1])
        request('qc-staff', QUEUE, expected=422, action='set_avatar', avatar='unknown')
        self.assertIn('Ghi việc cá nhân', markup)
        self.assertLess(markup.index('Ghi việc cá nhân'), markup.index('Hồ sơ cần xử lý'))
        self.assertIn('Ghim', markup)
        self.assertNotIn('class="desk-action" href="/workplace#assign-task"', markup)
        self.assertIn('href="/workplace#assign-task">Chuyển việc cho phòng</a>', markup)
        admin = request('admin', QUEUE)[1]
        self.assertIn('href="/workplace#assign-task"', admin)
        self.assertIn('Việc tôi giao · Chờ tiếp nhận', admin)
        self.assertIn('Nghiệp vụ và tra cứu', admin)
        self.assertEqual(admin.split('id="desk-tools"')[1].count('href="/records/legal-documents"'), 1)
        self.assertNotIn('href="/records/legal-documents"', markup.split('id="desk-tools"')[1])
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
        for target in ('desk-queue', 'desk-agenda', 'desk-tools'):
            self.assertIn(f'href="#{target}"', page)
            self.assertIn(f'id="{target}" tabindex="-1"', page)
        self.assertIn('href="/notifications#notification-updates"', page)
        notices = request('qc-staff', '/notifications')[1]
        self.assertIn('id="notification-updates" tabindex="-1"', notices)
        self.assertIn(f'action="/meetings/{visible}"', notices)
        self.assertIn("10:00 · " + "/".join(reversed(next_day.split("-"))), notices)
        self.assertNotIn(f'action="/meetings/{private}"', notices)
        self.assertIn(f'href="/meetings/{visible}"', page)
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
