import json
import sqlite3
import unittest
from contextlib import closing
from html.parser import HTMLParser

from quotation_products import initialize
from quotation_views import quote_form


class RequestForm(HTMLParser):
    def __init__(self, html):
        super().__init__()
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
    def render_form(self, values):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT)')
            initialize(db)
            return RequestForm(quote_form(db, 'csrf-test', values))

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
            'quotation_products': json.dumps(products, ensure_ascii=False),
        })
        self.assertEqual(form.inputs['draft_id']['value'], '42')
        self.assertEqual(form.inputs['draft_revision']['value'], '3')
        self.assertEqual(form.inputs['due']['value'], '2099-06-01')
        self.assertEqual(form.inputs['intake_mode']['value'], 'structured')
        self.assertEqual(json.loads(form.inputs['quotation_products']['value']), products)
