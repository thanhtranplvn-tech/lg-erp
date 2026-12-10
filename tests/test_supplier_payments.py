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


class SupplierPaymentTest(unittest.TestCase):
    def test_permissions_approval_and_installments(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'payments.sqlite3', 0) as server, closing(sqlite3.connect(server.database)) as db:
                roles = {
                    'accountant': ('finance-hr', 'Kế toán', 'finance'),
                    'head': ('finance-hr', 'Trưởng phòng Kế toán – Nhân sự', 'finance'),
                    'director': ('management', 'Tổng Giám đốc', 'reports'),
                    'sales': ('sales', 'Nhân viên', 'finance'),
                }
                tokens = {}
                for actor, (team, title, modules) in roles.items():
                    add_user(db, actor, 'payments-fixture-only', profile=(actor, team, title), modules=modules)
                    tokens[actor] = login(db, actor, 'payments-fixture-only')
                db.execute("INSERT INTO suppliers(id,name,phone,email,address) VALUES (1,'NCC thử','','','')")
                db.execute("INSERT INTO purchase_budgets(id,product,note,author) VALUES (10,'Dự chi thử','','accountant')")
                db.execute("INSERT INTO purchase_budget_suppliers(budget_id,name,arrival,supplier_ref) VALUES (10,'NCC thử','2099-04-20',1)")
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
        route, post = '/supplier-payments', '/records/supplier-payments'

        def request(actor, url, status=200, *, file=None, **fields):
            token = tokens[actor]
            headers = {'Cookie': f'erp_session={token}'}
            params = dict(csrf=fingerprint(token), **fields) if fields else {}
            body = urlencode(params).encode() if params else None
            if file:
                headers['Content-Type'] = 'multipart/form-data; boundary=payments'
                body = b''.join(f'--payments\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                                for key, value in params.items())
                body += b'--payments\r\nContent-Disposition: form-data; name="attachment"; filename="invoice.txt"\r\n\r\nproof\r\n--payments--\r\n'
            try:
                response = urlopen(Request(base + url, data=body, headers=headers), timeout=5)
            except HTTPError as error:
                response = error
            with response:
                self.assertEqual(response.code, status)
                return response.read().decode()

        self.assertIn(route, request('accountant', '/module/finance'))
        self.assertIn(route + '/new?budget=10', request('accountant', '/purchase-budgets/10'))
        self.assertIn('NCC-000001', request('accountant', route + '/new?budget=10'))
        self.assertNotIn(route + '/new', request('director', route))
        request('sales', route, 403)
        fields = dict(action='submit', supplier='1', doc_ref='HĐ-001', total='1000000', budget='10', amount='400000',
                      due='2099-04-20', reason='Đặt cọc')
        detail = request('accountant', post + '/new', file=True, **fields)
        self.assertIn('Chờ Trưởng phòng KT–NS', detail)
        self.assertIn('Dự chi DC-000010', detail)
        self.assertIn('TT-000001', request('head', '/notifications'))
        self.assertIn(route + '/1', request('head', '/workplace/queue'))
        review = request('head', route + '/1')
        start, end = review.index('<h2>Chứng từ đính kèm</h2>'), review.index('<h2>Xử lý đề nghị</h2>')
        self.assertLess(start, end)
        documents = review[start:end]
        file_path = route + '/1/files/1'
        self.assertIn(f'href="{file_path}?preview=1" title="Xem trước">invoice.txt', documents)
        self.assertIn(f'href="{file_path}" download>Tải xuống', documents)
        self.assertIn('Gửi đề nghị · accountant', documents)
        request('accountant', post + '/1', 403, action='review', revision='0')
        request('director', post + '/1', 403, action='approve', revision='0')
        self.assertEqual(request('head', file_path), 'proof')
        self.assertIn('<pre class="record-text">proof</pre>', request('head', file_path + '?preview=1'))
        request('sales', file_path, 403)
        request('sales', file_path + '?preview=1', 403)
        request('head', post + '/1', 422, action='return', revision='0')
        request('head', post + '/1', action='return', revision='0', note='Bổ sung căn cứ chi')
        request('accountant', post + '/1', action='resubmit', revision='1', amount='400000', due=fields['due'], reason='Đã bổ sung')
        request('head', post + '/1', action='review', revision='2')
        db.execute("UPDATE users SET active=0 WHERE username='director'")
        db.commit()
        self.assertIn('Chưa có tài khoản đang hoạt động đủ điều kiện duyệt bước này', request('accountant', route + '/1'))
        db.execute("UPDATE users SET active=1 WHERE username='director'")
        db.commit()
        self.assertNotIn('Chưa có tài khoản đang hoạt động', request('accountant', route + '/1'))
        self.assertIn('TT-000001', request('director', '/notifications'))
        self.assertIn(route + '/1', request('director', '/workplace/queue'))
        notice = dict(action='open_payment', payment_event='4')
        self.assertIn('TT-000001', request('director', '/notifications', **notice))
        self.assertIn('TT-000001', request('director', '/notifications', **notice))
        self.assertNotIn('TT-000001', request('director', '/notifications'))
        self.assertIn(route + '/1', request('director', '/workplace/queue'))
        request('sales', '/notifications', 404, **notice)
        request('director', post + '/1', action='approve', revision='3')
        self.assertIn('Đã duyệt · Chờ chi', request('director', '/notifications', **notice))
        request('accountant', post + '/1', action='pay', revision='4', paid_on='2026-01-01', payment_ref='UNC-123')
        self.assertIn('Còn phải trả</dt><dd>600.000 ₫', request('accountant', route + '/1'))
        installments = dict(action='submit', obligation='1', due='2099-04-22', reason='Thanh toán đợt cuối')
        request('accountant', post + '/new', 422, amount='600001', **installments)
        request('accountant', post + '/new', amount='600000', **installments)
        request('accountant', post + '/new', 422, **dict(fields, amount='1'))
        request('head', route + '/2/files/1?preview=1', 404)
        self.assertIn('Còn được đề nghị chi</dt><dd>0 ₫', request('accountant', route + '/2'))
        self.assertIn('TT-000002', request('director', route + '?q=TT-000002'))
