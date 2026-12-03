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


class ProcurementTest(unittest.TestCase):
    def test_purchase_and_repair_flow(self):
        with tempfile.TemporaryDirectory() as temp:
            with create_server(Path(temp) / 'erp.sqlite3', 0) as server, closing(sqlite3.connect(server.database)) as db:
                profiles = {'qc': ('qc', 'Nhân viên'), 'tech': ('maintenance', 'Nhân viên'),
                            'planner': ('planning', 'Nhân viên'), 'finance': ('finance-hr', 'Trưởng phòng'),
                            'director': ('management', 'Tổng giám đốc'), 'outsider': ('sales', 'Nhân viên')}
                tokens = {}
                for name, (team, job) in profiles.items():
                    username = name + '-test'
                    add_user(db, username, 'test-procurement-only', profile=(name, team, job), modules='tasks')
                    tokens[name] = login(db, username, 'test-procurement-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens):
        base = f'http://127.0.0.1:{port}'
        post = '/records/procurement-requests'
        route = '/procurement-requests'

        def request(actor, url, file=None, **fields):
            token = tokens[actor]
            headers = {'Cookie': f'erp_session={token}'}
            fields = dict(csrf=fingerprint(token), **fields) if fields else {}
            data = urlencode(fields).encode() if fields else None
            if file:
                headers['Content-Type'] = 'multipart/form-data; boundary=erp-test'
                data = b''.join(f'--erp-test\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                                for key, value in fields.items())
                data += b'--erp-test\r\nContent-Disposition: form-data; name="attachment"; filename="report.txt"\r\n\r\nproof\r\n--erp-test--\r\n'
            with urlopen(Request(base + url, data=data, headers=headers), timeout=5) as page:
                return page.url.removeprefix(base), page.read().decode()

        request('qc', '/workplace/plans', action='create', title='Kế hoạch kiểm nghiệm',
                starts='2099-02-01', due='2099-02-10')
        self.assertIn('new?plan=1', request('qc', '/workplace/plans')[1])
        common = dict(department='qc', kind='purchase', urgency='normal', due='2099-02-10',
                      title='Mua hóa chất QC', reason='Kiểm nghiệm', plan='1',
                      name_1='Hóa chất mẫu', quantity_1='2,5', unit_1='chai', price_1='5000')
        path, draft = request('qc', post + '/new', action='draft', **common)
        self.assertIn('Bản nháp', draft)
        with self.assertRaises(HTTPError) as private:
            request('finance', path)
        self.assertEqual(private.exception.code, 404)
        request('qc', post + '/1', file=True, action='submit', revision='0', **common)
        for actor in ('planner', 'finance'):
            self.assertIn('Mua hóa chất QC', request(actor, '/notifications')[1])
        self.assertEqual(request('planner', '/notifications', action='open_procurement', procurement_event='2')[0], path)
        self.assertNotIn('Mua hóa chất QC', request('planner', '/notifications')[1])
        self.assertIn('Chờ KHVT', request('qc', '/workplace/plans')[1])
        with self.assertRaises(HTTPError) as forbidden:
            request('outsider', path + '/files/2')
        self.assertEqual(forbidden.exception.code, 404)
        self.assertEqual(request('planner', path + '/files/2')[1], 'proof')
        with self.assertRaises(HTTPError) as wrong_role:
            request('finance', post + '/1', action='approve', revision='1')
        self.assertEqual(wrong_role.exception.code, 403)
        estimate = dict(method='buy', estimate='10000', vat='1000', cost_department='qc', approach='Mua từ NCC')
        request('planner', post + '/1', action='send_finance', revision='1', **estimate)
        request('finance', post + '/1', action='return_planning', revision='2', note='Kiểm tra lại đơn giá')
        request('planner', post + '/1', action='send_finance', revision='3', **estimate)
        request('finance', post + '/1', action='send_executive', revision='4')
        request('director', post + '/1', action='approve', revision='5')
        request('planner', post + '/1', action='start', revision='6')
        request('planner', post + '/1', action='deliver', revision='7')
        request('qc', post + '/1', action='accept', revision='8')
        request('finance', post + '/1', action='close', revision='9', actual='11000', actual_vat='1000')
        report = request('finance', route + '?' + urlencode(dict(department='qc', q='Hóa')))[1]
        for expected in ('11.000 ₫', '12.000 ₫', 'Hóa chất mẫu', 'Đã hoàn tất'):
            self.assertIn(expected, report)
        repair = dict(department='maintenance', kind='repair', urgency='urgent', due='2099-02-10',
                      title='Sửa máy đóng gói', reason='Máy dừng', equipment='Máy số 1')
        repair_path, _ = request('tech', post + '/new', action='submit', **repair)
        self.assertEqual(repair_path, route + '/2')
        request('planner', post + '/2', action='internal', revision='0', method='internal',
                approach='Cơ điện sửa tại chỗ', note='Không phát sinh chi phí')
        request('tech', post + '/2', action='accept', revision='1')
        with self.assertRaises(HTTPError) as unapproved_cost:
            request('finance', post + '/2', action='close', revision='2', actual='1000')
        self.assertEqual(unapproved_cost.exception.code, 422)
        request('finance', post + '/2', action='close', revision='2', actual='0')
        self.assertIn('Máy số 1', request('director', route + '?kind=repair')[1])
