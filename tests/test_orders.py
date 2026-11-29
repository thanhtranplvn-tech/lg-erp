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
from crm import add_customer, add_opportunity, initialize
from orders import ORDER_STEPS, advance_order, create_order, initialize_orders, order_by_id, set_schedule


class ContractOrdersTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        initialize(self.db)
        initialize_orders(self.db)
        customer = add_customer(self.db, {'name': 'Khách thử nghiệm', 'email': 'customer@example.com'})
        add_opportunity(self.db, dict(customer=str(customer), product='Viên nang mẫu', market='export', country='Nhật Bản', order_type='new', stage='new'))
        self.form = dict(opportunity='1', quantity='5000', unit='hộp', requested='2099-01-10')
        self.order = create_order(self.db, 'sales-user', self.form)

    def test_approvals_follow_roles_and_cannot_skip_qa(self):
        with self.assertRaises(ValueError):
            create_order(self.db, 'sales-user', self.form)
        with self.assertRaises(PermissionError):
            advance_order(self.db, self.order, 0, 'qc-user', {'qc'}, 'Hồ sơ tạm', '')
        with self.assertRaises(ValueError):
            advance_order(self.db, self.order, 2, 'sales-user', {'sales'}, 'Hợp đồng', '')
        set_schedule(self.db, self.order, 'sales-user', '2099-01-15')
        for index, step in enumerate(ORDER_STEPS):
            advance_order(self.db, self.order, index, step.permission, {step.permission}, f'HS-{index}', '')
        order = order_by_id(self.db, self.order)
        self.assertEqual(order.step, len(ORDER_STEPS))
        self.assertEqual(order.country, 'Nhật Bản')
        self.assertEqual(order.promised, '2099-01-15')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM order_events').fetchone()[0], len(ORDER_STEPS) + 2)

    def test_http_order_creation_and_permission_for_next_milestone(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'orders.sqlite3', 0) as server:
                with closing(sqlite3.connect(server.database)) as db:
                    customer = add_customer(db, {'name': 'Đối tác kiểm thử', 'email': 'order@example.com'})
                    add_opportunity(db, dict(customer=str(customer), product='Cốm thử nghiệm', market='domestic', order_type='new', stage='new'))
                    add_user(db, 'sales-user', 'order-test-only', modules='orders,crm,sales')
                    add_user(db, 'rd-user', 'order-test-only', modules='orders,rnd')
                    sales = login(db, 'sales-user', 'order-test-only')
                    rd = login(db, 'rd-user', 'order-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_flow(server.server_port, sales, rd)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_flow(self, port, sales, rd):
        base = f'http://127.0.0.1:{port}'

        def submit(token, path, **data):
            request = Request(base + path, data=urlencode(dict(csrf=fingerprint(token), **data)).encode(),
                              headers={'Cookie': 'erp_session=' + token})
            return urlopen(request, timeout=5)

        with submit(sales, '/orders', opportunity='1', quantity='5000', unit='hộp') as page:
            path = page.url.removeprefix(base)
            self.assertIn('GC-000001', page.read().decode())
        with self.assertRaises(HTTPError) as forbidden:
            submit(rd, path, action='advance', step='0', evidence='HS-00')
        self.assertEqual(forbidden.exception.code, 403)
        with submit(sales, path, action='advance', step='0', evidence='YC-01') as page:
            self.assertIn('YC-01', page.read().decode())
        with submit(rd, path, action='advance', step='1', evidence='MẪU-V02') as page:
            self.assertIn('MẪU-V02', page.read().decode())
