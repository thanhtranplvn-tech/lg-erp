import unittest

import ceo_orders
import customer_materials
import so_tracking
import test_priority_quality
import workplace


class CeoOrdersTest(unittest.TestCase):
    def setUp(self):
        self.fixture = test_priority_quality.PriorityQualityTest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        db = self.db = self.fixture.db
        workplace.initialize_workplace(db)
        customer_materials.initialize(db)
        so_tracking.initialize(db)
        db.executescript("""
            INSERT INTO production_plan_versions(plan_id,number,source,product,quantity,unit,lot,line,start,finish,delivery,response_due,note)
              VALUES(1,1,'manual','Sản phẩm A',100,'hộp','TP1','A','2027-01-04','2027-01-07','2027-01-10','2027-01-03','riêng tư');
            UPDATE production_plans SET published_version=1;
            INSERT INTO production_plan_events(plan_id,version,action,actor,note,created_at)
              VALUES(1,1,'publish','qa','','2027-01-01 18:00:00');
            INSERT INTO customer_pos(id,customer_id,number,delivery,creator,requested_delivery)
              VALUES(1,1,'SO-000001','2027-01-10','qa','2027-01-04');
            INSERT INTO customer_po_lines(po_id,source,product,dosage,packaging,unit,quantity)
              VALUES(1,'other','Sản phẩm A','','','hộp',100);
        """)
        self.ceo = ('ceo','member','','CEO','management','Tổng giám đốc')

    def read(self, current='2027-01-05'):
        statements = []
        self.db.execute('PRAGMA query_only=ON')
        self.db.set_trace_callback(statements.append)
        try:
            report = ceo_orders.snapshot(self.db, self.ceo, set(), current)
        finally:
            self.db.set_trace_callback(None)
            self.db.execute('PRAGMA query_only=OFF')
        self.statements = len(statements)
        self.assertNotIn('riêng tư', str(report))
        return report

    def connect_line(self):
        self.db.executescript("""
            UPDATE manufacturing_orders SET line_id=1;
            INSERT INTO so_line_forecasts VALUES(1,'2027-01-10','','','planning','qa','2027-01-03');
            UPDATE quality_lots SET status='released' WHERE id=1;
        """)

    def test_unlinked_and_restricted(self):
        for role in ('admin','member'):
            with self.assertRaises(PermissionError):
                ceo_orders.snapshot(self.db, ('qa',role,'','','qa','Nhân viên'), {'qa','reports'}, '2027-01-05')
        report = self.read()
        count = self.statements
        self.assertEqual((report['total'], report['covered'], report['latest']), (2,1,'2027-01-02'))
        self.assertIn('1 chưa nối KHSX', report['definition'])
        plan, so = report['rows']
        self.assertTrue(plan['complete'])
        self.assertTrue(plan['qa_hold'])
        self.assertFalse(so['complete'])
        self.assertIn('Tạm giữ', plan['detail'])
        self.assertIn('chưa nối dòng SO', plan['detail'])
        self.assertIn('Thiếu ngày dự kiến giao', so['detail'])
        self.assertTrue(so['href'].endswith('/1#so-line-1'))
        self.db.execute("""INSERT INTO customer_po_lines(po_id,source,product,dosage,packaging,unit,quantity)
                           VALUES(1,'other','Sản phẩm A','','','hộp',10)""")
        self.assertEqual(self.read()['total'], 3)
        self.assertEqual(count,self.statements)

    def test_published_deadline_and_separate_response(self):
        self.connect_line()
        self.db.executescript("""
            UPDATE production_plans SET state='draft',version=2;
            INSERT INTO production_plan_versions(plan_id,number,source,product,quantity,unit,lot,line,start,finish,delivery,response_due,note)
              VALUES(1,2,'manual','riêng tư',100,'hộp','TP1','A','2027-01-04','2027-01-07','2027-01-15','2027-01-03','');
            INSERT INTO workplace_tasks(title,description,origin,department,due,owner)
              VALUES('Hiệu chỉnh','riêng tư','qa','qa','2027-01-03','qa');
            INSERT INTO production_coordination(task_id,plan_id,version,department,result,actor,expected)
              VALUES(1,1,1,'qa','blocked','qa','2027-01-11');
        """)
        row, = self.read()['rows']
        self.assertEqual((row['label'],row['due'],row['severity']),('Xử lý vượt hạn giao','2027-01-10',1))
        self.assertEqual(row['href'],'/production-plans/1?version=1#team-qa')
        self.assertIn('qa', row['owner'])
        self.assertIn('11/01/2027', row['detail'])
        self.db.execute("UPDATE production_coordination SET expected=''")
        row, = self.read()['rows']
        self.assertEqual(row['severity'],2)
        self.assertFalse(row['complete'])
        self.db.execute("UPDATE production_coordination SET result='waiting', expected=''")
        self.assertEqual(self.read()['rows'][0]['label'],'Quá hạn phản hồi')
        self.db.execute("UPDATE production_coordination SET result='ready'")
        self.assertEqual(self.read()['rows'][0]['severity'],4)
        self.db.execute("""INSERT INTO production_roadmap(plan_id,milestone,expected_end,state,updated_at)
                           VALUES(1,'release','2027-01-11','doing','2027-01-04')""")
        self.assertEqual(self.read()['rows'][0]['href'],'/production-plans/1?version=1#milestone-release')
        self.db.execute("UPDATE production_roadmap SET state='done'")
        self.db.execute("UPDATE so_line_forecasts SET expected='2027-01-11', response_due='2027-01-04', blocker='riêng tư'")
        row, = self.read()['rows']
        self.assertEqual(row['label'],'Dự kiến trễ giao')
        self.assertIn('Mốc phản hồi 04/01/2027', row['detail'])

    def test_plan_with_mixed_orders_never_attributes_a_hold_to_an_unrelated_so(self):
        self.connect_line()
        self.db.executescript("""
            INSERT INTO manufacturing_orders(code,plan_id,customer_id,product,dosage,packaging,unit,note,creator)
                VALUES ('LSX-2',1,1,'Sản phẩm A','','','hộp','','qa');
            INSERT INTO manufacturing_lots(order_id,code,quantity) VALUES(2,'TP3',25);
            INSERT INTO quality_lots(order_id,lot_code,status,output) VALUES(2,'TP3','held',25);
        """)
        plan, so = self.read()['rows']
        self.assertIn('KHSX-', plan['title'])
        self.assertTrue(plan['qa_hold'])
        self.assertFalse(so['qa_hold'])
        self.db.execute("UPDATE manufacturing_orders SET line_id=1 WHERE id=2")
        so, = self.read()['rows']
        self.assertIn('SO-', so['title'])
        self.assertTrue(so['qa_hold'])

    def test_pending_spec_stock_and_suspended_supply(self):
        self.connect_line()
        self.db.execute("UPDATE quality_lots SET status='pending', output=0 WHERE id=1")
        report = self.read()
        self.assertEqual(report['covered'],0)
        self.assertIn('chưa có định mức', report['rows'][0]['detail'])
        self.db.executescript("""
            INSERT INTO quality_specs(lot_id,version,state) VALUES(1,1,'approved');
            INSERT INTO quality_spec_items(lot_id,version,material,required,artwork) VALUES(1,1,1,'1.0','');
            INSERT INTO customers(name) VALUES('Khách B');
        """)
        stock = self.fixture.stock('NL', opening='0.8')
        self.fixture.stock('NL-X')
        self.fixture.stock('NL-Y')
        self.fixture.stock('NL-Z', expiry='2027-01-04')
        self.fixture.stock('NL-B', status='held')
        self.db.execute("""INSERT INTO quality_stock_tags(material_lot_id,owner_id,artwork)
                           VALUES(1,NULL,''),(2,2,''),(3,NULL,'V2'),(4,NULL,''),(5,NULL,'')""")
        self.db.execute("INSERT INTO quality_material_use(lot_id,material_id,quantity,actor) VALUES(1,?,'0.1','qa')",(stock,))
        row, = self.read()['rows']
        self.assertEqual(row['label'],'Thiếu vật tư khả dụng')
        self.assertIn('thiếu 0,2 kg Bột A', row['detail'])
        self.db.execute("UPDATE quality_stock_tags SET owner_id=1 WHERE material_lot_id=2")
        self.assertEqual(self.read()['rows'][0]['severity'],4)
        self.db.executescript("""
            INSERT INTO customer_po_lines(po_id,source,product,dosage,packaging,unit,quantity)
              VALUES(1,'other','Sản phẩm B','','','hộp',250);
            INSERT INTO customer_material_lots(customer,material,unit,batch,spec,expires,received,price,reference)
              VALUES(1,1,'kg','NL-X','','2099-01-01',10000000,1,'riêng tư');
            INSERT INTO customer_material_reservations(lot,line,quantity) VALUES(1,2,10000000);
        """)
        self.assertIn('thiếu 0,2 kg',self.read()['rows'][0]['detail'])
        self.db.execute("UPDATE customer_material_reservations SET line=1")
        self.assertFalse(any(r['severity']==1 for r in self.read()['rows']))
        self.db.execute("UPDATE customer_material_lots SET held=1")
        self.assertIn('thiếu 0,2 kg',self.read()['rows'][0]['detail'])
        self.fixture.review(1,'suspended')
        row = self.read()['rows'][0]
        self.assertEqual(row['label'],'Vật tư bị chặn')
        self.assertIn('thiếu 0,9 kg', row['detail'])

    def test_dispatch_is_not_receipt_open_qa_survives_delivery(self):
        self.connect_line()
        self.db.executescript("""
            INSERT INTO quality_dispatches(lot_id,reference,quantity,actor) VALUES (1,'X1',100,'qa');
            INSERT INTO deliveries(lot,author,lot_revision,quantity,due,recipient,address,phone,dispatch_id,state,terms)
              VALUES (1,'qa',0,100,'2027-01-12','','','',1,'confirm','riêng tư');
        """)
        row, = self.read()['rows']
        self.assertEqual(row['label'],'Phiếu giao vượt hạn')
        self.assertIn('Khách nhận 0/100',row['detail'])
        self.db.execute("""INSERT INTO delivery_receipts(dispatch_id,received_on,quantity,actor,reference)
                           VALUES(1,'2027-01-10',75,'qa','R1')""")
        row, = self.read('2027-01-11')['rows']
        self.assertEqual(row['label'],'Quá hạn giao SO')
        self.assertIn('Khách nhận 75/100',row['detail'])
        self.db.execute("""INSERT INTO delivery_receipts(dispatch_id,received_on,quantity,actor,reference)
                           VALUES(1,'2027-01-10',25,'qa','R2')""")
        self.db.execute("UPDATE quality_lots SET status='held' WHERE id=1")
        row, = self.read('2027-01-11')['rows']
        self.assertEqual((row['label'], row['href']),('QA sau xuất kho','/deliveries/1'))
        self.assertTrue(row['qa_hold'])
        self.db.execute("""INSERT INTO delivery_history(delivery,actor,action,note)
                           VALUES(1,'qa','qa_alert','riêng tư')""")
        self.db.execute("UPDATE quality_lots SET status='released' WHERE id=1")
        row, = self.read('2027-01-11')['rows']
        self.assertEqual(row['label'],'QA sau xuất kho')
        self.assertFalse(row['qa_hold'])
        self.db.execute("UPDATE deliveries SET state='done'")
        self.assertEqual(self.read()['rows'],[])
