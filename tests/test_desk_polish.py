import unittest
from datetime import date

from daily_queue_views import queue_filters, queue_page
from home_views import layout, metric
from work_desk_views import desk_header


class DeskPolishTest(unittest.TestCase):
    def test_mobile_studio_keeps_one_chart_and_shortcuts_outside_collapsible_area(self):
        header = desk_header('2026-12-19', {}, 'csrf', 'woman', name='Phòng A & B',
                             can_assign=False, has_tasks=False, unread=0, trend='<div data-trend></div>')
        actions, scene = header.split('<div class="desk-station">')
        self.assertIn('aria-controls="desk-studio"', actions)
        self.assertIn('Biểu đồ', actions)
        self.assertIn('id="desk-studio"', scene)
        self.assertEqual(header.count('data-trend'), 1)
        for target in ('desk-queue', 'desk-agenda', 'desk-tools'):
            self.assertIn(f'href="#{target}"', actions)
        self.assertNotIn('/workplace#assign-task', header)

    def test_empty_dashboard_links_to_desk_and_keeps_zero_overdue_neutral(self):
        day = date(2026, 12, 19)
        alarm = metric('/workplace/queue', 'Việc quá hạn', 0, 'clock', 'is-risk')
        self.assertNotIn('is-risk', alarm)
        self.assertIn('is-risk', metric('/workplace/queue', 'Việc quá hạn', 1, 'clock', 'is-risk'))
        args = ('Việc của tôi', day, '', '/workplace/queue#desk-queue', alarm, '', '', '', '', '')
        self.assertIn('href="/workplace/queue">Mở bàn làm việc', layout(*args, has_work=False))
        self.assertIn('href="/workplace/queue#desk-queue">Xem việc cần xử lý', layout(*args))
        queue = queue_page([], day.isoformat(), queue_filters({}), [], 'csrf')
        self.assertIn('data-period="overdue" data-empty="true"', queue)
