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


class QuoteFinanceTest(unittest.TestCase):
    def test_finance_review_and_legacy_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            with create_server(Path(tmp) / 'review.sqlite3', 0) as server, closing(sqlite3.connect(server.database)) as db:
                users = {
                    'admin': ('management', 'admin', ''),
                    'sales': ('sales', 'member', 'sales,tasks'),
                    'planner': ('planning', 'member', 'purchasing,tasks'),
                    'phuong': ('finance-hr', 'member', 'finance,quote_finance_review'),
                    'other-finance': ('finance-hr', 'member', 'finance,quote_finance_review'),
                    'ceo': ('management', 'member', 'reports,tasks,quote_final_approval'),
                }
                tokens = {}
                for actor, (team, role, modules) in users.items():
                    add_user(db, actor, 'quote-test-only', role, profile=(actor, team, 'Nhân viên'), modules=modules)
                    tokens[actor] = login(db, actor, 'quote-test-only')
                db.execute("INSERT INTO customers(name,phone,email,tax_code,address) VALUES ('Khách thử','','','','')")
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, db, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, db, tokens):
        base = f'http://127.0.0.1:{port}'
        settings = '/quotations/finance-settings'

        def request(actor, path, *, file=None, **fields):
            token = tokens[actor]
            headers = {'Cookie': f'erp_session={token}'}
            params = dict(csrf=fingerprint(token), **fields) if fields else {}
            body = urlencode(params).encode() if params else None
            if file:
                headers['Content-Type'] = 'multipart/form-data; boundary=quote-fixture'
                body = b''.join(f'--quote-fixture\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                                for key, value in params.items())
                filename, payload = file
                body += f'--quote-fixture\r\nContent-Disposition: form-data; name="attachment"; filename="{filename}"\r\n\r\n'.encode()
                body += payload + b'\r\n--quote-fixture--\r\n'
            with urlopen(Request(base + path, data=body, headers=headers), timeout=5) as page:
                return page.url.removeprefix(base), page.read().decode()

        def deny(actor, path, status, **fields):
            with self.assertRaises(HTTPError) as rejected:
                request(actor, path, **fields)
            self.assertEqual(rejected.exception.code, status)

        spec = dict(customer_id='1', product='Sản phẩm báo giá', specification='Mẫu thử', quantity='100 hộp',
                    due='2099-08-01', market_comparison='Căn cứ giá thử')
        fields = dict(prices='11.000 đồng', internal_cost='Giá vốn QC', valid_until='2099-08-21', lead_time='10 ngày')
        legacy, _ = request('sales', '/quotations/new', **dict(spec, due='2000-01-02'))
        with db:
            identity = legacy.rsplit('/', 1)[1]
            db.execute('DELETE FROM quotation_signing_workflows WHERE quotation_id=?', (identity,))
            db.execute('DELETE FROM quotation_finance_workflows WHERE quotation_id=?', (identity,))
        deny('planner', settings, 403, enabled='1')
        request('admin', settings, enabled='1')
        request('planner', legacy, action='receive', revision='0')
        self.assertIn('Đã trả Kinh doanh', request('planner', legacy, action='return', revision='1', **fields)[1])

        path, _ = request('sales', '/quotations/new', **spec)
        with db:
            db.execute('DELETE FROM quotation_signing_workflows WHERE quotation_id=?', (path.rsplit('/', 1)[1],))
        request('planner', path, action='receive', revision='0')
        deny('planner', path, 422, action='return', revision='1', **fields)
        request('planner', path, action='return', revision='1', finance_reviewer='phuong',
                file=('draft.txt', b'draft v1'), **fields)
        self.assertIn('Chờ KT–NS kiểm tra', request('phuong', path)[1])
        self.assertIn(path, request('phuong', '/workplace/queue')[1])
        self.assertNotIn(path, request('other-finance', '/quotations')[1])
        admin_list = request('admin', '/quotations?state=finance_review&owner=phuong')[1]
        self.assertIn(f'href="{path}"', admin_list)
        self.assertNotIn(f'href="{legacy}"', admin_list)
        self.assertNotIn('Giá vốn QC', admin_list)
        overdue = request('admin', '/quotations?deadline=overdue')[1]
        self.assertIn(f'href="{legacy}"', overdue)
        self.assertIn('02/01/2000', overdue)
        self.assertNotIn(f'href="{path}"', overdue)
        other_list = request('other-finance', '/quotations?state=finance_review&owner=phuong')[1]
        self.assertNotIn(f'href="{path}"', other_list)
        self.assertNotIn('<option value="phuong"', other_list)
        self.assertIn('Không tìm thấy báo giá phù hợp', other_list)
        deny('other-finance', path, 404)
        deny('other-finance', path + '/finance-draft/1', 404)
        deny('sales', path + '/finance-draft/1', 404)
        deny('sales', path, 403, action='submit_final', revision='2', market_comparison='So sánh')
        self.assertEqual(request('phuong', path + '/finance-draft/1')[1], 'draft v1')
        deny('phuong', path, 422, action='finance_return', revision='2')
        request('phuong', path, action='finance_return', revision='2', note='Bổ sung chi phí',
                file=('review.txt', b'feedback v1'))
        self.assertIn('Bổ sung chi phí', request('planner', path)[1])
        self.assertEqual(request('planner', path + '/finance-files/1')[1], 'feedback v1')
        request('planner', path, action='return', revision='3', finance_reviewer='other-finance',
                file=('v2.txt', b'approved draft'), **dict(fields, prices='12.000 đồng'))
        self.assertEqual(db.execute('SELECT version FROM quotations WHERE id=?', (path.rsplit('/', 1)[1],)).fetchone()[0], 2)
        deny('phuong', path, 404)
        deny('other-finance', path + '/finance-files/1', 404)
        self.assertNotIn('Bổ sung chi phí', request('sales', path)[1])
        request('other-finance', path, action='finance_approve', revision='4', note='Đã kiểm tra')
        self.assertIn('12.000 đồng', request('sales', path)[1])
        self.assertEqual(request('sales', path + '/result-files/2')[1], 'approved draft')
        deny('sales', path, 422, action='submit_final', revision='5', sales_price='13.000 đồng', market_comparison='So sánh')
        request('sales', path, action='submit_final', revision='5', market_comparison='So sánh thị trường')
        request('ceo', path, action='approve_final', revision='6')
        self.assertIn('Đã gửi khách', request('sales', path, action='sent', revision='7')[1])
