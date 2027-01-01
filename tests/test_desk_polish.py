import unittest
from datetime import date

from daily_queue_views import queue_filters, queue_page
from home_views import layout, metric
from work_desk_views import desk_header


class DeskPolishTest(unittest.TestCase):
    def test_waiting_filters_are_scoped_and_keep_query_and_anchor(self):
        filters = queue_filters({'work':['waiting'], 'q':['cat tuong'], 'module':['workplace']})
        pending = [('/workplace/4', 'Cát Tường <test>', 'Chờ trả lời', '2026-12-17'),
                   ('/workplace/5', 'Đơn khác', 'Chờ trả lời', '')]
        html = queue_page([('/quotations/7', 'Ẩn', 'Duyệt', '')], '2026-12-19', filters, [], 'csrf', waiting=pending)
        self.assertIn('Cát Tường &lt;test&gt;', html)
        self.assertIn('Quá hạn 2 ngày', html)
        self.assertIn('name="work" value="waiting"', html)
        self.assertIn('q=cat+tuong&amp;work=decisions#desk-queue', html)
        self.assertNotIn('Đơn khác', html)
        self.assertNotIn('/quotations/7', html)
        self.assertNotIn('value="pin"', html)

    def test_welcome_is_personal_and_independent_of_revenue(self):
        for avatar in ('man', 'woman'):
            header = desk_header('2026-12-19', {}, 'csrf', avatar, name='Phòng A & B',
                                 can_assign=False, has_tasks=False, unread=0)
            self.assertIn('Chào Phòng A &amp; B', header)
            self.assertIn(f'value="{avatar}" aria-pressed="true"', header)
            self.assertEqual(header.count('Cùng nhau phát triển'), 1)
            self.assertNotIn('desk-trend', header)
            for target in ('desk-queue', 'desk-agenda', 'desk-tools', 'desk-personal'):
                self.assertIn(f'href="#{target}"', header)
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
