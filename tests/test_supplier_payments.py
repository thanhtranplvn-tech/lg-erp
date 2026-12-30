import re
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
import supplier_payments as payments


class SupplierPaymentTest(unittest.TestCase):
    def test_permissions_approval_and_installments(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'payments.sqlite3', 0) as server, closing(sqlite3.connect(server.database)) as db:
                roles = {
                    'accountant': ('finance-hr', 'Kế toán', 'finance,reports'),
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
        request('accountant', post + '/1', 403, action='void', revision='5', note='Đã chi')
        self.check_corrections(request, db, route + '/2', post + '/2')
        self.check_proposal(request, db, route, post)

    def check_proposal(self, request, db, route, post):
        with db:
            db.execute("""INSERT INTO procurement_requests(id,author,department,cost_department,kind,title,reason,
                       urgency,due,equipment,location,impact,state,supplier,estimate,vat)
                       VALUES(3,'accountant','qc','qc','purchase','Vật tư','Thử','normal','2099-01-01',
                              '','','','approved',1,1000000,80000)""")
        request('accountant', post + '/new', action='submit', procurement='3', supplier='1', doc_ref='HD3',
                total='1080000', amount='1080000', due='2099-01-01', reason='Thanh toán theo đề xuất')
        request('head', post + '/3', action='review', revision='0')
        approval = request('director', route + '/3')
        self.assertIn('1.080.000 ₫', approval)
        token = re.search(r'name="proposal_basis" value="([^"]+)"', approval)[1]
        request('director', post + '/3', 422, action='approve', revision='1')
        request('director', post + '/3', action='approve', revision='1', proposal_basis=token)
        confirmation = request('accountant', route + '/3')
        token = re.search(r'name="proposal_basis" value="([^"]+)"', confirmation)[1]
        with db:
            db.execute("UPDATE procurement_requests SET state='planning' WHERE id=3")
        values = dict(action='pay', revision='2', payment_ref='UNC-3', paid_on='2026-01-01', proposal_basis=token)
        blocked = request('accountant', post + '/3', 422, **values)
        self.assertNotIn('value="pay"', blocked)
        self.assertIn('Trình Tổng giám đốc duyệt lại', blocked)
        self.assertEqual(db.execute('SELECT state,payment_ref FROM supplier_payment_requests WHERE id=3').fetchone(),
                         ('approved', None))

    def check_corrections(self, request, db, path, post):
        due = '/module/reports?section=finance&state=due'
        request('head', post, action='review', revision='0')
        request('director', post, action='approve', revision='1')
        adjustment = dict(action='edit', revision='2', amount='520000', due='2025-01-01',
                          reason='Chi đợt cuối <điều chỉnh>', note='Sai số khi nhập')
        request('director', post, 403, **adjustment)
        request('accountant', post, 422, **dict(adjustment, note=' '))
        request('accountant', post, 422, **dict(adjustment, amount='600001'))
        request('accountant', post, 422, **dict(adjustment, revision='1'))
        review = request('accountant', post, file=True, **adjustment)
        self.assertIn('Chờ Trưởng phòng duyệt sửa', review)
        self.assertIn('Chi đợt cuối &lt;điều chỉnh&gt;', review)
        self.assertNotIn('value="pay"', review)
        self.assertEqual(db.execute('SELECT amount,due FROM supplier_payment_requests WHERE id=2').fetchone(),
                         (600000, '2099-04-22'))
        self.assertIn(path, request('head', '/workplace/queue?work=decisions'))
        self.assertIn('Chờ Trưởng phòng duyệt sửa', request('head', '/notifications'))
        request('accountant', post, 403, action='approve_edit', revision='3')
        request('accountant', post, 403, action='pay', revision='3', paid_on='2025-01-01', payment_ref='UNC-222')
        request('head', post, 403, action='approve_void', revision='3')
        request('head', post, action='approve_edit', revision='3', amount='999999')
        self.assertEqual(db.execute('SELECT state,amount,due FROM supplier_payment_requests WHERE id=2').fetchone(),
                         ('ceo', 520000, '2025-01-01'))
        request('accountant', post, 403, action='pay', revision='4')
        request('director', post, action='approve', revision='4')
        self.assertIn(path + '#payment-changes', request('accountant', due))
        self.assertNotIn('#payment-changes', request('director', due))
        self.assertIn('520.000', request('director', due))
        request('accountant', post, action='void', revision='5', note='Đề nghị xóa nhầm')
        request('head', post, 422, action='decline_change', revision='6')
        request('head', post, action='decline_change', revision='6', note='Vẫn còn hiệu lực')
        self.assertIn(path, request('accountant', due))
        request('accountant', post, action='void', revision='7', note='Đã đối chiếu')
        request('head', post, 422, action='approve_void', revision='6')
        detail = request('head', post, action='approve_void', revision='8')
        for text in ('Đã xóa · Lưu lịch sử', 'Vẫn còn hiệu lực', 'Sai số khi nhập', 'invoice.txt',
                     '600.000 ₫', '520.000 ₫', 'Thanh toán đợt cuối', 'Duyệt xóa · head'):
            self.assertIn(text, detail)
        self.assertNotIn(path, request('accountant', due))
        request('accountant', post, 403, action='pay', revision='9')
        self.assertEqual(db.execute("""SELECT count(*) FROM supplier_payment_events e
                                      JOIN supplier_payment_audits a ON a.event=e.id WHERE request=2""").fetchone()[0], 10)


class PaymentChangeTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        payments.initialize_supplier_payments(self.db)
        self.db.executescript("""
            CREATE TABLE suppliers(id INTEGER PRIMARY KEY, name TEXT);
            INSERT INTO suppliers VALUES (1, 'NCC thử');
            INSERT INTO supplier_obligations(id,supplier,doc_ref,doc_key,total) VALUES (1,1,'HĐ','hd',1000);
            INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                VALUES (1,'creator',400,'2026-01-31','Gốc','approved');
            INSERT INTO supplier_payment_events(request,actor,action,note) VALUES (1,'ceo','approve','Trước nâng cấp');
        """)
        payments.initialize_supplier_payments(self.db)

    def save(self, actor, action, revision, **fields):
        scope = dict(actor=actor, finance=True, head=actor == 'head', ceo=False, admin=False)
        values = dict(amount='700', due='2026-01-30', reason='Sửa', note='Đối chiếu', action=action, revision=str(revision))
        return payments.save_payment(self.db, scope, 1, dict(values, **fields), None, '2026-01-01')

    def test_recheck_balance_at_review_and_restore_legacy_payment(self):
        self.save('staff', 'edit', 0)
        self.assertEqual(payments.obligation_summary(self.db, 1), (0, 400))
        with self.db:
            self.db.execute("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                               VALUES (1,'creator',450,'2026-01-31','Đợt 2','hr')""")
        with self.assertRaisesRegex(ValueError, 'vượt'):
            self.save('head', 'approve_edit', 1)
        self.assertEqual(payments.payment_rows(self.db, 1)['state'], 'edit_review')
        self.save('head', 'decline_change', 1)
        self.assertEqual(payments.payment_rows(self.db, 1)['state'], 'approved')
        self.assertEqual(payments.obligation_summary(self.db, 1), (0, 850))
        self.assertEqual(self.db.execute('SELECT count(*) FROM supplier_payment_audits').fetchone()[0], 2)
        self.save('staff', 'void', 2)
        self.assertEqual(payments.obligation_summary(self.db, 1), (0, 850))
        self.save('head', 'approve_void', 3)
        self.assertEqual(payments.obligation_summary(self.db, 1), (0, 450))
        staff = dict(actor='staff', finance=True, head=False, ceo=False, admin=False)
        self.assertEqual(payments.payment_notices(self.db, staff)[0][3], 'voided')

    def test_head_cannot_review_own_change_and_only_proposer_can_withdraw(self):
        self.save('head', 'void', 0)
        with self.assertRaises(PermissionError):
            self.save('head', 'approve_void', 1)
        with self.assertRaises(PermissionError):
            self.save('creator', 'withdraw_change', 1)
        self.save('head', 'withdraw_change', 1)
        self.assertEqual(payments.payment_rows(self.db, 1)['state'], 'approved')
        with self.assertRaises(ValueError):
            self.save('staff', 'edit', 0)
        self.assertEqual(payments.payment_rows(self.db, 1)['amount'], 400)
