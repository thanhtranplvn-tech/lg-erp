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

    def test_sop_scope_read_history_and_withdrawal(self):
        import legal_documents as library
        import sop_training
        admin = library.Access('admin', frozenset({'factory'}), True, True)
        fields = dict(action='upload', section='factory', category=library.SOP,
                      title='Thử SOP', sharing='internal')
        path = library.LEGAL_URL
        doc = library.save_legal_document(self.db, admin, None, fields, [('sop.pdf', b'%PDF-1.4 example')])
        path += '/' + str(doc)
        key = str(library.visible(self.db, admin, doc)[0]['id'])
        self.request('qa-lead', path, action='approve', version=key)
        review = dict(action='sop_review', version=key, team_production='1', impact='read',
                      reason='Đã thay đổi', due='2099-01-01')
        self.request('qa-staff', path, expected=403, **review)
        self.request('qa-lead', path, **review)
        self.request('qa-lead', path, expected=422, **review)
        self.assertIn('Thử SOP', self.request('production', '/notifications')[1])
        self.assertIn('Tôi đã đọc', self.request('production', path)[1])
        self.assertIn('example', self.request('production', path+'/file/'+key)[1])
        self.request('sales', sop_training.ACK, expected=403, version=key, read='1')
        self.request('production', sop_training.ACK, version=key, read='1')
        self.assertNotIn('SOP cần đọc', self.request('production', '/notifications')[1])
        self.assertIn('Đã xác nhận 1/1', self.request('qa-lead', path)[1])
        self.request('qa-lead', path, action='revoke', version=key)
        self.request('production', path+'/file/'+key, expected=(403,404))
        self.request('production', sop_training.ACK, expected=403, version=key, read='1')

    def test_rescheduled_plan_flags_customer_expiry_until_released(self):
        with self.db as db:
            db.execute("""INSERT INTO customer_material_lots(customer,material,unit,batch,spec,expires,received,price,reference)
                          VALUES(1,1,'kg','KH1','','2099-05-10',5000000,100,'A')""")
            db.execute("INSERT INTO customer_material_reservations(lot,line,quantity) VALUES(1,7,5000000)")
            db.execute("""INSERT INTO manufacturing_orders(code,line_id,plan_id,customer_id,product,dosage,packaging,unit,note,creator)
                          VALUES('TEST',7,1,1,'SP','','','hộp','','admin')""")
        plan = dict(id=1, line='L1', start='2099-05-01', finish='2099-05-10')
        self.assertFalse(plan_risks(db, plan))
        plan.update(start='2099-05-11', finish='2099-05-13')
        self.assertIn('hết hạn trước', plan_risks(db, plan)[0])
        db.execute("UPDATE customer_material_reservations SET state='released'")
        self.assertFalse(plan_risks(db, plan))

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
