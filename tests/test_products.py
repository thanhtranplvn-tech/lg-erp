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
from products import add_lot, add_sku, confirm_lot, fill_lot_manufactured, initialize_products, lots, reserve_order, ship_order, stock


class OwnProductsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys = ON')
        initialize_products(self.db)
        self.sku = add_sku(self.db, {'name': 'Sản phẩm mẫu', 'pack': 'Hộp 30 viên', 'target': '10'})

    def test_generated_sku_skips_existing_manual_code(self):
        with self.db:
            self.db.execute("UPDATE own_skus SET sku='LG-000002' WHERE id=?", (self.sku,))
        created = add_sku(self.db, {'name': 'Sản phẩm mới', 'pack': 'Hộp', 'target': '10'})
        self.assertEqual(self.db.execute('SELECT id,sku FROM own_skus ORDER BY id').fetchall(),
                         [(self.sku, 'LG-000002'), (created, 'LG-000003')])

    def test_fill_date_on_legacy_lot(self):
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO own_lots(sku_id,lot,expiry,quantity,received_by) VALUES (?, 'LEGACY','2099-01-01',1,'warehouse')",
                (self.sku,),
            )
        self.assertEqual(lots(self.db, self.sku)[0][-1], '')
        fill_lot_manufactured(self.db, self.sku, cursor.lastrowid, '2025-03-01')
        self.assertEqual(lots(self.db, self.sku)[0][-1], '2025-03-01')

    def test_only_qc_passed_qa_released_unexpired_stock_can_be_sold(self):
        first = add_lot(self.db, {'sku_id': str(self.sku), 'lot': 'L1', 'manufactured': '2025-01-01', 'expiry': '2099-01-01', 'quantity': '12'}, 'warehouse')
        second = add_lot(self.db, {'sku_id': str(self.sku), 'lot': 'L2', 'manufactured': '2025-01-01', 'expiry': '2099-02-01', 'quantity': '8'}, 'warehouse')
        with self.assertRaises(ValueError):
            confirm_lot(self.db, first, 'release', 'qa')
        for lot in (first, second):
            confirm_lot(self.db, lot, 'pass', 'qc')
        confirm_lot(self.db, first, 'release', 'qa')
        self.assertEqual(stock(self.db)[0][4:8], (20, 0, 12, 0))
        order = reserve_order(self.db, {'sku_id': str(self.sku), 'customer': 'Đại lý mẫu', 'channel': 'Đại lý', 'quantity': '7', 'price': '120000'}, 'sales')
        self.assertEqual(stock(self.db)[0][4:8], (20, 7, 5, 5))
        with self.assertRaises(ValueError):
            reserve_order(self.db, {'sku_id': str(self.sku), 'customer': 'Đại lý mẫu', 'channel': 'Đại lý', 'quantity': '6', 'price': '120000'}, 'sales')
        confirm_lot(self.db, second, 'release', 'qa')
        ship_order(self.db, order, 'delivery')
        self.assertEqual(stock(self.db)[0][4:9], (13, 0, 13, 0, 840000))
        with self.assertRaises(ValueError):
            ship_order(self.db, order, 'delivery')

    def test_product_page_enforces_operational_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'test.sqlite3', 0) as server:
                with closing(sqlite3.connect(server.database)) as db:
                    add_user(db, 'admin', 'admin-test-password', 'admin')
                    add_user(db, 'qa-member', 'member-test-password', modules='products,qa')
                    admin = login(db, 'admin', 'admin-test-password')
                    qa = login(db, 'qa-member', 'member-test-password')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_product_page(f'http://127.0.0.1:{server.server_port}', admin, qa)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_product_page(self, base, admin, qa):
        def send(token, path, **fields):
            headers = {'Cookie': 'erp_session=' + token}
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            return urlopen(Request(base + path, data=data, headers=headers), timeout=5)

        with send(admin, '/module/products') as page:
            markup = page.read().decode()
            self.assertIn('ERP tự cấp mã SKU', markup)
            self.assertNotIn('name="sku"', markup)
        with send(admin, '/products/sku', name='SKU kiểm thử', pack='Hộp 30 viên', target='10') as page:
            markup = page.read().decode()
            self.assertIn('SKU kiểm thử', markup)
            self.assertIn('LG-000001', markup)
        fields = dict(sku_id='1', lot='LOT-HTTP', manufactured='2025-01-01', expiry='2099-01-01', quantity='8')
        with self.assertRaises(HTTPError) as bad_date:
            send(admin, '/products/lot', **dict(fields, expiry='2024-12-31'))
        self.assertEqual(bad_date.exception.code, 422)
        with send(admin, '/products/lot', **fields) as page:
            markup = page.read().decode()
            self.assertIn('Chờ QC', markup)
            self.assertIn('Ngày sản xuất 2025-01-01', markup)
        with self.assertRaises(HTTPError) as forbidden:
            send(qa, '/products/quality', sku_id='1', id='1', decision='pass')
        self.assertEqual(forbidden.exception.code, 403)
        with send(admin, '/products/quality', sku_id='1', id='1', decision='pass') as page:
            self.assertIn('QC đạt', page.read().decode())
        with send(qa, '/products/quality', sku_id='1', id='1', decision='release') as page:
            detail = page.read().decode()
            self.assertIn('QA đã duyệt', detail)
            self.assertNotIn('Giá trị đã giao', detail)
        with send(admin, '/') as page:
            self.assertIn('Cảnh báo tồn sản phẩm Life Gift', page.read().decode())
