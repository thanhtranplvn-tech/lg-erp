import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor

import app
import auth
import crm
import deliveries
import test_quality_lots


class DeliveryHandoffTest(unittest.TestCase):
    form = dict(action='create', quantity='6', due='2098-01-01', phone='123456',
                recipient='Người nhận', address='Địa chỉ giao hàng')

    @classmethod
    def setUpClass(cls):
        cls.fixture = test_quality_lots.QualityLotTest()
        cls.addClassCleanup(cls.fixture.doCleanups)
        cls.fixture.setUp()
        cls.seed = sqlite3.connect(':memory:')
        cls.addClassCleanup(cls.seed.close)
        cls.raw = cls.fixture.release_material()
        cls.fixture.db.backup(cls.seed)

    def setUp(self):
        self.db, self.request, self.action = self.fixture.db, self.fixture.request, self.fixture.action
        self.seed.backup(self.db)
        with self.db:
            self.customer = self.db.execute(
                "INSERT INTO customers(name,owner) VALUES ('Khách hàng mẫu','sales')").lastrowid
        _, self.case = self.fixture.enable_order_lot('TP-BANGIAO', customer=self.customer)
        self.lot = self.case.rsplit('/', 1)[1]
        self.new = f'/deliveries/new/{self.lot}'
        self.action('warehouse', self.case, 'allocate', 0, material_case_id=self.raw.rsplit('/', 1)[1], quantity='1')
        self.action('production', self.case, 'start', 1)
        self.action('production', self.case, 'finish', 2, manufactured='2025-06-01', expiry='2099-06-01', output='15')
        self.action('qc-staff', self.case, 'test', 3, code='QC-TP-BANGIAO', standard='TCCS-TP',
                    result='pass', conclusion='Đạt')

    def release(self):
        self.action('qa-lead', self.case, 'release_finished', 4, note='Đã rà soát hồ sơ lô')

    def queue(self, actor='sales'):
        user = auth.session_user(self.db, self.fixture.tokens[actor])
        scope = deliveries.scope_for(user, app.allowed_modules(user))
        before = self.db.total_changes
        items = list(deliveries.queue(self.db, scope))
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(len(items), len({item[0] for item in items}))
        return {item[0]: item[1:] for item in items}

    def gaps(self, day='2099-06-01'):
        before = self.db.total_changes
        admin = auth.session_user(self.db, self.fixture.tokens['admin'])
        count = sum(total for _, total in deliveries.ready_owner_gaps(self.db, admin, app.allowed_modules, day))
        self.assertEqual(self.db.total_changes, before)
        return count

    def test_gap_count_uses_active_accounts_and_actual_sales_access(self):
        with self.db:
            self.db.execute("UPDATE customers SET owner=NULL WHERE id=?", (self.customer,))
        self.assertEqual(self.gaps(), 0)
        self.release()
        self.assertEqual(self.gaps(), 1)
        self.assertEqual(self.gaps('2099-06-02'), 0)
        review = '1 lô cần kiểm tra người phụ trách CRM'
        page = self.request('admin', '/workplace/queue')[1]
        self.assertIn(review, page)
        self.assertIn(f'href="/crm#customer-{self.customer}"', page)
        self.assertIn(f'id="customer-{self.customer}"', self.request('admin', '/crm')[1])
        for actor in ('sales','warehouse','qa-lead'):
            self.assertNotIn(review, self.request(actor, '/workplace/queue')[1])
            user = auth.session_user(self.db, self.fixture.tokens[actor])
            self.assertEqual(deliveries.ready_owner_gaps(self.db, user, app.allowed_modules, '2099-06-01'), [])
        for owner in ('', 'deleted-user', 'warehouse', 'qa-lead', 'admin'):
            with self.subTest(owner=owner), self.db:
                self.db.execute('UPDATE customers SET owner=? WHERE id=?', (owner, self.customer))
                self.assertEqual(self.gaps(), 1)
        with self.db:
            self.db.execute("UPDATE customers SET owner='sales' WHERE id=?", (self.customer,))
        for active, locked, department, modules, expected in (
            (0, 0, 'sales', 'sales,crm', 1), (1, 1, 'sales', 'sales,crm', 1),
            (1, 0, 'sales', 'tasks,delivery', 1), (1, 0, 'planning', 'sales,crm', 1),
            (1, 0, 'planning', 'crm,department_membership_sales', 0),
            (1, 0, 'sales', None, 0), (1, 0, 'sales', 'sales', 0), (1, 0, 'sales', 'crm', 0),
        ):
            with self.subTest(active=active, locked=locked, department=department, modules=modules), self.db:
                self.db.execute("UPDATE users SET active=?,locked=?,department=?,modules=? WHERE username='sales'",
                                (active, locked, department, modules))
                self.assertEqual(self.gaps(), expected)
                if active and not locked:
                    self.assertEqual(self.new in self.queue(), not expected)
        self.request('sales', self.new, **self.form)
        with self.db:
            self.db.execute("UPDATE users SET active=0 WHERE username='sales'")
        self.assertEqual(self.gaps(), 0)

    def test_only_current_crm_owner_gets_live_link_and_unassigned_stays_manual(self):
        auth.add_user(self.db, 'seller', 'test-delivery-handoff', profile=('Kinh doanh 2', 'sales', 'Nhân viên'),
                      modules='tasks,crm,sales,products')
        self.fixture.tokens['seller'] = auth.login(self.db, 'seller', 'test-delivery-handoff')
        self.assertNotIn(self.new, self.queue())
        self.release()
        title, detail, due = self.queue()[self.new]
        self.assertIn('Khách hàng mẫu', title)
        self.assertIn('TP-BANGIAO', detail)
        self.assertIn('15 hộp', detail)
        self.assertEqual(due, '')
        self.assertIn(f'href="{self.new}"', self.request('sales', '/workplace/queue?module=deliveries')[1])
        self.request('sales', self.new)
        for actor in ('seller', 'qa-lead', 'warehouse', 'production'):
            self.assertNotIn(self.new, self.queue(actor))
        self.request('seller', self.new, expected=404)
        crm.handover_customer(self.db, self.customer, 'admin',
                              dict(current_owner='sales', owner='seller', note='Bàn giao chăm sóc khách hàng'))
        self.assertNotIn(self.new, self.queue())
        self.request('sales', self.new, expected=404, **self.form)
        self.assertIn(self.new, self.queue('seller'))
        self.assertEqual(self.gaps(), 0)
        self.request('seller', self.new)
        with self.db:
            self.db.execute("UPDATE customers SET owner='' WHERE id=?", (self.customer,))
        for actor in ('sales', 'seller'):
            self.assertNotIn(self.new, self.queue(actor))
            self.assertIn(self.new, self.request(actor, '/deliveries')[1])
        self.assertEqual(self.db.execute('SELECT count(*) FROM deliveries').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM workplace_tasks').fetchone()[0], 0)
        self.assertEqual(self.gaps(), 1)

    def test_concurrent_requests_create_one_qa_action_and_cancel_reopens_prompt(self):
        self.release()

        def submit(_):
            return self.request('sales', self.new, expected=(200, 404), **self.form)[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(submit, range(2))), [200, 404])
        self.assertEqual(self.db.execute('SELECT count(*) FROM deliveries').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM delivery_history').fetchone()[0], 1)
        path = '/deliveries/' + str(self.db.execute('SELECT id FROM deliveries').fetchone()[0])
        self.assertNotIn(self.new, self.queue())
        self.assertIn(path, self.queue('qa-lead'))
        self.action('qa-lead', path, 'return', 1, note='Bổ sung địa chỉ')
        self.assertEqual(list(self.queue()), [path])
        self.action('sales', path, 'cancel', 2, note='Đổi lịch giao hàng')
        self.assertEqual(list(self.queue()), [self.new])
        self.assertEqual(self.db.execute('SELECT count(*) FROM quality_dispatches').fetchone()[0], 0)

    def test_own_brand_and_fully_dispatched_lots_are_never_suggested(self):
        self.release()
        with self.db:
            self.db.execute("UPDATE customers SET owner='' WHERE id=?", (self.customer,))
            sku = self.db.execute("""INSERT INTO own_skus(sku,name,pack,target)
                                     VALUES ('LG-000001','Sản phẩm mẫu','Hộp',30)""").lastrowid
            self.db.execute('UPDATE quality_lots SET own_sku_id=?, own_lot_key=lot_code WHERE id=?', (sku, self.lot))
        self.assertNotIn(self.new, self.queue())
        self.assertEqual(self.gaps(), 0)
        with self.db:
            self.db.execute('UPDATE quality_lots SET own_sku_id=NULL, own_lot_key=NULL WHERE id=?', (self.lot,))
            self.assertEqual(self.gaps(), 1)
            self.db.execute("""INSERT INTO quality_dispatches(lot_id,reference,quantity,actor)
                               VALUES (?,'PX-CU',15,'warehouse')""", (self.lot,))
        self.assertNotIn(self.new, self.queue())
        self.assertEqual(self.gaps(), 0)
        self.request('sales', self.new, expected=404, **self.form)

    def test_remaining_quantity_expiry_and_upstream_qa_hold_rechecked(self):
        self.release()
        path, _, _ = self.fixture.approve_delivery(self.case)
        self.assertNotIn(self.new, self.queue())
        self.action('warehouse', path, 'ship', 4, dispatch_ref='PX-BANGIAO')
        self.assertIn('9 hộp', self.queue()[self.new][1])
        self.request('sales', self.new, expected=422, **(self.form | dict(quantity='10')))
        with self.db:
            self.db.execute("UPDATE quality_lots SET expiry='2025-06-02' WHERE id=?", (self.lot,))
        self.assertNotIn(self.new, self.queue())
        with self.db:
            self.db.execute("UPDATE quality_lots SET expiry='2099-06-01' WHERE id=?", (self.lot,))
        self.request('sales', self.new)
        self.action('qa-lead', self.raw, 'hold', 3, note='Đối chiếu nguồn nguyên liệu')
        self.assertNotIn(self.new, self.queue())
        self.request('sales', self.new, expected=404, **self.form)
        self.assertEqual(self.db.execute('SELECT sum(quantity) FROM quality_dispatches').fetchone()[0], 6)
