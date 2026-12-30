import sqlite3
import unittest

import auth
import crm
import deliveries
import delivery_views
import factory_controls
import manufacturing_orders
import production_plans
import products
import purchase_budgets
import qc
import quality
import quality_views
import records
from priority_quality import held_deliveries, suspended_sources


class PriorityQualityTest(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        crm.initialize(db)
        auth.initialize_auth(db)
        records.initialize_records(db, {})
        qc.initialize_qc(db)
        products.initialize_products(db)
        production_plans.initialize_plans(db)
        manufacturing_orders.initialize_manufacturing(db)
        purchase_budgets.initialize_purchase_budgets(db)
        quality.initialize_quality(db)
        factory_controls.initialize(db)
        deliveries.initialize(db)
        db.executescript("""
            INSERT INTO users(username,password_hash,role) VALUES ('qa','','member');
            INSERT INTO customers(name) VALUES ('Khách A');
            INSERT INTO production_plans(author,state) VALUES ('qa','published');
            INSERT INTO manufacturing_orders(code,plan_id,customer_id,product,dosage,packaging,unit,note,creator)
                VALUES ('LSX-1',1,1,'Sản phẩm A','','','hộp','','qa');
            INSERT INTO manufacturing_lots(order_id,code,quantity) VALUES (1,'TP1',100),(1,'TP2',100);
            INSERT INTO quality_lots(order_id,lot_code,status,output)
                VALUES (1,'TP1','held',100),(1,'TP2','released',100);
            INSERT INTO suppliers(name,phone,email,address) VALUES ('NCC A','','',''),('NCC B','','','');
            INSERT INTO purchase_materials(kind,name,unit,pack)
                VALUES ('material','Bột A','kg',''),('material','Bột B','kg','');
        """)

    def read(self, signal):
        statements = []
        self.db.execute('PRAGMA query_only=ON')
        self.db.set_trace_callback(statements.append)
        try:
            items = list(signal(self.db))
        finally:
            self.db.set_trace_callback(None)
            self.db.execute('PRAGMA query_only=OFF')
        self.assertEqual(len(statements), 1)
        return items

    def check_lot_link(self, href, code):
        qa = ('qa', 'member', '', '', 'qa', 'Nhân viên')
        scope = quality.scope_for(qa, {'qa'})
        self.assertTrue(quality.can_view(scope))
        identity = quality.ROUTE.fullmatch(href).group(1)
        row = quality.record_rows(self.db, identity).fetchone()
        self.assertEqual(row['code'], code)
        self.assertIn(code, quality_views.lot_detail(self.db, row, scope, '', {}))

    def test_dispatch_only_counts_outstanding_receipts_on_the_matching_held_lot(self):
        self.db.executescript("""
            INSERT INTO quality_dispatches(lot_id,reference,quantity,actor)
                VALUES (1,'X1',60,'qa'),(1,'X2',10,'qa'),(1,'X3',10,'qa'),(1,'X4',10,'qa'),
                       (2,'X5',10,'qa'),(2,'X6',10,'qa'),(1,'X7',10,'qa');
            INSERT INTO deliveries(lot,author,lot_revision,quantity,due,recipient,address,phone,dispatch_id,state)
                VALUES (1,'qa',0,60,'2099-01-01','','','',1,'confirm'),
                       (1,'qa',0,10,'2099-01-01','','','',2,'done'),
                       (1,'qa',0,10,'2099-01-01','','','',3,'cancelled'),
                       (1,'qa',0,10,'2099-01-01','','','',4,'transport'),
                       (2,'qa',0,10,'2099-01-01','','','',5,'reconcile'),
                       (1,'qa',0,10,'2099-01-01','','','',6,'transport'),
                       (1,'qa',0,10,'2099-01-01','','','',NULL,'warehouse');
            INSERT INTO delivery_receipts(dispatch_id,received_on,quantity,actor,reference)
                VALUES (1,'2025-01-01',15,'qa','R1'),(1,'2025-01-02',5,'qa','R2'),
                       (4,'2025-01-02',10,'qa','R3');
        """)
        item, = self.read(held_deliveries)
        self.assertEqual((item['key'], item['amount'], item['unit']), ('delivery:1', 40, 'hộp'))
        self.assertIn('TP1', item['meta'])
        self.assertIn('GH-000001', item['meta'])
        self.assertEqual(item['href'], '/deliveries/1')
        self.check_lot_link(item['lot_href'], 'TP1')
        ceo = ('ceo', 'member', '', '', 'management', 'Tổng giám đốc')
        scope = deliveries.scope_for(ceo, set())
        identity = deliveries.ROUTE.fullmatch(item['href']).group(2)
        self.assertIn('TP1', delivery_views.page(self.db, scope, False, identity, '', {}, ''))
        self.db.execute("UPDATE quality_lots SET status='released' WHERE id=1")
        self.assertEqual(self.read(held_deliveries), [])

    def review(self, version, status):
        self.db.execute("""INSERT INTO factory_reviews(kind,subject,version,title,document,details,author,status)
                           VALUES ('suppliers','1.1',?,'NCC A · Bột A','HS1','{}','qa',?)""", (version, status))

    def stock(self, lot, supplier=1, material=1, status='released', expiry='2099-01-01', opening=None):
        lot_id = self.db.execute("""INSERT INTO material_lots(material_id,lot,manufactured,expiry,quantity,received_by)
                                   VALUES (?,?,'2020-01-01',?,'10','qa')""", (material, lot, expiry)).lastrowid
        return self.db.execute("""INSERT INTO quality_lots(material_lot_id,supplier_id,status,material_opening_quantity)
                                 VALUES (?,?,?,?)""", (lot_id, supplier, status, opening)).lastrowid

    def test_latest_effective_review_and_one_alert_per_pair_with_exact_decimal_stock(self):
        self.review(1, 'suspended')
        self.review(2, 'suspended')
        self.review(3, 'returned')
        self.review(4, 'pending')
        case = self.stock('NL-A', opening='0.8001')
        self.stock('NL-B')
        self.db.executemany("INSERT INTO quality_material_use VALUES (?,?,?,'qa')",
                            [(1, case, '0.1'), (2, case, '0.7')])
        item, = self.read(suspended_sources)
        self.assertEqual((item['key'], item['amount'], item['unit']), ('source:2', 1, 'nguồn'))
        self.assertIn('10,0001 kg', item['meta'])
        self.assertEqual(item['href'], f'/records/quality-lots/{case}')
        self.check_lot_link(item['href'], 'NL-A')
        self.db.execute("UPDATE factory_reviews SET status='approved' WHERE version=4")
        self.assertEqual(self.read(suspended_sources), [])

    def test_no_alert_for_other_pairs_quarantine_expiry_or_exactly_depleted_stock(self):
        self.review(1, 'suspended')
        self.stock('NCC-KHAC', supplier=2)
        self.stock('VT-KHAC', material=2)
        self.stock('CHUA-RO', supplier=None)
        self.stock('GIU', status='held')
        self.stock('QC', status='testing')
        self.stock('HET-HAN', expiry='2021-01-01')
        case = self.stock('HET-TON', opening='0.8')
        self.db.executemany("INSERT INTO quality_material_use VALUES (?,?,?,'qa')",
                            [(1, case, '0.1'), (2, case, '0.7')])
        self.assertEqual(self.read(suspended_sources), [])

    def controls(self):
        self.db.executescript("""
            PRAGMA foreign_keys=ON;
            INSERT INTO users(username,password_hash,role) VALUES ('wh','','member'),('prod','','member'),
                ('sales','','member'),('acct','','member'),('qc','','member');
            UPDATE quality_lots SET status='pending',output=0 WHERE id=1;
            INSERT INTO quality_specs(lot_id,version,state) VALUES (1,1,'approved');
            INSERT INTO quality_spec_items VALUES (1,1,1,'10','');
            UPDATE quality_lots SET expiry='2099-01-01' WHERE id=2;
        """)
        self.qa = ('qa', 'member', '', '', 'qa', 'Trưởng phòng QA')
        self.wh = ('wh', 'member', '', '', 'planning', 'Nhân viên')
        self.prod = ('prod', 'member', '', '', 'production', 'Nhân viên')
        self.qc = ('qc', 'member', '', '', 'qc', 'Nhân viên')
        self.modules = {'qa','qc','production','warehouse','delivery','finance','sales'}

    def lot_action(self, user, identity, action, **fields):
        revision = quality.record_rows(self.db, identity).fetchone()['revision']
        quality.change_lot(self.db, quality.scope_for(user, self.modules), identity,
                           dict(action=action, revision=str(revision), **fields))

    def test_source_blocks_only_specific_pair_until_independent_lot_clearance(self):
        self.controls()
        with self.db:
            self.review(1, 'suspended')
            self.review(2, 'pending')
            raw = self.stock('NL-01')
            self.stock('NL-02')
            self.stock('NL-03', supplier=2)
            self.stock('NL-04', material=2)
            self.db.execute("INSERT INTO quality_stock_tags SELECT id,NULL,'' FROM material_lots")
        available = lambda: [r[2] for r in quality.available_inputs(self.db, 0)]
        self.assertEqual(available(), ['NL-03', 'NL-04'])
        with self.assertRaisesRegex(ValueError, 'tạm dừng'):
            self.lot_action(self.wh, 1, 'allocate', material_case_id=str(raw), quantity='10')
        self.assertFalse(self.db.execute("SELECT * FROM quality_material_use").fetchall())
        self.assertIn('Duyệt ngoại lệ', quality_views.lot_detail(
            self.db, quality.record_rows(self.db, raw).fetchone(), quality.scope_for(self.qa,self.modules), '', {}))
        with self.assertRaises(PermissionError):
            self.lot_action(self.wh, raw, 'allow_source', review='1', note='Không đủ thẩm quyền')
        with self.assertRaises(ValueError):
            self.lot_action(self.qa, raw, 'allow_source', review='1', note=' ')
        with self.assertRaises(ValueError):
            self.lot_action(self.qa, raw, 'allow_source', review='2', note='Nhầm phiên bản')
        self.lot_action(self.qa, raw, 'allow_source', review='1', note='Phiếu kiểm lại QA-12')
        self.assertEqual(available(), ['NL-01','NL-03','NL-04'])
        self.assertIn('QA-12', next(quality.history(self.db,raw))[2])
        self.assertIn('NL-02', self.read(suspended_sources)[0]['meta'])
        with self.db:
            self.db.execute("UPDATE factory_reviews SET status='suspended' WHERE version=2")
        self.assertEqual(available(), ['NL-03','NL-04'])
        with self.db:
            self.review(3, 'approved')
        self.lot_action(self.wh, 1, 'allocate', material_case_id=str(raw), quantity='10')
        self.lot_action(self.prod, 1, 'start')

    def test_suspension_after_allocation_blocks_start_until_cleared_or_removed(self):
        self.controls()
        with self.db:
            self.review(1, 'approved')
            raw = self.stock('NL-10')
            self.db.execute("INSERT INTO quality_stock_tags VALUES (1,NULL,'')")
        self.lot_action(self.wh, 1, 'allocate', material_case_id=str(raw), quantity='10')
        factory_controls.save(self.db, factory_controls.scope(self.qa, self.modules),
                              dict(action='suspend', tab='suppliers', id='1', decision='Rà soát hồ sơ'))
        with self.assertRaisesRegex(ValueError, 'tạm dừng'):
            self.lot_action(self.prod, 1, 'start')
        self.assertEqual(quality.ready_lots(self.db, quality.record_rows(self.db)), set())
        self.assertIn('10 kg',self.read(suspended_sources)[0]['meta'])
        self.lot_action(self.wh, 1, 'unallocate', material_case_id=str(raw), note='Tách riêng')
        self.lot_action(self.qa, raw, 'allow_source', review='1', note='Hồ sơ đạt')
        self.lot_action(self.wh, 1, 'allocate', material_case_id=str(raw), quantity='10')
        self.lot_action(self.prod, 1, 'start')
        self.assertEqual(self.read(suspended_sources), [])

    def dispatched(self):
        self.controls()
        self.sales = ('sales','member','','','sales','Nhân viên')
        self.finance = ('acct','member','','','finance-hr','Kế toán')
        with self.db:
            raw = self.stock('NL-TP2')
            self.db.execute("INSERT INTO quality_material_use VALUES(2,?,'1','wh')",(raw,))
            self.db.execute("""INSERT INTO quality_dispatches(lot_id,reference,quantity,actor)
                                VALUES (2,'X1',60,'wh')""")
            self.db.execute("""INSERT INTO deliveries(lot,author,lot_revision,quantity,due,recipient,address,phone,
                dispatch_id,state,contract,amount,paid,overdue,terms)
                VALUES(2,'sales',0,60,'2099-01-01','','','',1,'transport','HD01',100,0,0,'ok')""")
        return raw

    def delivery(self, user, action, **fields):
        scope = deliveries.scope_for(user, self.modules)
        row = deliveries.rows(self.db,scope,1).fetchone()
        values = dict(action=action,revision=str(row['revision']),qa_revision=str(row['current_revision']))
        deliveries.save(self.db,scope,False,1,values | fields)
        return deliveries.rows(self.db,scope,1).fetchone()['state']

    def financial_review(self):
        return self.delivery(self.finance,'reconcile',contract='HD01',amount='100',paid='0',overdue='0',terms='ok')

    def test_handover_and_actual_receipt_do_not_remove_qa_alert_until_release_and_closure(self):
        self.dispatched()
        self.lot_action(self.qa,2,'hold',note='Kiểm lại')
        self.lot_action(self.qa,2,'retest',note='QC kiểm lại')
        self.assertEqual(self.read(held_deliveries)[0]['amount'],60)
        page = delivery_views.page(self.db,deliveries.scope_for(self.wh,self.modules),False,1,'',{},'')
        self.assertIn('Dừng giao',page)
        with self.assertRaises(ValueError):
            self.delivery(self.wh,'handover',proof_ref='BB1',note='Đã giao',qa_revision='0')
        self.delivery(self.wh,'handover',proof_ref='BB1',note='Đã giao trước khi tạm giữ')
        self.assertEqual(self.financial_review(),'confirm')
        self.assertEqual(self.delivery(self.sales,'confirm',received_on=quality.today(),received_quantity='60',
                                       receipt_ref='BN1',note='Thực nhận theo biên bản'), 'confirm')
        self.assertEqual(len(self.read(held_deliveries)),1)
        with self.assertRaises(PermissionError):
            self.delivery(self.qa,'resolve_qa',note='Chưa kiểm lại')
        self.lot_action(self.qc,2,'test',code='QC2',standard='TC',result='pass',conclusion='Đạt')
        self.assertEqual(len(self.read(held_deliveries)),1)
        self.lot_action(self.qa,2,'release_finished',note='Được phép tiếp tục')
        self.assertEqual(len(self.read(held_deliveries)),1)
        with self.assertRaises(PermissionError):
            self.delivery(self.sales,'resolve_qa',note='Không đủ quyền')
        with self.assertRaises(ValueError):
            self.delivery(self.qa,'resolve_qa',note='')
        self.assertEqual(self.delivery(self.qa,'resolve_qa',note='Đã đối chiếu BB1/BN1'), 'done')
        self.assertEqual(self.read(held_deliveries),[])
        self.assertEqual(self.db.execute('SELECT action,actor,note FROM delivery_history ORDER BY id DESC LIMIT 1').fetchone(),
                         ('resolve_qa','qa','Đã đối chiếu BB1/BN1'))

    def test_upstream_hold_then_rejected_lot_requires_full_recovery_without_fake_receipts(self):
        raw = self.dispatched()
        self.lot_action(self.qa,raw,'hold',note='Giữ nguyên liệu')
        self.lot_action(self.qa,2,'reject',note='Thu hồi')
        self.assertEqual(self.read(held_deliveries)[0]['amount'],60)
        self.delivery(self.wh,'handover',proof_ref='BB2',note='Đã giao 20 hộp')
        self.financial_review()
        self.delivery(self.sales,'confirm',received_on=quality.today(),received_quantity='20',receipt_ref='R1',note='Đã nhận 20')
        recovery = dict(recovered_on=quality.today(),recovery_ref='TH-1',recovery_kind='intercept',
                        recovery_quantity='40',note='Đã cách ly')
        with self.assertRaises(PermissionError):
            self.delivery(self.sales,'recover',**recovery)
        with self.assertRaises(ValueError):
            self.delivery(self.wh,'recover',**dict(recovery,recovery_quantity='41'))
        self.delivery(self.wh,'recover',**recovery)
        with self.assertRaises(PermissionError):
            self.delivery(self.qa,'resolve_qa',note='Thiếu 20 hộp')
        with self.assertRaises(ValueError):
            self.delivery(self.wh,'recover',**dict(recovery,recovery_kind='recall',recovery_quantity='20'))
        self.delivery(self.wh,'recover',**dict(recovery,recovery_kind='recall',recovery_quantity='20',recovery_ref='TH-2'))
        self.assertEqual(self.db.execute('SELECT sum(quantity) FROM delivery_receipts').fetchone()[0],20)
        self.assertEqual(len(self.read(held_deliveries)),1)
        with self.assertRaises(PermissionError):
            self.delivery(self.qa,'resolve_qa',note='Chưa đối chiếu lại sau khi thu hồi')
        self.financial_review()
        self.assertEqual(self.delivery(self.qa,'resolve_qa',note='Đã cách ly đủ 60 hộp'), 'recovered')
        self.assertEqual(self.read(held_deliveries),[])
        self.assertEqual(self.db.execute("SELECT sum(quantity) FROM delivery_recoveries").fetchone()[0],60)

    def test_no_handover_needed_for_wholly_intercepted_dispatch(self):
        self.dispatched()
        self.lot_action(self.qa,2,'hold',note='Dừng giao')
        state = self.delivery(self.wh,'recover',recovered_on=quality.today(),recovery_ref='TH-1',
                              recovery_kind='intercept',recovery_quantity='60',note='Hoàn về kho cách ly')
        self.assertEqual(state,'reconcile')
        self.financial_review()
        self.lot_action(self.qa,2,'reject',note='Lô loại')
        self.assertEqual(self.delivery(self.qa,'resolve_qa',note='Kho đủ 60'), 'recovered')
        self.assertEqual(self.db.execute('SELECT count(*) FROM delivery_receipts').fetchone()[0],0)
        self.assertFalse(self.db.execute("SELECT 1 FROM delivery_history WHERE action='handover'").fetchone())
