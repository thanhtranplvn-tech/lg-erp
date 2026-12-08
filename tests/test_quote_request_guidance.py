import json
import sqlite3
import unittest
from html.parser import HTMLParser

import quote_intake
from auth import initialize_auth
from crm import initialize as initialize_crm
from purchase_budgets import initialize_purchase_budgets
from quotation_cost_views import page as costing_page
from quotations import create_quote, get_quote, initialize_quotes, repeat_fields
from quotation_views import quote_form
from records import initialize_records
from workplace import initialize_workplace


class RequestForm(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.html = html
        self.inputs = {}
        self.field_order = []
        self.hints = {}
        self.hint_id = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        name = attributes.get('name')
        if tag == 'input' and name:
            self.inputs[name] = attributes
            self.field_order.append(name)
        if tag == 'small' and 'quote-request-hint' in attributes.get('class', '').split():
            self.hint_id = attributes.get('id')
            self.hints[self.hint_id] = ''
            self.field_order.append(self.hint_id)

    def handle_data(self, data):
        if self.hint_id:
            self.hints[self.hint_id] += data

    def handle_endtag(self, tag):
        if tag == 'small':
            self.hint_id = None


class QuoteRequestGuidanceTest(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        initialize_crm(db)
        initialize_auth(db)
        initialize_workplace(db)
        initialize_quotes(db)
        initialize_records(db, {})
        initialize_purchase_budgets(db)

    def render_form(self, values, *, can_view_crm=False):
        return RequestForm(quote_form(self.db, 'csrf-test', values, can_view_crm=can_view_crm))

    def test_deadline_example_is_below_the_control_and_never_submitted(self):
        form = self.render_form({})
        deadline = form.inputs['due']
        self.assertEqual(deadline['type'], 'date')
        self.assertEqual(deadline['value'], '')
        hint_id = deadline['aria-describedby']
        self.assertTrue(form.hints[hint_id].strip())
        self.assertEqual(form.field_order[form.field_order.index('due') + 1], hint_id)
        self.assertEqual(form.inputs['quotation_products']['value'], '')

    def test_guidance_preserves_a_structured_draft(self):
        products = [{'name': 'Bột mẫu đã nhập', 'kind': 'powder'}]
        form = self.render_form({
            'draft_id': '42', 'draft_revision': '3', 'due': '2099-06-01',
            'intake_contact': 'Người phụ trách đã nhập',
            'quotation_products': json.dumps(products, ensure_ascii=False),
        })
        self.assertEqual(form.inputs['draft_id']['value'], '42')
        self.assertEqual(form.inputs['draft_revision']['value'], '3')
        self.assertEqual(form.inputs['due']['value'], '2099-06-01')
        self.assertEqual(form.inputs['intake_contact']['value'], 'Người phụ trách đã nhập')
        self.assertEqual(form.inputs['intake_mode']['value'], 'structured')
        self.assertEqual(json.loads(form.inputs['quotation_products']['value']), products)

    def test_customer_counterpart_fills_from_crm_only_when_unambiguous_and_allowed(self):
        with self.db:
            self.db.execute("INSERT INTO customers VALUES (1,'Khách mẫu','0900000000','mua@example.com',NULL,NULL,NULL,NULL)")
            self.db.execute("INSERT INTO opportunities(id,customer_id,product,stage,market,order_type) VALUES (1,1,'Bột mẫu','new','domestic','new')")
            self.db.execute("INSERT INTO crm_source_rows VALUES ('x',1,'Chị Mai','','','','','','','')")
        values = {'customer_id': '1'}
        editable = self.render_form(values, can_view_crm=True)
        self.assertEqual(editable.field_order.count('intake_contact'), 1)
        self.assertEqual(editable.inputs['intake_contact']['value'], 'Chị Mai')
        self.assertNotIn('required', editable.inputs['intake_contact'])
        self.assertIn('mua@example.com', editable.html)
        linked = self.render_form({'opportunity_id': '1'}, can_view_crm=True)
        self.assertEqual(linked.inputs['intake_contact']['value'], 'Chị Mai')
        saved = self.render_form(values | {'intake_contact': 'Anh Nam'}, can_view_crm=True)
        self.assertEqual(saved.inputs['intake_contact']['value'], 'Anh Nam')
        cleared = self.render_form(values | {'intake_contact': ''}, can_view_crm=True)
        self.assertEqual(cleared.inputs['intake_contact']['value'], '')
        sales_only = self.render_form(values)
        self.assertNotIn('Chị Mai', sales_only.html)
        self.assertNotIn('mua@example.com', sales_only.html)
        with self.db:
            self.db.execute("INSERT INTO crm_source_rows VALUES ('y',1,'Chị Lan','','','','','','','')")
        ambiguous = self.render_form(values, can_view_crm=True)
        self.assertEqual(ambiguous.inputs['intake_contact']['value'], '')
        self.assertIn('Liên hệ lưu trong CRM: 0900000000 · mua@example.com', ambiguous.html)

    def test_plain_quote_keeps_optional_contact_when_reopened_and_repeated(self):
        db = self.db
        with db:
            db.execute("INSERT INTO customers(name) VALUES ('Khách mẫu')")
        sales = ('seller', 'member', '', '', 'sales', '')
        fields = dict(customer_id='1', product='Bột mẫu', specification='Gói 10 g', quantity='5000',
                      due='2099-06-01', intake_contact='Anh Nam')
        identity = create_quote(db, sales, fields)
        quote = get_quote(db, identity)
        self.assertEqual(quote['quantity'], '5000')
        self.assertEqual(quote_intake.load(db, identity, 1)['inputs']['intake_contact'], 'Anh Nam')
        self.assertIn('Anh Nam', costing_page(db, quote, sales, 'csrf-test', {}, None))
        with db:
            db.execute('DELETE FROM quotation_signing_workflows WHERE quotation_id=?', (identity,))
            db.execute("UPDATE quotations SET state='sent' WHERE id=?", (identity,))
        copied = repeat_fields(db, identity, sales)
        copied['due'] = fields['due']
        repeated = self.render_form(copied)
        self.assertEqual(repeated.inputs['intake_contact']['value'], 'Anh Nam')
        self.assertEqual(repeated.inputs['intake_mode']['value'], 'legacy')
        copy_id = create_quote(db, sales, copied)
        self.assertEqual(get_quote(db, copy_id)['quantity'], '5000')
        self.assertEqual(quote_intake.load(db, copy_id, 1)['inputs']['intake_contact'], 'Anh Nam')
