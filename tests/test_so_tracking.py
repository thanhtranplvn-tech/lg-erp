import sqlite3
import unittest

from manufacturing_orders import initialize_manufacturing
from quality import initialize_quality
from products import initialize_products
from so_tracking import line_progress, financials, save_tracking, initialize


class TrackingTest(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        initialize_manufacturing(db)
        initialize_products(db)
        initialize_quality(db)
        initialize(db)
        db.execute("INSERT INTO customer_pos(id,customer_id,number,delivery,creator) VALUES(1,1,'SO-000001','2099-01-01','kd')")
        for identity, quantity in ((1, 5000), (2, 200)):
            db.execute("""INSERT INTO customer_po_lines VALUES(?,1,'manual','Mẫu','','','hộp',?,'')""", (identity, quantity))
        db.execute("""INSERT INTO manufacturing_orders(id,code,line_id,customer_id,product,dosage,packaging,unit,note,creator,state)
                      VALUES(1,'LSX-1',1,1,'Mẫu','','','hộp','','khvt','published')""")
        for code, qty, state in [('A', 3000, 'released'), ('B', 2000, 'testing')]:
            db.execute("INSERT INTO manufacturing_lots VALUES(1,?,?,'finished')", (code, qty))
            db.execute("INSERT INTO quality_lots(order_id,lot_code,status,output,expiry) VALUES(1,?,?,?,'2099-01-01')", (code, state, qty))
        db.execute("INSERT INTO quality_lots(id,material_lot_id,status) VALUES(9,1,'released')")
        db.execute("INSERT INTO quality_material_use VALUES(1,9,'1','kho')")
        for ref, qty in [('PX-01', 1200), ('PX-02', 800)]:
            db.execute("INSERT INTO quality_dispatches(lot_id,reference,quantity,actor) VALUES(1,?,?,'kho')", (ref, qty))
        db.commit()

    def test_margin_alerts_missing_and_stale_reviews(self):
        from factory_views import margin_overview
        from so_tracking import pricing_basis
        db = self.db
        db.execute('CREATE TABLE customers(id INTEGER, name TEXT)')
        db.execute("INSERT INTO customers VALUES(1,'A&B')")
        complete = {1: (2, 2, '2099-01-01', 0)}
        self.assertIn('chưa chốt vốn', margin_overview(db, complete))
        self.assertNotIn('chưa chốt vốn', margin_overview(db, {}))
        db.execute("""INSERT INTO so_margin_reviews(po_id,basis,revenue,planned,materials,production,other,reference,actor)
                      VALUES(1,?,500,385,300,100,10,'R','finance')""", (pricing_basis(db,1)[0],))
        page = margin_overview(db, complete)
        self.assertIn('A&amp;B', page)
        self.assertIn('18,0%', page)
        self.assertIn('23,0%', page)
        db.execute('UPDATE customer_po_lines SET quantity=8000 WHERE id=1')
        stale = margin_overview(db, complete)
        self.assertIn('cần đối chiếu lại', stale)
        self.assertNotIn('18,0%', stale)

    def test_delivery_counts_only_complete_orders(self):
        from so_tracking import delivery_summary, delivery_status
        summary = delivery_summary(self.db)[1]
        self.assertEqual((summary[0], summary[1], summary[3]), (2, 0, 2))
        self.assertEqual(delivery_status(summary, '2026-01-01', '2026-01-02')[0], 'overdue')
        self.assertIn('2 dòng thiếu ngày', delivery_status(summary, '2026-01-01', '2026-01-02')[1])
        self.assertEqual(delivery_status(summary, '', '2026-01-02')[0], 'missing')
        completed = (2, 2, '2026-01-02', 0)
        self.assertEqual(delivery_status(completed, '2026-01-01', '2026-01-02')[0], 'late')
        self.assertEqual(delivery_status(completed, '2026-01-02', '2026-01-02')[0], 'ontime')

    def test_otif_requires_receipt_for_each_dispatch_and_uses_last_receipt_date(self):
        from so_tracking import delivery_summary, delivery_status
        self.db.execute("UPDATE customer_po_lines SET quantity=2000 WHERE id=1")
        self.db.execute("DELETE FROM customer_po_lines WHERE id=2")
        self.assertEqual(delivery_summary(self.db)[1][:3], (1, 0, None))
        for dispatch, qty, day, expected in [(1,1200,'2026-01-01',0), (2,700,'2026-01-02',0), (2,100,'2026-01-03',1)]:
            self.db.execute("""INSERT INTO delivery_receipts(dispatch_id,received_on,quantity,actor,reference)
                            VALUES (?,?,?,'kd',?)""", (dispatch,day,qty,day))
            result = delivery_summary(self.db)[1]
            self.assertEqual(result[:3], (1, expected, day))
        self.assertEqual(delivery_status(result, '2026-01-02', '2026-01-03')[0], 'late')

    def test_two_lines_partial_dispatch_and_hold(self):
        progress = line_progress(self.db, 1, '2026-12-12')
        self.assertEqual((progress[1]['made'], progress[1]['released'], progress[1]['sent'], progress[1]['ready']), (5000, 3000, 2000, 1000))
        self.assertEqual(progress[2]['sent'], 0)
        self.assertEqual(len(progress[1]['receipts']), 2)
        self.assertEqual(line_progress(self.db, 1, '2099-01-02')[1]['ready'], 0)
        self.db.execute("UPDATE quality_lots SET status='held' WHERE id=9")
        self.assertEqual(line_progress(self.db, 1, '2026-12-12')[1]['ready'], 0)

    def test_migration_preserves_the_existing_commitment(self):
        old = sqlite3.connect(':memory:')
        self.addCleanup(old.close)
        old.execute("""CREATE TABLE customer_pos(id INTEGER PRIMARY KEY,customer_id INTEGER,number TEXT,
                       delivery TEXT,creator TEXT,revision INTEGER,previous_id INTEGER,customer_po_ref TEXT)""")
        old.execute("INSERT INTO customer_pos VALUES(1,2,'SO-000001','2026-12-20','sales',3,NULL,'PO01')")
        old.commit()
        initialize_manufacturing(old)
        initialize_manufacturing(old)
        self.assertEqual(old.execute('SELECT delivery,requested_delivery,revision FROM customer_pos').fetchone(),
                         ('2026-12-20', '', 3))

    def test_contract_value_requires_new_confirmation_after_quantities_change(self):
        scope = dict(actor='kt', finance=True, admin=False, planning=False)
        save_tracking(self.db, scope, 1, dict(action='so_value', revision='0', amount='10000000', reference='HĐ'),
                      '2026-12-12')
        self.db.execute('UPDATE customer_po_lines SET quantity=201 WHERE id=2')
        self.assertIsNone(financials(self.db, 1)['total'])
        self.db.execute("""UPDATE customer_po_lines SET accepted_pricing='{"total":3500000}' WHERE id=1""")
        self.db.commit()
        with self.assertRaises(ValueError):
            save_tracking(self.db, scope, 1, dict(action='so_value', revision='1', amount='2000', reference='HĐ'),
                          '2026-12-12')
        self.db.execute("""UPDATE customer_po_lines SET accepted_pricing='{"total":3500000}' WHERE id=2""")
        self.db.commit()
        self.assertEqual(financials(self.db, 1)['total'], 7000000)
        with self.assertRaises(ValueError):
            save_tracking(self.db, scope, 1, dict(action='so_value', revision='1', amount='2000', reference='HĐ'),
                          '2026-12-12')

    def test_confirmed_sales_order_months_exclude_cash_and_old_versions(self):
        from revenue_sources import monthly_totals
        scope = dict(actor='kt', finance=True, admin=False, planning=False)
        day = '2027-03-04'
        def record(period, net, revision, who=scope):
            save_tracking(self.db, who, 1, dict(action='so_revenue', period=period, net=net,
                          reference='HD01', confirmed='1', revision=str(revision)), day)
        with self.assertRaises(ValueError):
            record('2027-01', '1000', 0)
        save_tracking(self.db, scope, 1, dict(action='so_value', revision='0', amount='10.800.000', reference='HD01'), day)
        for period in ('2026-12', '2027-04', '2027-13'):
            with self.assertRaises(ValueError):
                record(period, '1000', 1)
        with self.assertRaises(PermissionError):
            record('2027-01', '1000', 1, dict(scope, finance=False))
        record('2027-01', '2.000.000', 1)
        record('2027-01', '4.000.000', 2)
        with self.assertRaises(ValueError):
            record('2027-02', '7.000.000', 3)
        record('2027-02', '6.000.000', 3)
        save_tracking(self.db, scope, 1, dict(action='so_cash', revision='4', amount='1.000.000', kind='deposit',
                      reference='PT01', day=day), day)
        periods = ['2026-12', '2027-01', '2027-02']
        self.assertEqual(monthly_totals(self.db, periods), {'2027-01':4000000, '2027-02':6000000})
        save_tracking(self.db, scope, 1, dict(action='so_value', revision='5', amount='12.000.000', reference='HD02'), day)
        self.assertIsNone(monthly_totals(self.db, periods)['2027-01'])
        record('2027-01', '4.000.000', 6)
        record('2027-02', '6.000.000', 7)
        self.assertEqual(monthly_totals(self.db, periods)['2027-01'], 4000000)
        self.db.execute('UPDATE customer_po_lines SET quantity=201 WHERE id=2')
        self.assertIsNone(monthly_totals(self.db, periods)['2027-01'])

    def test_payments_once_per_order(self):
        scope = dict(actor='kt', finance=True, admin=False, planning=False)
        def save(action, rev, **extra):
            save_tracking(self.db, scope, 1, dict(action=action, revision=str(rev), **extra), '2026-12-12')
        self.assertIsNone(financials(self.db, 1)['total'])
        save('so_value', 0, amount='10.000.000', reference='HĐ 01')
        save('so_cash', 1, amount='2.000.000', kind='deposit', reference='PT01', day='2026-12-12')
        with self.assertRaises(ValueError):
            save('so_cash', 2, amount='2000000', kind='deposit', reference='PT01', day='2026-12-12')
        save('so_cash', 2, amount='3.000.000', kind='receipt', reference='PT02', day='2026-12-12')
        result = financials(self.db, 1)
        self.assertEqual((result['deposit'], result['received'], result['balance']), (2000000, 5000000, 5000000))
        with self.assertRaises(PermissionError):
            save_tracking(self.db, dict(scope, finance=False), 1, dict(action='so_void', revision='3', entry='2', reason='Sai'), '2026-12-12')
        save('so_void', 3, entry='2', reason='Sai chứng từ')
        self.assertEqual(financials(self.db, 1)['balance'], 7000000)


class TrackingHTTPTest(unittest.TestCase):
    def test_two_products_shared_progress_and_order_level_receipts(self):
        from auth import add_user, login
        import test_quality_lots

        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        db = fixture.db
        add_user(db, 'accountant', 'test-tracking-password', profile=('Kế toán', 'finance-hr', 'Nhân viên'), modules='finance')
        fixture.tokens['accountant'] = login(db, 'accountant', 'test-tracking-password')
        with db:
            customer = db.execute("INSERT INTO customers(name,owner) VALUES ('Khách chạy thử','sales')").lastrowid
        visit = fixture.request
        path, page = visit('sales', '/records/customer-pos/new', action='create', customer_id=customer,
                           delivery='2099-12-20', requested_delivery='2099-12-19', product='Mẫu bột', unit='hộp',
                           quantity='1000', product_2='Mẫu thạch', unit_2='gói', quantity_2='500')
        self.assertEqual(page.count('class="panel so-product"'), 2)
        self.assertEqual(page.count('Thanh toán của đơn'), 1)
        self.assertIn('19/12/2099', page)
        self.assertIn('20/12/2099', page)
        forecast = dict(action='so_forecast', line='1', team='qc', next_delivery='2099-12-18', response_due='2099-12-17', blocker='Chờ kết quả mẫu')
        visit('sales', path, expected=403, revision='0', **forecast)
        visit('warehouse', path, revision='0', **forecast)
        ops = visit('qc-staff', path)[1]
        self.assertIn('Chờ kết quả mẫu', ops)
        self.assertIn('18/12/2099', ops)
        self.assertNotIn('Thanh toán của đơn', ops)
        self.assertNotIn('Cập nhật đơn bán hàng', ops)
        self.assertIn('Khách chạy thử', visit('accountant', '/records/customer-pos')[1])
        visit('sales', path, expected=403, action='so_value', revision='1', amount='8000000', reference='HD-01')
        visit('accountant', path, action='so_value', revision='1', amount='8000000', reference='HD-01')
        received = visit('accountant', path, action='so_cash', revision='2', amount='3000000', kind='deposit',
                       day='2020-12-12', reference='PT-01')[1]
        self.assertIn('5.000.000 đ', received)
        self.assertNotIn('PT-01', visit('warehouse', path)[1])
        visit('accountant', path, expected=422, action='so_cash', revision='2', amount='3000000', kind='deposit',
              day='2020-12-12', reference='PT-01')
        review = dict(action='so_margin', revenue='500.000.000', planned='380000000', materials='300000000',
                      production='80000000', other='0', reference='GV01', confirmed='1', revision='3')
        visit('sales', path, expected=403, **review)
        visit('accountant', path, expected=422, **dict(review, confirmed=''))
        page = visit('accountant', path, **review)[1]
        self.assertIn('24,00%', page)
        self.assertIn('120.000.000 đ', page)
        page = visit('accountant', path, **dict(review, revision='4', other='40000000', reference='GV02'))[1]
        self.assertIn('16,00%', page)
        self.assertIn('80.000.000 đ', page)
        self.assertIn('vượt dự toán 40.000.000 đ', page)
        self.assertIn('GV01', page)
        self.assertNotIn('GV02', visit('sales', path)[1])
        self.assertNotIn('Lãi gộp theo đơn', visit('warehouse', path)[1])
