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
from purchase_budgets import amount_values


class PurchaseBudgetTest(unittest.TestCase):
    def test_vat_is_rounded_per_line(self):
        self.assertEqual(amount_values(dict(quantity='2,5', unit_price='10001', vat='8'))[-3:],
                         (25003, 2000, 27003))
        with self.assertRaises(ValueError):
            amount_values(dict(quantity='1', unit_price='500', vat='101'))
        with self.assertRaises(ValueError):
            amount_values(dict(quantity='-1', unit_price='500', vat='8'))

    def test_buyers_and_finance_track_multiple_suppliers(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'erp.sqlite3', 0) as server, closing(sqlite3.connect(server.database)) as db:
                tokens = {}
                for user, team, modules in (('buyer', 'planning', 'purchasing'), ('accountant', 'finance-hr', 'finance'),
                                            ('outsider', 'qa', 'qa')):
                    add_user(db, user, 'budget-test-only', profile=(user, team, 'Nhân viên'), modules=modules)
                    tokens[user] = login(db, user, 'budget-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_budget(server.server_port, db, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_budget(self, port, db, tokens):
        base = f'http://127.0.0.1:{port}'

        def request(actor, path, **fields):
            token = tokens[actor]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            request = Request(base + path, data=data, headers={'Cookie': f'erp_session={token}'})
            with urlopen(request, timeout=5) as page:
                return page.url.removeprefix(base), page.read().decode()

        self.assertIn('/purchase-budgets/new', request('buyer', '/module/purchasing')[1])
        self.assertIn('/purchase-budgets', request('accountant', '/module/finance')[1])
        path, _ = request('buyer', '/purchase-budgets/new', product='Sản phẩm mẫu')
        request('buyer', path, action='supplier', supplier_name='Nhà cung cấp A', arrival='2099-01-10')
        request('buyer', path, action='supplier', supplier_name='Nhà cung cấp B', arrival='2099-01-12')
        supplier_a, supplier_b = [str(row[0]) for row in db.execute(
            'SELECT id FROM purchase_budget_suppliers ORDER BY id')]
        request('buyer', path, action='item', supplier=supplier_a, kind='material', item_name='Nguyên liệu mẫu',
                unit='kg', quantity='10', unit_price='1000', vat='8')
        request('buyer', path, action='item', supplier=supplier_a, kind='packaging', item_name='Hộp mẫu',
                unit='hộp', quantity='25', unit_price='400', vat='10')
        request('buyer', path, action='item', supplier=supplier_b, kind='packaging', item_name='Tem nhãn',
                unit='cái', quantity='5', unit_price='300', vat='0')
        page = request('accountant', path)[1]
        for expected in ('23.300 ₫', '21.800 ₫', '1.500 ₫', '2099-01-10', '2099-01-12', 'Hộp mẫu', 'Tiền VAT'):
            self.assertIn(expected, page)
        self.assertNotIn('Thêm nhà cung cấp', page)
        with self.assertRaises(HTTPError) as read_only:
            request('accountant', path, action='supplier', supplier_name='Blocked', arrival='2099-01-12')
        self.assertEqual(read_only.exception.code, 403)
        with self.assertRaises(HTTPError) as private:
            request('outsider', path)
        self.assertEqual(private.exception.code, 403)
        another, _ = request('buyer', '/purchase-budgets/new', product='Hồ sơ khác')
        with self.assertRaises(HTTPError) as other_budget:
            request('buyer', another, action='supplier', supplier=supplier_a, supplier_name='Blocked', arrival='2099-01-12')
        self.assertEqual(other_budget.exception.code, 403)
