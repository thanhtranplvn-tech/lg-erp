import unittest
import test_quality_lots
from auth import add_user, login
from factory_controls import URL, plan_risks, TABS


class FactoryTest(unittest.TestCase):
    def setUp(self):
        self.fixture = f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.db = f.db
        self.request = f.request

    def test_reviews_roles_and_machine_risks(self):
        add_user(self.db, 'engineer', 'test-quality-password', profile=('Cơ điện', 'maintenance', 'Nhân viên'),
                 modules='maintenance,tasks')
        self.fixture.tokens['engineer'] = login(self.db, 'engineer', 'test-quality-password')
        self.request('sales', URL, expected=403)
        self.request('warehouse', URL+'?tab=overview', expected=403)
        for key in TABS:
            self.assertIn('Kiểm soát vận hành', self.request('admin', URL+'?tab='+key)[1])
        fields = dict(tab='equipment', action='submit', code='Máy A', line='L1', expires='2099-01-02',
                      start='2099-01-01', end='2099-01-01', reason='Lịch năm', document='BM01')
        self.request('warehouse', URL, expected=403, **fields)
        self.request('engineer', URL, **fields)
        retry = self.request('engineer', URL, expected=422, **fields)[1]
        self.assertIn('value="Máy A"',retry)
        self.assertIn('>Lịch năm</textarea>',retry)
        approve = dict(tab='equipment', action='approve', id=1, decision='Kiểm tra')
        self.request('engineer', URL, expected=403, **approve)
        self.request('qa-lead', URL, **approve)
        self.request('qa-lead', URL, expected=422, **approve)
        plan = dict(id=1, line='l1', start='2099-01-01', finish='2099-01-03')
        self.assertEqual(len(plan_risks(self.db, plan)), 2)
        self.assertFalse(plan_risks(self.db, dict(plan, line='l2')))
        self.request('qa-lead', URL, **dict(approve, action='suspend'))
        self.assertIn('tạm dừng', plan_risks(self.db, plan)[0])
        with self.db:
            self.db.execute("INSERT INTO suppliers(name,phone,email,address) VALUES ('NCC','','','')")
        fields = dict(tab='suppliers', action='submit', supplier=1, material=1, site='A',
                      expires='2099-01-01', reason='Thẩm định', document='HS01')
        self.request('qa-lead', URL, **fields)
        decision = dict(approve, tab='suppliers', id=2)
        self.request('qa-lead', URL, expected=403, **decision)
        self.request('warehouse', URL, expected=403, **decision)
        self.request('admin', URL)

    def test_lot_reference_history_samples_and_trace(self):
        f = self.fixture
        with self.db:
            customer = self.db.execute("INSERT INTO customers(name) VALUES ('Khách A')").lastrowid
            self.db.execute("""INSERT INTO quality_incidents(kind,description,state,creator,department)
                             VALUES('complaint','Phiếu A','processing','qa-staff','qa')""")
        _, case = f.enable_order_lot('TP-01', customer=customer)
        lot = case.split('/')[-1]
        version = dict(tab='versions', action='submit', lot=lot, code='SP-01', reason='Kiểm tra', document='HS01')
        self.request('warehouse', URL, expected=422, **version)
        f.action('warehouse', case, 'spec_line', 0, material='1', required_quantity='12')
        f.action('warehouse', case, 'spec_submit', 1, document='DM-1')
        f.action('qa-lead', case, 'spec_sign', 2)
        self.request('warehouse', URL, **version)
        approve = dict(tab='versions', action='approve', id=1, decision='Đã kiểm')
        self.request('qa-lead', URL, **approve)
        self.request('warehouse', URL, expected=422, **version)
        self.request('warehouse', URL, **dict(version, document='HS02'))
        self.request('qa-lead', URL, **dict(approve, id=2))
        self.assertEqual(self.db.execute('SELECT status FROM factory_reviews ORDER BY id').fetchall(),
                         [('superseded',), ('approved',)])
        sample = dict(tab='samples', action='submit', lot=lot, code='M1', amount='1 hộp', location='A', due='2026-01-01')
        self.request('qc-staff', URL, **sample)
        self.request('qc-staff', URL, expected=422, **sample)
        close = dict(tab='samples', action='close', id=1, evidence='BB01')
        self.request('qc-staff', URL, expected=403, **close)
        self.request('qa-lead', URL, **close)
        self.request('qa-lead', URL, expected=422, **close)
        trace = dict(tab='trace', action='submit', lot=lot, incident=1, reference='BB02')
        self.request('qc-staff', URL, expected=403, **trace)
        self.request('qa-staff', URL, **trace)
        self.request('qa-staff', URL, expected=422, **trace)
        self.assertIn('BB02', self.request('qa-staff', URL+'?tab=trace&lot='+lot)[1])
        self.assertNotIn('BB02', self.request('qc-staff', URL+'?tab=trace&lot='+lot)[1])
        self.request('admin', URL)
