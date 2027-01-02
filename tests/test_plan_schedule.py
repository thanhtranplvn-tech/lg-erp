import sqlite3
import unittest
from unittest.mock import patch

from auth import initialize_auth
from crm import initialize as initialize_crm
from orders import initialize_orders
from production_plan_views import plan_index
from production_plans import (
    create_plan, initialize_plans, report_readiness, save_milestone, schedule_checks, schedule_index, update_plan,
)
from workplace import initialize_workplace


class PlanScheduleTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        initialize_crm(self.db)
        initialize_auth(self.db)
        initialize_workplace(self.db)
        initialize_orders(self.db)
        initialize_plans(self.db)
        self.fields = dict(product='Mẫu thử', quantity='71', unit='hộp', line='A', lot='B',
                           start='2099-01-20', finish='2099-01-23', delivery='2099-01-31',
                           response_due='2099-01-15')
        self.day = '2099-01-12'
        self.version = 0

    def advance(self, *actions):
        for name in actions:
            role = 'management' if name == 'approve' else 'production'
            update_plan(self.db, self.plan, 'test', role, str(self.version), dict(action=name))
            self.version += 1

    def respond(self, team, result, expected=''):
        task, = self.db.execute('SELECT task_id FROM production_coordination WHERE department=? AND version=1',
                                (team,)).fetchone()
        report_readiness(self.db, self.plan, 'test', team, task, '0',
                         dict(result=result, expected=expected, note='Kiểm tra'))

    def test_current_version_only_and_exact_scope(self):
        self.plan = create_plan(self.db, 'test', dict(self.fields, response_due='2099-01-11', company_view='1'))
        self.assertEqual(schedule_index(self.db, '', self.day), {})
        self.assertEqual(schedule_index(self.db, 'company', self.day), {})
        self.assertEqual(schedule_index(self.db, 'qa', self.day), {})
        self.assertEqual(schedule_index(self.db, 'management', self.day)[self.plan][0].target, 'plan-info')
        self.advance('submit', 'approve')
        self.assertIn(self.plan, schedule_index(self.db, 'qa', self.day))
        self.advance('publish')
        # Local publication day, not today's date, decides whether the deadline was stale at release.
        self.db.execute("UPDATE production_plan_events SET created_at='2099-01-11 17:30' WHERE action='publish'")
        self.db.commit()
        self.assertEqual(schedule_index(self.db, 'company', self.day)[self.plan][0].target, 'plan-coordination')
        self.respond('qa', 'blocked', '2099-02-04')
        update_plan(self.db, self.plan, 'test', 'production', '3',
                    dict(self.fields, action='revise', product='Bản riêng', change_reason='Lập lại lịch'))
        self.version = 4
        with patch('production_plan_views.today', return_value=self.day):
            self.assertEqual(len(schedule_index(self.db, 'production', self.day)), 1)
            self.assertIn('?version=1#plan-schedule', plan_index(self.db, 'production', state='schedule_risk'))
            self.assertNotIn('Bản riêng', plan_index(self.db, 'company', state='schedule_risk'))
        self.advance('submit', 'approve', 'publish')
        self.assertEqual(schedule_index(self.db, 'company', self.day), {})
        self.assertEqual(schedule_index(self.db, 'production', self.day), {})

    def test_pending_milestones_dates_and_actual_confirmation(self):
        self.plan = create_plan(self.db, 'test', dict(self.fields, raw_delivery_expected_end='2099-01-10',
                                finished_test_expected_end='2099-02-09', primary_delivery_expected_end='2099-01-12'))
        self.assertEqual(len(schedule_index(self.db, 'production', self.day)[self.plan]), 1)
        self.advance('submit', 'approve', 'publish')
        self.respond('planning', 'ready')
        self.respond('qa', 'blocked', '2099-02-01')
        self.respond('qc', 'blocked', '2099-01-31')
        before = self.db.total_changes
        checks = schedule_index(self.db, 'production', self.day)[self.plan]
        self.assertEqual({c.target for c in checks}, {'milestone-raw_delivery', 'milestone-finished_test', 'team-qa'})
        self.assertIn('KHVT đã báo sẵn sàng', next(c.detail for c in checks if c.target == 'milestone-raw_delivery'))
        with patch('production_plan_views.today', return_value=self.day):
            for view in ('', 'full'):
                self.assertIn('Cần rà lịch · 1', plan_index(self.db, 'qc', state='schedule_risk', view=view))
                self.assertNotIn('KHSX-000001', plan_index(self.db, 'qc', query='khác', state='schedule_risk', view=view))
        self.assertEqual(before, self.db.total_changes)
        for key, state in [('raw_delivery', 'done'), ('finished_test', 'skip')]:
            save_milestone(self.db, self.plan, 'admin', 'test', dict(milestone=key, state=state,
                           expected_end='2099-02-09', note='Bằng chứng', revision='1'))
        self.assertEqual([c.target for c in schedule_index(self.db, 'production', self.day)[self.plan]], ['team-qa'])
        save_milestone(self.db, self.plan, 'admin', 'test', dict(milestone='delivery', state='done', revision='0'))
        self.assertEqual(schedule_index(self.db, 'production', self.day), {})

    def test_do_not_flag_retired_or_skipped_schedule(self):
        plan = dict(self.fields, version=1, published_version=2)
        self.assertEqual(schedule_checks(plan, {}, [], '2100-01-01'), [])
        plan['version'] = 2
        self.assertEqual(schedule_checks(plan, {'delivery': {'state': 'skip'}}, [], '2100-01-01'), [])
        pending = [dict(department='qa', result='waiting', expected='')]
        self.assertEqual(schedule_checks(plan, {}, pending, '2099-01-20', '2099-01-15'), [])
