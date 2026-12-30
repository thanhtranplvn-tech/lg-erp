import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import manufacturing_orders as orders
import test_quote_manufacturing_workflow as workflow


class QuoteExpiryTest(unittest.TestCase):
    def setUp(self):
        case = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.visit, self.db = case.visit, case.fixture.db
        self.path, _ = self.visit('sales', '/quotations/new', customer_id=case.customer, due='2099-01-01',
                                  quotation_products='[{"name":"Mẫu","kind":"granules","package":"sachet",'
                                  '"sale":"box","scope":"full","net":"3","per_box":"20","lot":"3000"}]')
        self.identity = self.path.rsplit('/', 1)[1]
        self.new = orders.PO_URL + '/new'
        self.form = f'{self.new}?quote={self.identity}&version=1'
        self.fields = dict(action='create', customer_id=case.customer, quote_id=self.identity,
                           quote_version='1', customer_accepted='1', quantity='3000', delivery='2099-02-01')
        self.visit('planner', self.path, action='receive', revision='0')

    def approve(self, expiry):
        with patch('quotations.today', return_value='2024-02-27'):
            self.visit('planner', self.path, action='return', revision='1', finance_reviewer='finance',
                       valid_until=expiry, files=(('signed.pdf', b'%PDF-1.4 approved'),))
            self.visit('finance', self.path, action='finance_approve', revision='2', signer='director')
            self.visit('director', self.path, action='approve_final', revision='3',
                       files=(('signed.pdf', b'%PDF-1.4 signed'),))

    def test_expired_send_blocked_until_revision_and_signed_file_is_preserved(self):
        self.approve('2024-02-29')
        page = self.visit('sales', self.path)[1]
        self.assertIn('đã hết hiệu lực ngày 29/02/2024', page)
        self.assertNotIn('value="sent"', page)
        self.assertIn('Tạo phiên bản mới', page)
        self.visit('sales', self.path, action='sent', revision='4', valid_until='2099-01-01', expected=422)
        self.assertEqual(self.db.execute("SELECT count(*) FROM workplace_events WHERE action='sent'").fetchone()[0], 0)
        self.visit('sales', self.path, action='revise', revision='4', due='2099-01-31')
        self.assertEqual(self.db.execute('SELECT version,state FROM quotations').fetchone(), (2, 'waiting'))
        self.assertEqual(self.db.execute('SELECT valid_until FROM quotation_versions ORDER BY version').fetchall(),
                         [('2024-02-29',), ('',)])
        self.assertEqual(self.visit('director', self.path + '/signed-files/1')[1], '%PDF-1.4 signed')

    def test_vietnam_cutoff_late_acceptance_and_audit(self):
        self.approve('2024-02-29')
        with patch('quotations.today', return_value='2024-02-29'):
            self.assertIn('value="sent"', self.visit('sales', self.path)[1])
            self.visit('sales', self.path, action='sent', revision='4')
            self.assertNotIn('name="accepted_on"', self.visit('sales', self.form)[1])
        with self.db:
            self.db.execute("UPDATE workplace_events SET created_at='2024-02-27 17:02:00' WHERE action='sent'")
        page = self.visit('sales', self.form)[1]
        self.assertIn('min="2024-02-28" max="2024-02-29"', page)
        self.assertIn('name="acceptance_reference"', page)
        scope = dict(sales=True, admin=False, actor='sales', quote_role='sales')
        at = datetime(2024, 2, 29, 16, 59, 59, tzinfo=timezone.utc)
        orders.po_save(self.db, scope, None, self.fields, None, at)
        with self.assertRaises(ValueError):
            orders.po_save(self.db, scope, None, self.fields, None, at.replace(hour=17, minute=0, second=0))
        proof = dict(accepted_on='2024-02-29', acceptance_reference='Email <PO-99>')
        for invalid in ({}, dict(accepted_on='2024-02-29'), dict(acceptance_reference='PO'),
                        dict(proof, accepted_on='2024-02-27'), dict(proof, accepted_on='2024-03-01'),
                        dict(proof, accepted_on='2024-02-30'), dict(proof, acceptance_reference=' '),
                        dict(proof, acceptance_reference='x' * 401), dict(proof, customer_accepted='')):
            with self.subTest(invalid=invalid):
                self.visit('sales', self.new, expected=422, **(self.fields | invalid))
        self.visit('sales-other', self.new, expected=403, **self.fields, **proof)
        self.assertEqual(self.db.execute('SELECT count(*) FROM customer_pos').fetchone()[0], 1)
        _, page = self.visit('sales', self.new, **self.fields, **proof)
        self.assertIn('Nhập đơn sau hạn', page)
        self.assertIn('Email &lt;PO-99&gt;', page)
        actor, note = self.db.execute('SELECT actor,note FROM manufacturing_events WHERE po_id=2').fetchone()
        self.assertEqual(actor, 'sales')
        self.assertIn('Khách chấp nhận ngày 29/02/2024', note)
        self.assertIn('Email <PO-99>', note)

    def test_undated_file_still_works_with_a_manual_check(self):
        self.approve('')
        self.assertIn('Kiểm tra thời hạn trong tệp', self.visit('sales', self.path)[1])
        self.visit('sales', self.path, action='sent', revision='4')
        self.assertIn('Kiểm tra tệp báo giá', self.visit('sales', self.form)[1])
        self.visit('sales', self.new, **self.fields)
