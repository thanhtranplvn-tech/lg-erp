import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, login, session_user
from procurement_requests import save_request


class DailyQueueTest(unittest.TestCase):
    def test_procurement_follows_the_current_reviewer(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'erp.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                identities = {
                    'requester': ('qc', 'Nhân viên'),
                    'planner': ('planning', 'Trưởng phòng'),
                    'accountant': ('finance-hr', 'Trưởng phòng'),
                    'director': ('management', 'Tổng giám đốc'),
                    'deputy': ('management', 'Phó Tổng giám đốc'),
                    'colleague': ('qc', 'Nhân viên'),
                }
                tokens, users = {}, {}
                for name, (department, position) in identities.items():
                    add_user(db, name, 'daily-queue-test-only', profile=(name, department, position),
                             modules='tasks,reports')
                    tokens[name] = login(db, name, 'daily-queue-test-only')
                    users[name] = session_user(db, tokens[name])

                fields = dict(department='qc', kind='purchase', urgency='normal', due='2099-05-08',
                              reason='Bổ sung vật tư', name_1='Vật tư thử', quantity_1='2', unit_1='hộp')
                identity = save_request(db, users['requester'], None,
                                        dict(fields, action='submit', title='Đề xuất vật tư cần xử lý'), None)
                overdue = save_request(db, users['requester'], None,
                                        dict(fields, action='submit', title='Đề xuất quá hạn', due='2099-05-04'), None)
                draft = save_request(db, users['requester'], None,
                                     dict(fields, action='draft', title='Đề xuất nháp chưa gửi'), None)
                server_thread = threading.Thread(target=server.serve_forever)
                server_thread.start()
                try:
                    with patch('app.today', return_value='2099-05-06'):
                        self.exercise_queue(server.server_port, db, tokens, users, identity, overdue, draft)
                finally:
                    server.shutdown()
                    server_thread.join()

    def exercise_queue(self, port, db, tokens, users, identity, overdue, draft):
        def page(actor, path='/'):
            request = Request(f'http://127.0.0.1:{port}{path}',
                              headers={'Cookie': f'erp_session={tokens[actor]}'})
            with urlopen(request, timeout=5) as response:
                return response.read().decode()

        def transition(actor, revision, action, **fields):
            save_request(db, users[actor], identity, dict(fields, revision=str(revision), action=action), None)

        url = f'href="/procurement-requests/{identity}"'
        overdue_url = f'href="/procurement-requests/{overdue}"'
        draft_url = f'href="/procurement-requests/{draft}"'
        queue = '/workplace/queue'

        def visible_to(actor):
            dashboard = page(actor)
            self.assertEqual(dashboard.count(url), 1)
            self.assertIn('Đề xuất vật tư cần xử lý', dashboard)
            return dashboard

        planner_dashboard = visible_to('planner')
        self.assertNotIn(url, page('accountant'))
        self.assertNotIn(draft_url, page('requester'))
        for period in ('all', 'overdue', 'soon'):
            self.assertIn(f'href="{queue}?period={period}#desk-queue"', planner_dashboard)
        all_proposals = page('planner', queue + '?period=all&module=procurement-requests')
        self.assertIn('Hồ sơ cần xử lý <small>(2)</small>', all_proposals)
        self.assertIn(url, all_proposals)
        self.assertIn(overdue_url, all_proposals)
        self.assertNotIn(draft_url, all_proposals)
        late_proposals = page('planner', queue + '?period=overdue')
        self.assertIn('Hồ sơ cần xử lý <small>(1)</small>', late_proposals)
        self.assertIn(overdue_url, late_proposals)
        self.assertNotIn(url, late_proposals)
        soon_proposals = page('planner', queue + '?period=soon')
        self.assertIn('Hồ sơ cần xử lý <small>(1)</small>', soon_proposals)
        self.assertIn(url, soon_proposals)
        self.assertNotIn(overdue_url, soon_proposals)
        self.assertNotIn(url, page('planner', queue + '?module=workplace'))

        transition('planner', 0, 'send_finance', method='buy', estimate='10000', approach='Mua từ nhà cung cấp')
        visible_to('accountant')
        self.assertNotIn(url, page('planner'))

        transition('accountant', 1, 'send_executive')
        visible_to('director')
        for actor in ('accountant', 'deputy', 'colleague'):
            self.assertNotIn(url, page(actor))
            self.assertNotIn(url, page(actor, queue))

        transition('director', 2, 'approve')
        visible_to('planner')
        self.assertNotIn(url, page('director'))
