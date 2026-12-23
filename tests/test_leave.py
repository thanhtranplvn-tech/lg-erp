import re
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from html import unescape
from pathlib import Path
from unittest.mock import patch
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
        employee_row = '<th scope="row">employee</th>'
        self.assertNotIn(employee_row, request('ceo', schedule))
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
        self.assertNotIn(employee_row, request('ceo', schedule))
        request('ceo', **dict(decision, stage='ceo'))
        self.assertIn('Đã duyệt', request('employee'))
        for actor in ('ceo', 'hr-lead', 'colleague'):
            listing = request(actor, schedule)
            self.assertIn(employee_row, listing)
            self.assertNotIn(fields['reason'], listing)
        self.assertNotIn(employee_row, request('qc-lead', schedule))
        self.assertNotIn(employee_row, request('ceo', schedule + '&department=qc'))
        self.assertIn(employee_row, request('ceo', '/leave/schedule?date=2099-03-11'))
        self.assertNotIn(employee_row, request('ceo', '/leave/schedule?date=2099-03-12'))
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

        self.exercise_pay_period(request, db)

    def exercise_pay_period(self, request, db):
        def leave(start, end, *, applicant='employee', department='sales', kind='annual', period='full', stage='approved'):
            return applicant, department, kind, start, end, stage, period

        with db:
            db.executemany("""INSERT INTO leave_requests(applicant,department,kind,start_date,end_date,reason,stage,period)
                              VALUES (?,?,?,?,?,'Lý do cần giữ riêng',?,?)""", (
                leave('2098-02-28', '2098-03-02'),
                leave('2098-03-01', '2098-03-01', period='morning'),
                leave('2098-03-02', '2098-03-02', kind='unpaid', period='morning'),
                leave('2098-03-03', '2098-03-03', kind='unpaid', period='morning'),
                leave('2098-03-03', '2098-03-03', kind='unpaid', period='afternoon'),
                leave('2098-03-01', '2098-03-01', kind='unpaid', stage='rejected'),
                leave('2098-03-03', '2098-03-03', kind='other', stage='hr'),
                leave('2098-03-04', '2098-03-04'),
                leave('2098-03-31', '2098-04-01'),
                leave('2097-12-31', '2098-01-01'),
                leave('2096-02-28', '2096-03-01'),
                leave('2098-03-01', '2098-03-01', applicant='sales-deputy', kind='other', period='afternoon'),
                leave('2098-03-01', '2098-03-01', applicant='qc-lead', department='qc', kind='unpaid'),
            ))
            db.execute("UPDATE users SET active=0 WHERE username='sales-deputy'")

        def pay_rows(page):
            report = re.search(r'<section\b[^>]*\bid="leave-pay-period"[^>]*>(.*?)</section>', page, re.S)
            self.assertIsNotNone(report, 'The company-wide leave schedule should have a payroll period report')
            self.assertNotIn('Lý do cần giữ riêng', report[1])
            rows = []
            for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', report[1], re.S):
                cells = re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', row, re.S)
                rows.append([unescape(re.sub(r'<[^>]+>', ' ', cell)).strip() for cell in cells])
            return rows

        schedule = '/leave/schedule?start=2098-03-01&end=2098-03-03'
        with patch('leave_requests.today', return_value='2098-03-03'):
            default_report = request('hr-lead', '/leave/schedule')
        self.assertIn('name="start" type="date" value="2098-03-01"', default_report)
        self.assertIn('name="end" type="date" value="2098-03-03"', default_report)
        self.assertEqual(pay_rows(default_report), pay_rows(request('hr-lead', schedule)))
        weekly = request('hr-lead', schedule + '&date=2098-03-01')
        self.assertEqual(weekly.count('aria-current="date"'), 1)
        self.assertIn('01/03/2098, 2 người nghỉ', weekly)
        self.assertIn('01/03/2098, 1 người nghỉ', request('colleague', schedule + '&date=2098-03-01&department=qc'))
        self.assertIn('03/03/2098, 1 người nghỉ', request('hr-lead', schedule + '&date=2098-03-03'))
        self.assertNotIn('Lý do cần giữ riêng', weekly)
        self.assertEqual(weekly.count('<select name="department">'), 1)
        self.assertIn('href="#leave-year"', weekly)
        self.assertIn('03/03/2098, 0 người nghỉ', request('qc-lead', schedule + '&date=2098-03-03'))
        company = pay_rows(request('hr-lead', schedule))
        self.assertIn(['Nhân viên', 'Phòng ban', 'Nghỉ phép năm', 'Nghỉ không lương', 'Nghỉ khác',
                       'Cần đối chiếu', 'Tổng ngày nghỉ'], company)
        employees = {cells[0].split()[0]: cells[1:] for cells in company if len(cells) > 1}
        self.assertEqual(employees['employee'][-5:], ['1,5', '1', '0', '0,5', '3'])
        self.assertEqual(employees['sales-deputy'][-5:], ['0', '0', '0,5', '0', '0,5'])
        self.assertEqual(employees['qc-lead'][-5:], ['0', '1', '0', '0', '1'])
        sales_page = request('ceo', schedule + '&department=sales')
        picker = re.search(r'<select name="employee">(.*?)</select>', sales_page, re.S)[1]
        self.assertIn('value="employee"', picker)
        self.assertIn('value="sales-deputy"', picker)
        self.assertNotIn('value="qc-lead"', picker)
        sales = pay_rows(sales_page)
        switched = request('hr-lead', schedule + '&department=sales&employee=qc-lead')
        self.assertEqual(pay_rows(switched), sales)
        self.assertIn('name="employee" value=""', switched)
        self.assertNotIn('employee=qc-lead', switched)
        self.assertNotIn('leave-other-teams', request('colleague', schedule))
        self.assertFalse(any(cells[0].startswith('qc-lead') for cells in sales))
        selected = pay_rows(request('hr-lead', schedule + '&department=sales&employee=sales-deputy'))
        self.assertFalse(any(cells[0].startswith('employee') for cells in selected))
        self.assertTrue(any(cells[0].startswith('sales-deputy') for cells in selected))
        self.assertNotIn('id="leave-pay-period"', request('colleague', schedule + '&employee=qc-lead'))
        request('hr-lead', '/leave/schedule?start=2098-03-01', expected=422)
        request('hr-lead', '/leave/schedule?start=2098-03-02&end=2098-03-01', expected=422)
        request('hr-lead', '/leave/schedule?start=2098-02-30&end=2098-03-03', expected=422)
        request('hr-lead', '/leave/schedule?start=2098-03-01&end=2099-03-02', expected=422)

        filters = '&department=sales&employee=employee'
        month = pay_rows(request('hr-lead', '/leave/schedule?period=month&month=2098-03' + filters))
        expected_month = pay_rows(request('hr-lead', '/leave/schedule?start=2098-03-01&end=2098-03-31' + filters))
        self.assertEqual(month, expected_month)
        self.assertEqual(month[1][-5:], ['3,5', '1', '0', '0,5', '5'])

        annual = pay_rows(request('hr-lead', '/leave/schedule?period=year&pay_year=2098' + filters))
        expected_annual = pay_rows(request('hr-lead', '/leave/schedule?start=2098-01-01&end=2098-12-31' + filters))
        self.assertEqual(annual, expected_annual)
        self.assertEqual(annual[1][-5:], ['6,5', '1', '0', '0,5', '8'])

        leap = pay_rows(request('hr-lead', '/leave/schedule?period=month&month=2096-02' + filters))
        self.assertEqual(leap[1][-4:], ['2', '0', '0', '2'])
        request('hr-lead', '/leave/schedule?period=month&month=2098-13', expected=422)
        request('hr-lead', '/leave/schedule?period=year&pay_year=99', expected=422)
        self.assertNotIn('id="leave-pay-period"', request('colleague', '/leave/schedule?period=year&pay_year=99'))
