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


class ResearchIntakeTest(unittest.TestCase):
    def test_crm_to_research_requires_payment_or_ceo_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'research.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                tokens = {}
                for actor, department, position, modules in (
                    ('seller', 'sales', 'Kinh doanh', 'crm,sales,tasks'),
                    ('other-seller', 'sales', 'Kinh doanh', 'crm,sales,tasks'),
                    ('accountant', 'finance-hr', 'Kế toán', 'finance'),
                    ('director', 'management', 'Tổng Giám đốc', 'reports'),
                    ('researcher', 'rnd', 'Nhân viên nghiên cứu', 'rnd,tasks'),
                ):
                    add_user(db, actor, 'intake-fixture-only', profile=(actor, department, position), modules=modules)
                    tokens[actor] = login(db, actor, 'intake-fixture-only')
                db.execute("INSERT INTO customers(id,name,owner) VALUES (800,'Khách nghiên cứu','seller')")
                db.execute("""INSERT INTO opportunities(id,customer_id,product,stage,market,order_type)
                              VALUES (800,800,'Sản phẩm thử','new','domestic','new')""")
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens):
        url = '/records/research-requests'

        def visit(actor, path, status=200, **fields):
            token = tokens[actor]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            headers = {'Cookie': f'erp_session={token}'}
            try:
                page = urlopen(Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers), timeout=8)
            except HTTPError as error:
                page = error
            with page:
                self.assertEqual(page.code, status)
                return page.read().decode()

        crm = visit('seller', '/crm')
        self.assertIn(f'{url}/new?customer=800', crm)
        self.assertIn(f'{url}/new?opportunity=800', crm)
        self.assertIn('value="Sản phẩm thử"', visit('seller', f'{url}/new?opportunity=800'))
        values = dict(action='create', customer_id='800', product='Sản phẩm thử', dosage='Bột hòa tan',
                      due='2099-01-01', description='Đề bài nghiên cứu của khách')
        visit('other-seller', f'{url}/new', 403, **values)
        draft = visit('seller', f'{url}/new', opportunity_id='800', **values)
        self.assertIn('Chờ ký hợp đồng', draft)
        self.assertIn('Bột hòa tan', draft)
        first = f'{url}/1'
        extra = dict(product_3='Mẫu viên', dosage_3='Viên nang')
        visit('other-seller', first, 403, **dict(extra, action='edit_products', revision='0'))
        edited = visit('seller', first, **dict(values, **extra, action='edit_products', revision='0'))
        self.assertIn('Mẫu viên', edited)
        self.assertIn('Viên nang', edited)
        self.assertIn('Bột hòa tan', edited)
        visit('seller', first, 422, **dict(values, **extra, action='edit_products', revision='0'))
        visit('researcher', first, 404)
        visit('seller', first, 403, action='confirm_payment', revision='1', receipt='GD-001')
        self.assertIn('Chờ xác nhận thanh toán', visit('seller', first, action='sign', revision='1',
                                                      contract_ref='HD-NC-01', signed_on='2026-01-01'))
        self.assertIn('Xác nhận phí nghiên cứu', visit('accountant', '/notifications'))
        self.assertIn(first, visit('accountant', '/workplace/queue'))
        visit('researcher', first, 404)
        paid = visit('accountant', first, action='confirm_payment', revision='2', receipt='GD-001')
        self.assertIn('Đã thanh toán', paid)
        task = re.search(r'href="(/workplace/[0-9]+)">Theo dõi tiến độ R&amp;D', visit('researcher', first))[1]
        self.assertIn('Sản phẩm thử', visit('researcher', task))
        self.assertIn('Mẫu viên', visit('researcher', task))
        self.assertIn('Viên nang', visit('researcher', task))
        self.assertIn(first, visit('researcher', task))
        self.assertIn('Sản phẩm thử', visit('researcher', '/notifications'))
        self.assertIn(first, visit('seller', '/crm'))
        visit('seller', first, 403, **dict(values, action='edit_products', revision='3'))
        visit('seller', f'{url}/new', 422, opportunity_id='800', **values)

        supported = dict(values, product='Mẫu hỗ trợ', product_2='Mẫu dạng gel', contract_status='signed',
                         contract_ref='HD-NC-02', signed_on='2026-01-01')
        invalid = visit('seller', f'{url}/new', 422, **supported)
        self.assertIn('value="Mẫu dạng gel"', invalid)
        visit('seller', f'{url}/new', **dict(supported, dosage_2='Gel'))
        second = f'{url}/2'
        visit('seller', second, action='request_support', revision='0', note='Hỗ trợ mẫu thử')
        visit('seller', second, 403, **dict(values, action='edit_products', revision='1'))
        self.assertIn('Duyệt hỗ trợ phí nghiên cứu', visit('director', '/notifications'))
        visit('researcher', second, 404)
        visit('seller', second, 403, action='approve_support', revision='1')
        returned = visit('director', second, action='return_support', revision='1', note='Bổ sung lý do')
        self.assertIn('Bổ sung lý do', returned)
        visit('seller', second, action='request_support', revision='2', note='Khách đã xác nhận đề bài')
        visit('director', second, 422, action='approve_support', revision='1')
        approved = visit('director', second, action='approve_support', revision='3')
        self.assertIn('TGĐ đã duyệt hỗ trợ', approved)
        self.assertIn('Mẫu dạng gel', approved)
        self.assertIn('Mẫu hỗ trợ', visit('researcher', f'{url}'))
        self.assertNotIn('GD-001', visit('researcher', first))
