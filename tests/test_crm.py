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
        add_opportunity(self.db, {'customer': str(customer), 'product': 'A', 'stage': 'new', 'market': 'export', 'order_type': 'new'})
        add_opportunity(self.db, {'customer': str(customer), 'product': 'B', 'stage': 'quoted', 'market': 'domestic', 'order_type': 'repeat'})
        self.assertEqual(self.db.execute('SELECT stage, market FROM opportunities ORDER BY id').fetchall(), [('new', 'export'), ('quoted', 'domestic')])
