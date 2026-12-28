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
