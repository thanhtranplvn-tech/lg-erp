import json
import unittest

from auth import add_user, login
import test_quality_lots


class ProductionCollaborationHttpTest(unittest.TestCase):
    def test_sales_notification_opens_crm_assignment_and_allows_ceo_change(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        add_user(fixture.db, 'ceo', 'test-collaboration-only',
                 profile=('Giám đốc mẫu', 'management', 'Tổng Giám đốc'), modules='tasks')
        fixture.tokens['ceo'] = login(fixture.db, 'ceo', 'test-collaboration-only')
        with fixture.db:
            customer = fixture.db.execute("INSERT INTO customers(name,owner) VALUES ('Khách thử','sales')").lastrowid
        request = fixture.request
        path, _ = request('production', '/production-plans/new', product='Phối hợp mẫu', quantity='20',
                          unit='Hộp', lot='L-01', line='Dây chuyền mẫu', start='2099-01-02', customer_id=str(customer),
                          finish='2099-01-03', delivery='2099-01-04', response_due='2099-01-01')
        request('production', path, action='submit', revision='0')
        request('ceo', path, action='approve', revision='1')
        request('production', path, action='publish', revision='2')
        self.assertEqual(request('ceo', path)[1].count('Người phối hợp · Theo CRM'), 2)
        self.assertIn('Kinh doanh chốt thông tin', request('sales', '/notifications')[1])
        for target in ('milestone-sales_confirm', 'team-sales'):
            latest = json.loads(request('sales', '/notifications/count')[1])['plan_collaboration']
            self.assertEqual(request('sales', '/notifications', action='open_plan_collaboration', event=str(latest))[0],
                             path + '?version=1#' + target)
        desk = request('sales', '/workplace/queue')[1]
        self.assertIn(path + '?version=1#milestone-sales_confirm', desk)
        self.assertIn(path + '?version=1#team-sales', desk)
        request('sales', path, action='assign_collaborator', version='1', target='team-sales',
                revision='1', assignee='qc-staff', expected=403)
        request('ceo', path, action='assign_collaborator', version='1', target='team-sales',
                revision='1', assignee='qc-staff')
        self.assertIn('Người phối hợp · Chỉ định riêng', request('ceo', path)[1])
        self.assertEqual(fixture.db.execute("SELECT owner FROM workplace_tasks WHERE department='sales'").fetchone()[0], '')

    def test_named_sales_followup_keeps_qa_readiness_and_release_separate(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        add_user(fixture.db, 'ceo', 'test-collaboration-only',
                 profile=('Tổng Giám đốc mẫu', 'management', 'Tổng Giám đốc'), modules='tasks')
        fixture.tokens['ceo'] = login(fixture.db, 'ceo', 'test-collaboration-only')
        request = fixture.request
        path, _ = request('production', '/production-plans/new', product='Sản phẩm kế hoạch mẫu', quantity='20',
                          unit='Hộp', lot='L-01', line='Dây chuyền mẫu', start='2099-01-02',
                          finish='2099-01-03', delivery='2099-01-04', response_due='2099-01-01')
        identity = path.rsplit('/', 1)[-1]
        request('production', path, action='submit', revision='0')
        request('ceo', path, action='approve', revision='1')
        request('production', path, action='publish', revision='2')
        official_task = fixture.db.execute(
            "SELECT task_id FROM production_coordination WHERE plan_id=? AND department='qa'", (identity,)
        ).fetchone()[0]
        lookup = dict(version='1', target='team-qa')
        self.assertIn('Giao người phối hợp', request('ceo', path)[1])
        self.assertNotIn('Giao người phối hợp', request('sales', path)[1])
        request('sales', path, action='assign_collaborator', revision='0', assignee='sales', expected=403, **lookup)
        assigned, _ = request('ceo', path, action='assign_collaborator', revision='0', assignee='sales', **lookup)
        self.assertEqual(assigned, path + '?version=1#team-qa')
        latest = json.loads(request('sales', '/notifications/count')[1])['plan_collaboration']
        self.assertGreater(latest, 0)
        self.assertIn('Phối hợp kế hoạch sản xuất', request('sales', '/notifications')[1])
        request('qc-staff', '/notifications', action='open_plan_collaboration', event=str(latest), expected=404)
        self.assertEqual(request('sales', '/notifications', action='open_plan_collaboration', event=str(latest))[0],
                         assigned)
        self.assertEqual(json.loads(request('sales', '/notifications/count')[1])['plan_collaboration'], 0)

        issue = 'Cần QA xác nhận thời điểm hoàn tất hồ sơ'
        request('qc-staff', path, action='report_collaboration', revision='1', status='blocked', note=issue,
                expected=403, **lookup)
        request('sales', path, action='report_collaboration', revision='1', status='blocked', expected=422, **lookup)
        request('sales', path, action='report_collaboration', revision='1', status='blocked', note=issue, **lookup)
        self.assertIn(issue, request('ceo', path)[1])
        self.assertGreater(json.loads(request('ceo', '/notifications/count')[1])['plan_collaboration'], 0)
        request('ceo', '/notifications', action='read_all')
        self.assertEqual(json.loads(request('ceo', '/notifications/count')[1])['plan_collaboration'], 0)
        request('sales', path, action='report', task=str(official_task), revision='0', result='ready', expected=403)
        request('sales', path, action='milestone', milestone='release', revision='0', state='done', expected=403)
        self.assertEqual(fixture.db.execute('SELECT result FROM production_coordination WHERE task_id=?',
                                           (official_task,)).fetchone()[0], 'waiting')
        request('qa-lead', path, action='report', task=str(official_task), revision='0', result='ready')
        self.assertIn(issue, request('sales', path)[1])
        request('ceo', path, action='assign_collaborator', version='1', target='milestone-release',
                revision='0', assignee='sales')
        request('sales', path, action='report_collaboration', version='1', target='milestone-release',
                revision='1', status='complete')
        self.assertIsNone(fixture.db.execute("SELECT 1 FROM production_roadmap WHERE plan_id=? AND milestone='release'",
                                            (identity,)).fetchone())
