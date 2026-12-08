import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, fingerprint, login
from salary_advances import ADVANCE_URL


class SalaryAdvanceTest(unittest.TestCase):
    def test_full_flow_and_confidentiality(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'advance.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                profiles = {
                    'staff': ('sales', 'Nhân viên', 'sales'),
                    'outsider': ('sales', 'Nhân viên', 'finance'),
                    'finance': ('finance-hr', 'Trưởng phòng Kế toán – Nhân sự', 'finance'),
                    'pay-only': ('finance-hr', 'Kế toán', 'finance'),
                    'ceo': ('management', 'Tổng Giám đốc', 'reports'),
                }
                tokens = {}
                for actor, (team, title, modules) in profiles.items():
                    add_user(db, actor, 'advance-test-only', profile=(actor, team, title), modules=modules)
                    tokens[actor] = login(db, actor, 'advance-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens):
        def request(actor, path=ADVANCE_URL, expected=200, **fields):
            token = tokens[actor]
            data = urlencode({'csrf': fingerprint(token), **fields}).encode() if fields else None
            req = Request(f'http://127.0.0.1:{port}{path}', data=data, headers={'Cookie': f'erp_session={token}'})
            try:
                page = urlopen(req, timeout=5)
            except HTTPError as error:
                page = error
            with page:
                self.assertEqual(page.code, expected)
                return page.read().decode()

        self.assertIn(ADVANCE_URL, request('staff', '/account'))
        draft = dict(amount='2000000', wanted='2025-02-06', reason='Nội dung riêng tư')
        request('staff', expected=403, action='submit', csrf='wrong', **draft)
        request('staff', expected=422, action='submit', **dict(draft, amount='0'))
        self.assertIn('2.000.000', request('staff', action='submit', **draft))
        self.assertNotIn(ADVANCE_URL, request('staff', '/records/document-submissions'))
        self.assertNotIn(draft['reason'], request('outsider'))
        self.assertNotIn(draft['reason'], request('ceo'))
        self.assertIn('"unread": 1', request('finance', '/notifications/count'))
        self.assertNotIn(draft['reason'], request('finance', '/notifications'))
        self.assertIn('id="advance-1"', request('finance', '/notifications/salary-advance', event='1'))
        self.assertIn('"unread": 0', request('finance', '/notifications/count'))
        request('outsider', expected=403, action='review', id='1', revision='0')
        request('pay-only', expected=403, action='review', id='1', revision='0')
        request('finance', action='review', id='1', revision='0')
        request('ceo', expected=422, action='return', id='1', revision='1')
        request('ceo', action='return', id='1', revision='1', note='Bổ sung thông tin')
        self.assertIn('Bổ sung thông tin', request('staff'))
        request('staff', action='resubmit', id='1', revision='2', **draft)
        request('finance', action='review', id='1', revision='3')
        request('ceo', action='approve', id='1', revision='4')
        request('finance', expected=422, action='pay', id='1', revision='4', paid_on='2025-02-07', deduction_month='2025-02')
        request('pay-only', action='pay', id='1', revision='5', paid_on='2025-02-07', deduction_month='2025-02')
        self.assertIn('Kỳ lương khấu trừ 2025-02', request('staff'))
        self.assertIn('Đề xuất đã chi', request('finance'))
        self.assertNotIn(draft['reason'], request('outsider'))
