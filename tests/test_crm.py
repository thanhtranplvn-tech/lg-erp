import sqlite3
import unittest

from crm import add_customer, add_opportunity, initialize


class CRMTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        initialize(self.db)

    def test_customer_requires_contact_and_rejects_duplicate_email(self):
        with self.assertRaises(ValueError):
            add_customer(self.db, {'name': 'Life Gift'})
        customer = add_customer(self.db, {'name': 'Life Gift', 'email': 'LG@example.com'})
        self.assertEqual(customer, 1)
        with self.assertRaises(ValueError):
            add_customer(self.db, {'name': 'Duplicate', 'email': 'lg@example.com '})

    def test_opportunities_have_independent_status_and_market(self):
        customer = add_customer(self.db, {'name': 'Life Gift', 'phone': '0901234567'})
        with self.assertRaisesRegex(ValueError, 'quốc gia'):
            add_opportunity(self.db, {'customer': str(customer), 'product': 'A', 'stage': 'new', 'market': 'export', 'order_type': 'new'})
        add_opportunity(self.db, {'customer': str(customer), 'product': 'A', 'stage': 'new', 'market': 'export', 'order_type': 'new', 'country': 'Nhật Bản'})
        add_opportunity(self.db, {'customer': str(customer), 'product': 'B', 'stage': 'quoted', 'market': 'domestic', 'order_type': 'repeat'})
        self.assertEqual(self.db.execute('SELECT stage, market FROM opportunities ORDER BY id').fetchall(), [('new', 'export'), ('quoted', 'domestic')])
        self.assertEqual(self.db.execute('SELECT country FROM opportunities ORDER BY id').fetchall(), [('Nhật Bản',), (None,)])

    def test_adds_address_to_existing_database_without_changing_customers(self):
        legacy = sqlite3.connect(':memory:')
        self.addCleanup(legacy.close)
        legacy.executescript("""
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, phone TEXT UNIQUE, email TEXT UNIQUE, tax_code TEXT UNIQUE
            );
            INSERT INTO customers (name, phone) VALUES ('Khách cũ', '0901234567');
        """)
        initialize(legacy)
        initialize(legacy)
        add_customer(legacy, {'name': 'Khách mới', 'email': 'new@example.com', 'address': '  12 Nguyễn Huệ  '})
        self.assertEqual(
            legacy.execute('SELECT id, name, address FROM customers ORDER BY id').fetchall(),
            [(1, 'Khách cũ', None), (2, 'Khách mới', '12 Nguyễn Huệ')],
        )
