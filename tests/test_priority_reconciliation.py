import sqlite3
import unittest
from decimal import Decimal

import customer_materials as stock
import procurement_requests
import supplier_payments
from priority_reconciliation import payment_risks, stock_differences


class StockDifferencesTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE purchase_materials(id INTEGER PRIMARY KEY, name TEXT, unit TEXT, kind TEXT);
            CREATE TABLE material_lots(id INTEGER PRIMARY KEY, material_id INTEGER, lot TEXT, expiry TEXT, quantity TEXT);
            CREATE TABLE quality_stock_tags(material_lot_id INTEGER PRIMARY KEY, owner_id INTEGER, artwork TEXT);
            CREATE TABLE quality_lots(id INTEGER PRIMARY KEY, material_lot_id INTEGER, status TEXT,
                material_opening_quantity TEXT, order_id INTEGER);
            CREATE TABLE quality_material_use(material_id INTEGER, quantity TEXT, lot_id INTEGER);
            CREATE TABLE manufacturing_orders(id INTEGER PRIMARY KEY, line_id INTEGER);
            INSERT INTO customers VALUES(1,'Khách thử'),(2,'Khách khác');
            INSERT INTO purchase_materials VALUES(3,'Bột thử','kg','material');
            INSERT INTO material_lots VALUES(4,3,'A','2099-12-31','5');
            INSERT INTO quality_stock_tags VALUES(4,1,'');
            INSERT INTO quality_lots VALUES(5,4,'released',NULL,NULL),(6,NULL,'pending',NULL,8);
            INSERT INTO manufacturing_orders VALUES(8,9);
        """)
        stock.initialize(self.db)
        self.receipt = dict(action='receive', customer='1', material='3', quantity='5', price='100',
                            batch='A', spec='Bột', reference='PT1', confirmed='1')
        stock.record(self.db, 'kho', self.receipt)

    def withdraw(self, amount='5'):
        stock.record(self.db, 'kho', dict(action='withdraw', lot='1', quantity=amount,
                                          reference='PX1', confirmed='1'))

    def test_withdrawal_leaves_physical_stock_and_clears_on_reconciliation(self):
        self.assertEqual(list(stock_differences(self.db)), [])
        self.withdraw()
        self.db.execute('PRAGMA query_only=ON')
        alert, = stock_differences(self.db)
        self.assertEqual((alert['key'], alert['amount'], alert['unit']), ('stock:5', Decimal(5), 'kg'))
        self.assertIn('0 kg', alert['detail'])
        self.assertIn('5 kg', alert['detail'])
        self.assertEqual(alert['href'], '/purchase-materials/customer-stock?customer=1#lot-1')
        self.db.execute('PRAGMA query_only=OFF')
        self.db.execute("INSERT INTO quality_material_use VALUES(5,'5',6)")
        self.assertEqual(list(stock_differences(self.db)), [])

    def test_no_comparison_without_exact_owner_material_batch_unit_and_release(self):
        self.withdraw()
        for change in ("UPDATE quality_stock_tags SET owner_id=2", "UPDATE quality_stock_tags SET owner_id=NULL",
                       "UPDATE material_lots SET material_id=2", "UPDATE material_lots SET lot='B'",
                       "UPDATE purchase_materials SET unit='g'", "UPDATE quality_lots SET status='held'",
                       "DELETE FROM quality_stock_tags", "DELETE FROM quality_lots"):
            with self.subTest(change=change):
                self.db.execute('SAVEPOINT example')
                self.db.execute(change)
                self.assertEqual(list(stock_differences(self.db)), [])
                self.db.execute('ROLLBACK TO example')
                self.db.execute('RELEASE example')

    def test_multiple_receipts_and_uses_count_once_with_exact_opening_quantity(self):
        stock.record(self.db, 'kho', self.receipt | dict(reference='PT2', quantity='1'))
        self.db.executescript("""
            UPDATE quality_lots SET material_opening_quantity='6.3' WHERE id=5;
            INSERT INTO quality_material_use VALUES(5,'0.1',6),(5,'0.2',7);
        """)
        self.assertEqual(list(stock_differences(self.db)), [])
        self.withdraw('0.000001')
        alert, = stock_differences(self.db)
        self.assertEqual(alert['amount'], Decimal('0.000001'))

    def test_hold_reservation_and_either_order_of_issue_do_not_create_false_shortages(self):
        stock.record(self.db, 'kho', dict(action='hold', lot='1', reference='Tạm khóa'))
        self.assertEqual(list(stock_differences(self.db)), [])
        stock.record(self.db, 'kho', dict(action='resume', lot='1', reference='Mở'))
        with self.db:
            self.db.execute('INSERT INTO customer_material_reservations(lot,line,quantity) VALUES(1,9,3000000)')
        self.assertEqual(list(stock_differences(self.db)), [])
        with self.db:
            self.db.execute("INSERT INTO quality_material_use VALUES(5,'3',6)")
        self.assertEqual(list(stock_differences(self.db)), [])
        with self.db:
            self.db.execute('DELETE FROM quality_material_use')
        stock.record(self.db, 'kho', dict(action='issue', reservation='1', reference='SO1', confirmed='1'))
        self.assertEqual(list(stock_differences(self.db)), [])
        self.withdraw('2')
        alert, = stock_differences(self.db)
        self.assertEqual(alert['amount'], Decimal('2'))

    def test_allocation_for_another_order_cannot_hide_a_shortage(self):
        self.db.execute('INSERT INTO customer_material_reservations(lot,line,quantity) VALUES(1,10,2000000)')
        self.db.execute("INSERT INTO quality_material_use VALUES(5,'2',6)")
        alert, = stock_differences(self.db)
        self.assertEqual(alert['amount'], Decimal(2))

    def test_opposite_timing_differences_on_two_orders_do_not_mask_a_withdrawal(self):
        with self.db:
            self.db.execute('INSERT INTO customer_material_reservations(lot,line,quantity) VALUES(1,10,2000000)')
        stock.record(self.db, 'kho', dict(action='issue', reservation='1', reference='SO1', confirmed='1'))
        with self.db:
            self.db.execute('INSERT INTO customer_material_reservations(lot,line,quantity) VALUES(1,9,2000000)')
            self.db.execute("INSERT INTO quality_material_use VALUES(5,'2',6)")
        self.withdraw('1')
        alert, = stock_differences(self.db)
        self.assertEqual(alert['amount'], Decimal(1))


class PaymentRisksTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        procurement_requests.initialize_procurement(self.db)
        supplier_payments.initialize_supplier_payments(self.db)
        self.db.executescript("""
            CREATE TABLE suppliers(id INTEGER PRIMARY KEY, name TEXT);
            INSERT INTO suppliers VALUES(1,'NCC A'),(2,'NCC B');
            INSERT INTO procurement_requests(id,author,department,cost_department,kind,title,reason,urgency,due,
                equipment,location,impact,state,supplier,estimate,vat)
                VALUES(3,'kt','qa','qa','purchase','Mua hàng','Lý do','normal','2099-12-31',
                       '','','','approved',1,100000000,8000000);
            INSERT INTO supplier_obligations(id,supplier,doc_ref,doc_key,total,procurement)
                VALUES(4,1,'HĐ1','hd1',500000000,3),(5,1,'HĐ2','hd2',600000000,3),
                      (6,2,'HĐ3','hd3',700000000,3),(7,2,'HĐ4','hd4',500000000,NULL);
        """)

    def installment(self, obligation, amount, state='approved'):
        return self.db.execute("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
            VALUES(?,'kt',?,'2099-12-31','Nội dung riêng',?)""", (obligation, amount, state)).lastrowid

    def test_changed_supplier_exposes_only_the_approved_amount(self):
        identity = self.installment(4, 100_000_000)
        self.assertEqual(list(payment_risks(self.db)), [])
        self.db.execute('UPDATE procurement_requests SET supplier=2')
        self.db.execute('PRAGMA query_only=ON')
        alert, = payment_risks(self.db)
        self.assertEqual((alert['key'], alert['amount'], alert['unit']), ('pay:3', 100_000_000, 'đ'))
        self.assertEqual(alert['href'], f'/supplier-payments/{identity}')
        self.assertIn('DX-000003', alert['meta'])
        self.assertIn('NCC-000001', alert['detail'])
        self.assertIn('NCC-000002', alert['detail'])
        self.assertNotIn('Nội dung riêng', str(alert))

    def test_aggregate_paid_and_approved_across_invoices_without_double_counting(self):
        self.installment(4, 80_000_000, 'paid')
        self.installment(5, 28_000_000)
        self.assertEqual(list(payment_risks(self.db)), [])
        self.installment(5, 5_000_000)
        alert, = payment_risks(self.db)
        self.assertEqual(alert['amount'], 5_000_000)
        self.assertIn('108.000.000', alert['detail'])
        self.installment(6, 17_000_000)
        alert, = payment_risks(self.db)
        self.assertEqual(alert['amount'], 22_000_000)

    def test_paid_only_and_invalid_source_links_are_not_described_as_awaiting_payment(self):
        self.installment(4, 10_000_000, 'paid')
        for change in ("route='direct'", "supplier=NULL", "estimate=NULL"):
            with self.subTest(change=change):
                self.db.execute("UPDATE procurement_requests SET route='standard', supplier=1, estimate=100000000")
                self.db.execute('UPDATE procurement_requests SET ' + change)
                alert, = payment_risks(self.db)
                self.assertEqual(alert['amount'], 10_000_000)
                self.assertIn('Đã chi', alert['detail'])
                self.assertNotIn('chờ chi', alert['detail'])

    def test_source_return_and_reapproval_change_the_risk(self):
        self.installment(4, 10_000_000)
        for state in ('planning', 'returned', 'finance', 'executive', 'rejected'):
            with self.subTest(state=state):
                self.db.execute('UPDATE procurement_requests SET state=?', (state,))
                alert, = payment_risks(self.db)
                self.assertEqual(alert['amount'], 10_000_000)
        for state in ('approved', 'execution', 'acceptance', 'settlement', 'closed'):
            with self.subTest(state=state):
                self.db.execute('UPDATE procurement_requests SET state=?', (state,))
                self.assertEqual(list(payment_risks(self.db)), [])

    def test_inactive_or_unlinked_payments_and_draft_sources_are_excluded(self):
        for state in ('hr', 'ceo', 'returned', 'rejected', 'edit_review', 'void_review', 'voided'):
            self.installment(6, 1_000_000, state)
        self.installment(7, 2_000_000)
        self.assertEqual(list(payment_risks(self.db)), [])
        self.installment(6, 5_000_000)
        self.db.execute("UPDATE procurement_requests SET state='draft'")
        self.assertEqual(list(payment_risks(self.db)), [])
