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
from products import today


class LeaveTest(unittest.TestCase):
    def test_submission_and_two_step_review(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'leave.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                accounts = {
                    'employee': ('sales', 'Nhân viên'),
                    'colleague': ('sales', 'Nhân viên'),
                    'sales-lead': ('sales', 'Trưởng phòng Kinh doanh'),
                    'sales-deputy': ('sales', 'Phó Trưởng phòng Kinh doanh'),
                    'qc-lead': ('qc', 'Trưởng phòng QC'),
                    'hr-lead': ('finance-hr', 'Trưởng phòng Kế toán - Nhân sự'),
                    'ceo': ('management', 'Tổng Giám đốc'),
                }
                tokens = {}
                for username, (department, position) in accounts.items():
                    add_user(db, username, 'leave-test-only', profile=(username, department, position), modules='')
                    tokens[username] = login(db, username, 'leave-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens, db)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens, db):
        def request(username, path='/leave', expected=200, **fields):
            token = tokens[username]
            data = urlencode({'csrf': fingerprint(token), **fields}).encode() if fields else None
            req = Request(f'http://127.0.0.1:{port}{path}', data=data, headers={'Cookie': f'erp_session={token}'})
            try:
                page = urlopen(req, timeout=5)
            except HTTPError as error:
                page = error
            with page:
                self.assertEqual(page.code, expected)
                return page.read().decode()

        self.assertIn('/leave', request('employee', '/account'))
        self.assertIn('href="/leave/schedule"', request('employee'))
        fields = dict(action='apply', start='2099-03-10', end='2099-03-11', kind='annual', reason='Nghỉ việc gia đình')
        request('employee', expected=422, **dict(fields, end='2099-03-09'))
        self.assertIn('Chờ duyệt', request('employee', **fields))
        schedule = '/leave/schedule?date=2099-03-10'
        self.assertNotIn('>employee<', request('ceo', schedule))
        self.assertNotIn(fields['reason'], request('colleague'))
        self.assertNotIn(fields['reason'], request('qc-lead'))
        self.assertNotIn(fields['reason'], request('sales-lead'))
        self.assertIn('href="/leave#leave-1"', request('hr-lead', '/'))
        self.assertNotIn('href="/leave#leave-1"', request('qc-lead', '/'))
        self.assertIn('"unread": 0', request('sales-lead', '/notifications/count'))
        self.assertIn('"unread": 0', request('qc-lead', '/notifications/count'))
        decision = dict(action='approve', request_id='1', stage='hr', note='')
        request('employee', expected=403, **decision)
        request('qc-lead', expected=403, **decision)
        request('sales-deputy', expected=403, **decision)
        request('sales-lead', expected=403, **decision)
        request('ceo', expected=403, **dict(decision, stage='ceo'))
        request('hr-lead', expected=403, **dict(decision, csrf='invalid'))
        self.assertIn('Chờ duyệt · Trưởng phòng Nhân sự – Kế toán', request('employee'))
        self.assertIn('"unread": 1', request('hr-lead', '/notifications/count'))
        request('hr-lead', '/notifications', action='read_all')
        self.assertIn('"unread": 0', request('hr-lead', '/notifications/count'))
        request('hr-lead', **decision)
        request('hr-lead', expected=422, **decision)
        self.assertIn('Chờ duyệt · Tổng Giám đốc', request('employee'))
        self.assertNotIn('>employee<', request('ceo', schedule))
        request('ceo', **dict(decision, stage='ceo'))
        self.assertIn('Đã duyệt', request('employee'))
        for actor in ('ceo', 'hr-lead', 'colleague'):
            listing = request(actor, schedule)
            self.assertIn('>employee<', listing)
            self.assertNotIn(fields['reason'], listing)
        self.assertNotIn('>employee<', request('qc-lead', schedule))
        self.assertNotIn('>employee<', request('ceo', schedule + '&department=qc'))
        self.assertIn('>employee<', request('ceo', '/leave/schedule?date=2099-03-11'))
        self.assertNotIn('>employee<', request('ceo', '/leave/schedule?date=2099-03-12'))
        request('ceo', '/leave/schedule?date=2099-02-31', expected=422)
        self.assertNotIn('href="/leave#leave-1"', request('hr-lead', '/'))

        self.assertIn('Chờ duyệt · Trưởng phòng Nhân sự – Kế toán', request('sales-deputy', **fields))
        request('hr-lead', **dict(decision, request_id='2'))
        self.assertIn('Chờ duyệt · Tổng Giám đốc', request('hr-lead', **fields))
        self.assertIn('"unread": 2', request('ceo', '/notifications/count'))
        self.assertIn('Đơn nghỉ phép chờ duyệt', request('ceo', '/notifications'))
        request('qc-lead', '/notifications/leave', expected=404, request_id='3', stage='ceo')
        self.assertIn('id="leave-3"', request('ceo', '/notifications/leave', request_id='3', stage='ceo'))
        self.assertIn('"unread": 1', request('ceo', '/notifications/count'))
        request('hr-lead', expected=403, **dict(decision, request_id='2', stage='ceo'))
        refusal = dict(decision, action='reject', request_id='2', stage='ceo')
        request('ceo', expected=422, **refusal)
        request('ceo', **dict(refusal, note='Cần đổi lịch'))
        self.assertIn('Cần đổi lịch', request('sales-deputy'))

        first = dict(fields, start='2099-03-20', period='morning')
        invalid = request('employee', expected=422, **dict(first, end='2099-03-21'))
        self.assertIn('Đơn nghỉ nửa ngày chỉ áp dụng cho một ngày', invalid)
        self.assertIn('value="morning" selected', invalid)
        for identity, day, period, label in (
            ('4', '2099-03-20', 'morning', 'Buổi sáng (½ ngày)'),
            ('5', '2099-03-21', 'afternoon', 'Buổi chiều (½ ngày)'),
        ):
            self.assertIn(label, request('employee', **dict(fields, start=day, end='', period=period)))
            self.assertIn(label, request('hr-lead', '/notifications'))
            request('hr-lead', **dict(decision, request_id=identity, stage='hr'))
            self.assertIn(label, request('ceo'))
            request('ceo', **dict(decision, request_id=identity, stage='ceo'))
            self.assertIn(f'<td>{label}</td>', request('ceo', '/leave/schedule?date=' + day))
        stats = request('ceo', '/leave/schedule?date=2099-03-21&year=2099&department=sales')
        self.assertIn('Thống kê nghỉ năm 2099', stats)
        self.assertIn('<th scope="row">employee</th><td>0</td><td>3</td>', stats)
        self.assertNotIn('Thống kê nghỉ năm', request('colleague', schedule))

        with db:
            db.execute("""INSERT INTO leave_requests(applicant,department,kind,start_date,end_date,reason,stage,period)
                          VALUES ('employee','sales','annual',?,?,'Đơn cũ','department','morning')""", (today(), today()))
        request('sales-lead', **dict(decision, request_id='6', stage='department'))
        request('hr-lead', **dict(decision, request_id='6'))
        self.assertIn('1 người nghỉ · Xem thống kê năm', request('ceo', '/'))
