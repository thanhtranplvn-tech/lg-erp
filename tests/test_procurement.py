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
                            'director': ('management', 'Tổng giám đốc'), 'outsider': ('sales', 'Nhân viên'),
                            'hr': ('finance-hr', 'Nhân sự')}
                tokens = {}
                for name, (team, job) in profiles.items():
                    username = name + '-test'
                    modules = 'tasks,finance' if name == 'finance' else 'tasks'
                    add_user(db, username, 'test-procurement-only', profile=(name, team, job), modules=modules)
                    tokens[name] = login(db, username, 'test-procurement-only')
                db.execute("INSERT INTO suppliers(id,name,phone,email,address) VALUES (1,'NCC kiểm nghiệm','','','')")
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens, db)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens, db):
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
            self.assertIn('Mua hóa chất QC', request(actor, '/notifications')[1].split('id="updates-heading"', 1)[1])
        self.assertEqual(request('planner', '/notifications', action='open_procurement', procurement_event='2')[0], path)
        actions, updates = request('planner', '/notifications')[1].split('id="updates-heading"', 1)
        self.assertIn('Mua hóa chất QC', actions)
        self.assertNotIn('Mua hóa chất QC', updates)
        self.assertIn('Chờ KHVT', request('qc', '/workplace/plans')[1])
        with self.assertRaises(HTTPError) as forbidden:
            request('outsider', path + '/files/2')
        self.assertEqual(forbidden.exception.code, 404)
        self.assertEqual(request('planner', path + '/files/2')[1], 'proof')
        with self.assertRaises(HTTPError) as wrong_role:
            request('finance', post + '/1', action='approve', revision='1')
        self.assertEqual(wrong_role.exception.code, 403)
        estimate = dict(method='buy', estimate='10000', vat_rate='10', vat='0', cost_department='qc', approach='Mua từ NCC')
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

        direct = dict(department='qc', kind='expense', urgency='normal', due='2099-02-10', route='direct',
                      title='Phí hồ sơ kiểm nghiệm', reason='Chi lệ phí đã xác định',
                      payment_recipient='Đơn vị kiểm nghiệm', estimate='250000', vat_rate='8', vat='0')
        direct_path, review = request('qc', post + '/new', action='submit', **direct)
        self.assertIn('Chờ Tổng giám đốc duyệt chi', review)
        self.assertIn(direct_path, request('director', '/workplace/queue')[1])
        self.assertNotIn(direct_path, request('planner', '/workplace/queue')[1])
        event = db.execute('SELECT max(id) FROM procurement_events WHERE request=3').fetchone()[0]
        self.assertIn(f'"procurement": {event}', request('director', '/notifications/count')[1])
        db.execute("UPDATE users SET department='management',position='Tổng giám đốc' WHERE username='outsider-test'")
        db.commit()
        self.assertIn(direct_path, request('outsider', '/workplace/queue')[1])
        self.assertIn('Phí hồ sơ kiểm nghiệm', request('outsider', '/notifications')[1])
        self.assertIn(f'"procurement": {event}', request('outsider', '/notifications/count')[1])
        self.assertEqual(request('outsider', '/notifications', action='open_procurement', procurement_event=event)[0], direct_path)
        actions, updates = request('outsider', '/notifications')[1].split('id="updates-heading"', 1)
        self.assertIn('Phí hồ sơ kiểm nghiệm', actions)
        self.assertNotIn('Phí hồ sơ kiểm nghiệm', updates)
        self.assertIn(direct_path, request('outsider', '/workplace/queue')[1])
        db.execute("UPDATE users SET department='sales',position='Nhân viên' WHERE username='outsider-test'")
        db.commit()
        with self.assertRaises(HTTPError) as revoked:
            request('outsider', '/notifications', action='open_procurement', procurement_event=event)
        self.assertEqual(revoked.exception.code, 404)
        with self.assertRaises(HTTPError) as not_approved:
            request('finance', post + '/3', action='pay_direct', revision='0', actual='250000')
        self.assertEqual(not_approved.exception.code, 403)
        self.assertIn('Duyệt và giao KT–NS chi', request('director', direct_path)[1])
        _, awaiting = request('director', post + '/3', action='approve_direct', revision='0')
        self.assertIn('Chờ KT–NS chi', awaiting)
        self.assertIn(direct_path, request('finance', '/workplace/queue')[1])
        self.assertNotIn(direct_path, request('hr', '/workplace/queue')[1])
        self.assertIn('Duyệt chi trực tiếp · Phí hồ sơ kiểm nghiệm', request('finance', '/notifications')[1])
        payment = dict(action='pay_direct', revision='1', actual='250000', actual_vat='20000',
                       paid_on='2026-01-01', payment_ref='UNC-TEST')
        with self.assertRaises(HTTPError) as without_finance:
            request('hr', post + '/3', **payment)
        self.assertEqual(without_finance.exception.code, 403)
        with self.assertRaises(HTTPError) as over_limit:
            request('finance', post + '/3', **dict(payment, actual='250001'))
        self.assertEqual(over_limit.exception.code, 422)
        with self.assertRaises(HTTPError) as future:
            request('finance', post + '/3', **dict(payment, paid_on='2099-02-10'))
        self.assertEqual(future.exception.code, 422)
        _, paid = request('finance', post + '/3', file=True, **payment)
        for value in ('Đã xác nhận chi', '270.000 ₫', 'UNC-TEST'):
            self.assertIn(value, paid)
        self.assertNotIn(direct_path, request('finance', '/workplace/queue')[1])
        with self.assertRaises(HTTPError) as duplicate:
            request('finance', post + '/3', **dict(payment, revision='2'))
        self.assertEqual(duplicate.exception.code, 403)

        converted, _ = request('qc', post + '/new', action='submit', **dict(common, title='Mua vật tư cần chi sớm'))
        request('planner', post + '/4', action='send_finance', revision='0', supplier='1',
                **dict(estimate, estimate='12500'))
        request('finance', post + '/4', action='send_executive', revision='1')
        choice = request('director', converted)[1]
        self.assertIn('Duyệt thực hiện', choice)
        self.assertIn('value="NCC kiểm nghiệm"', choice)
        request('director', post + '/4', action='approve_direct', revision='2', payment_recipient='NCC kiểm nghiệm')
        self.assertNotIn('/supplier-payments/new?procurement=4', request('finance', converted)[1])
        with self.assertRaises(HTTPError) as linked_duplicate:
            request('finance', '/records/supplier-payments/new', action='submit', procurement='4', supplier='1',
                    total='11000', amount='11000', doc_ref='HOA-DON-4', due='2099-02-10', reason='Trùng luồng chi')
        self.assertEqual(linked_duplicate.exception.code, 422)
        request('finance', post + '/4', action='return_direct', revision='3', note='Cần xác minh người nhận')
        self.assertNotIn(converted, request('finance', '/workplace/queue')[1])
        returned = request('qc', converted)[1]
        self.assertIn('Cần xác minh người nhận', returned.split('Xử lý bước này', 1)[0])

        cups = dict(common, title='Bộ cốc inox', route='direct', payment_recipient='Phòng Cơ điện',
                    name_1='Bộ cốc inox', quantity_1='6', unit_1='bộ', price_1='500.000', estimate='30000000',
                    vat_rate_1='8', vat='3000000')
        cups_path, draft = request('qc', post + '/new', action='submit', **cups)
        self.assertIn('Thành tiền trước VAT', draft)
        self.assertIn('3.000.000 ₫', draft)
        self.assertIn('240.000 ₫', draft)
        self.assertIn('3.240.000 ₫', draft)
        self.assertNotIn('30.000.000 ₫', draft)
        cups_id = int(cups_path.rsplit('/', 1)[-1])
        cups_post = f'{post}/{cups_id}'
        request('director', cups_post, action='approve_direct', revision='0')
        db.execute('UPDATE procurement_requests SET estimate=30000000 WHERE id=?', (cups_id,))
        db.commit()
        review = request('finance', cups_path)[1]
        self.assertIn('Tiền hàng theo vật tư', review)
        self.assertIn('3.000.000 ₫', review)
        self.assertIn('30.000.000 ₫', review)
        self.assertNotIn('value="pay_direct"', review)
        with self.assertRaises(HTTPError) as mismatch:
            request('finance', cups_post, **dict(payment, actual='3000000'))
        self.assertEqual(mismatch.exception.code, 422)
        request('director', cups_post, action='return_direct', revision='1', note='Đối chiếu 6 bộ theo đơn giá')
        request('qc', cups_post, action='submit', revision='2', **cups)
        verified = request('director', cups_post, action='approve_direct', revision='3')[1]
        self.assertIn('3.000.000 ₫', verified)
        _, paid = request('finance', cups_post, **dict(payment, revision='4', actual='3000000', actual_vat='240000'))
        self.assertIn('Đã xác nhận chi', paid)

        multiple = dict(cups, name_2='Vật tư B', quantity_2='2', unit_2='cái', price_2='100000', vat_rate_2='10',
                        name_3='Vật tư C', quantity_3='1', unit_3='cái', price_3='100000', vat_rate_3='0')
        with self.assertRaises(HTTPError) as missing_vat:
            request('qc', post + '/new', action='submit', **dict(multiple, vat_rate_3=''))
        self.assertEqual(missing_vat.exception.code, 422)
        multi_path, totals = request('qc', post + '/new', action='submit', **multiple)
        self.assertIn('3.300.000 ₫', totals)
        self.assertIn('260.000 ₫', totals)
        self.assertIn('3.560.000 ₫', totals)
        self.assertEqual(db.execute('SELECT estimate,vat FROM procurement_requests WHERE id=?',
                                    (multi_path.rsplit('/', 1)[-1],)).fetchone(), (3300000, 260000))
