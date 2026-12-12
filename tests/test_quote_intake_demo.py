import json
import re
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from unittest.mock import patch
from urllib.request import Request, urlopen

import quote_demo
import quote_intake
import test_quality_lots
from auth import add_user, login
from crm import add_customer
from quotation_costing import product_quote


EXAMPLE = dict(intake_sale_unit='Hộp', intake_lot_quantity='1000', intake_pack_size='20', intake_inner_unit='Gói',
               intake_grams='18', intake_alternative_quantities='3000', intake_material_source='life-gift',
               intake_packaging_source='mixed', intake_required_delivery='2027-01-29')


class QuoteIntakeDemoTest(unittest.TestCase):
    def test_bilingual_demo_prices_all_components_and_keeps_approved_pdf_separate(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        demo = quote_demo.URL
        request = fixture.request

        def real_counts():
            return [fixture.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                    for table in ('customers', 'quotations', 'workplace_tasks', 'workplace_events', 'customer_pos')]

        before = real_counts()
        self.assertIn('Thử báo giá song ngữ', request('admin', demo)[1])
        request('sales', demo, action='create', scenario='bilingual', expected=403)
        request('admin', demo, action='create', scenario='bilingual')
        case = quote_demo.case(fixture.db, 'admin')
        fields = dict(demo_id=str(case['id']))
        snapshot = json.loads(case['data'])['estimate']
        self.assertEqual(snapshot['letter_language'], 'vi-en')
        tiers = snapshot['products'][0]['tiers']
        self.assertEqual([(len(t['lines']), t['quantity'], t['rate'], t['after_vat'], t['total']) for t in tiers],
                         [(12, 5000, 340, 27324, 136620000), (12, 10000, 200, 22788, 227880000),
                          (12, 20000, 140, 20844, 416880000)])
        inputs = request('admin', demo + '?step=inputs')[1]
        for word in ('Túi hút ẩm', 'Vỏ nang số 0', '61,2', '227.880.000', '11.12.2026'):
            self.assertIn(word, inputs)
        self.assertIn('Xác nhận thử', request('admin', demo + '?step=finance')[1])
        request('admin', demo + '/pdf', expected=404)
        request('admin', demo, action='finance_demo', **fields)
        pdf = quote_demo.attachment(fixture.db, 'admin')[1]
        self.assertTrue(pdf.startswith(b'%PDF'))
        request('admin', demo, action='approve', **fields)
        self.assertIn(demo + '/pdf', request('admin', demo + '?step=order')[1])
        self.assertEqual(pdf, quote_demo.attachment(fixture.db, 'admin')[1])
        request('sales', demo + '/pdf', expected=403)
        request('admin', demo, action='send_demo', **fields)
        self.assertIn('10.000 hộp', request('admin', demo, action='accept_demo', **fields)[1])
        request('admin', demo, action='delete', **fields)
        self.assertIsNone(quote_demo.case(fixture.db, 'admin'))
        self.assertEqual(before, real_counts())

    def test_volume_pricing_reduces_cost_per_box_including_separate_moq(self):
        for product in quote_demo.example()['estimate']['products']:
            small, large = product['tiers']
            with self.subTest(product=product['name']):
                self.assertGreater(large['quantity'], small['quantity'])
                self.assertLess(large['rate'], small['rate'])
                self.assertLess(large['after_vat'], small['after_vat'])
                self.assertLess(large['total'] * small['quantity'], small['total'] * large['quantity'])

    def test_startup_removes_legacy_delivery_promise_from_pending_demo_and_pdf(self):
        data = quote_demo.example()
        self.assertEqual(data['lead_time'], '')
        self.assertLess(data['due'], data['intake']['inputs']['intake_required_delivery'])
        with closing(sqlite3.connect(':memory:')) as db:
            quote_demo.initialize(db)
            with db:
                for owner, state, lead in (
                    ('pending', 'ready', '20 ngày làm việc'),
                    ('approved', 'approved', '20 ngày làm việc'),
                    ('explicit', 'ready', '35 ngày làm việc'),
                ):
                    db.execute('''INSERT INTO quotation_demo_cases(owner,created_on,data,pdf,state,note)
                        VALUES (?,'2026-12-07',?,?,?,'Ghi chú thử')''',
                        (owner, json.dumps(data | {'lead_time': lead}, ensure_ascii=False), b'old PDF', state))
            with patch('quote_demo.render', wraps=quote_demo.render) as render:
                quote_demo.initialize(db)
                render.assert_called_once_with(1, 1, data['estimate'], '', '', issued_on=date(2026, 12, 7), demo=True)
                pending = quote_demo.case(db, 'pending')
                self.assertEqual((pending['id'], pending['state'], pending['note']), (1, 'ready', 'Ghi chú thử'))
                self.assertEqual(json.loads(pending['data']), data)
                self.assertTrue(quote_demo.attachment(db, 'pending')[1].startswith(b'%PDF-'))
                self.assertEqual(quote_demo.attachment(db, 'approved')[1], b'old PDF')
                self.assertEqual(quote_demo.attachment(db, 'explicit')[1], b'old PDF')
                render.reset_mock()
                quote_demo.initialize(db)
                render.assert_not_called()

    def test_intake_mass_and_confirmed_stock_are_calculated_separately(self):
        result = quote_intake.read(EXAMPLE)
        self.assertEqual((result['direct_quantity'], result['net_kg']), (20000, '360'))
        material = {'1': dict(code='NL-MAU', kind='material', name='Bột mẫu', unit='kg', price=60000)}
        product = dict(name='Bột mẫu', specification='Hộp 20 gói × 18 g', unit='Hộp', pack_size='20',
                       quantities='1000', vat='8', profile='manual', manual_labor='400', labor_note='Giá thử',
                       components=[dict(material='1', quantity='18', unit='g', basis='piece', loss='5',
                                        available='80', moq='300')])
        line = product_quote(product, [], material)['tiers'][0]['lines'][0]
        self.assertEqual((line['used'], line['available'], line['shortage'], line['purchase'], line['balance']),
                         ('378', '80', '298', '300', '2'))
        product['components'][0]['available'] = '400'
        line = product_quote(product, [], material)['tiers'][0]['lines'][0]
        self.assertEqual((line['shortage'], line['purchase'], line['balance']), ('0', '0', '0'))

    def test_sales_fields_reach_pricing_and_demo_deletes_only_its_own_record(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for actor, team, modules in (('demo-planner', 'planning', 'purchasing,tasks'),
                                     ('demo-reviewer', 'finance-hr', 'finance,tasks,quote_finance_review')):
            add_user(fixture.db, actor, 'quote-intake-test-only', profile=(actor, team, 'Nhân viên'), modules=modules)
            fixture.tokens[actor] = login(fixture.db, actor, 'quote-intake-test-only')
        request = fixture.request
        customer = add_customer(fixture.db, dict(name='Khách mẫu yêu cầu gia công', phone='0900000000'), actor='sales')
        path, page = request('sales', '/quotations/new', customer_id=str(customer), product='Bột dinh dưỡng mẫu',
                             specification='BB1 gói stick, BB2 hộp 20 gói', due='2026-12-14',
                             market_comparison='Thông tin giá từ khách', files=(('mau.txt', b'Yeu cau thu'),),
                             intake_contact='Email', intake_dosage_form='Bột', intake_formula='Khách gửi CT mẫu',
                             intake_market='Việt Nam', intake_material_note='Khách dự kiến cấp hộp giấy',
                             intake_delivery_note='Giao một đợt', intake_services='Kiểm nghiệm', intake_request_type='transfer',
                             **EXAMPLE)
        self.assertIn('360 kg', page)
        request('demo-planner', path, action='receive', revision='0')
        costing = request('demo-planner', path + '/costing')[1]
        self.assertIn('360 kg', costing)
        self.assertIn('&quot;quantity&quot;: &quot;3000&quot;', costing)
        self.assertIn('&quot;pack_size&quot;: &quot;20&quot;', costing)
        calculation = json.dumps(dict(book='', products=[dict(name='Bột dinh dưỡng mẫu', specification='Hộp 20 gói',
            unit='Hộp', pack_size='20', quantities='1000 3000', vat='8', profile='manual', manual_labor='400',
            labor_note='Chi phí thử', components=[])]))
        for revision in ('1', '3'):
            fields = dict(revision=revision, calculation=calculation, finance_reviewer='demo-reviewer')
            preview = request('demo-planner', path + '/costing', action='preview', **fields)[1]
            digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', preview)[1]
            request('demo-planner', path + '/costing', action='submit', estimate_digest=digest, **fields)
            if revision == '1':
                request('demo-reviewer', path, action='finance_return', revision='2', note='Rà giá thử')
        identity = int(path.rsplit('/', 1)[1])
        self.assertEqual(quote_intake.load(fixture.db, identity, 1), quote_intake.load(fixture.db, identity, 2))
        self.assertEqual(fixture.db.execute('SELECT lead_time FROM quotation_finance_reviews ORDER BY version').fetchall(), [('',), ('',)])
        self.assertIn('360 kg', request('demo-reviewer', path)[1])
        demo = '/quotations/demo'
        request('sales', demo, expected=403)
        request('sales', demo, action='create', expected=403)
        production_records = fixture.db.execute('SELECT count(*) FROM quotations').fetchone()[0]
        production_tasks = fixture.db.execute('SELECT count(*) FROM workplace_tasks').fetchone()[0]
        production_notices = fixture.db.execute('SELECT count(*) FROM workplace_events').fetchone()[0]
        before = fixture.db.execute('SELECT count(*) FROM customers').fetchone()[0]
        real_orders = fixture.db.execute('SELECT count(*) FROM customer_pos').fetchone()[0]
        _, page = request('admin', demo, action='create')
        self.assertIn('Ví dụ đã điền', page)
        self.assertIn('DEMO-BG', page)
        for evidence in ('60.000 gói', '100.000 gói', '180 kg tịnh', '300 kg tịnh', '60.000 viên',
                         f'{demo}/files?preview=1', f'{demo}/files/2?preview=1'):
            self.assertIn(evidence, page)
        self.assertIn('3 g tịnh/gói', request('admin', demo + '/files')[1])
        self.assertIn('30 viên', request('admin', demo + '/files/2')[1])
        request('sales', demo + '/files', expected=403)
        inputs = request('admin', demo + '?step=inputs')[1]
        self.assertIn('Tồn dự kiến sau sản xuất 20 kg', inputs)
        self.assertIn('Tồn dự kiến sau sản xuất 300 lọ', inputs)
        finance = request('admin', demo + '?step=finance')[1]
        for price in ('22.896', '21.816', '42.125', '40.310', '2.419.200', '1.980.000'):
            self.assertIn(price, finance)
        first = fixture.db.execute('SELECT id FROM quotation_demo_cases').fetchone()[0]
        add_user(fixture.db, 'demo-ceo', 'quote-intake-test-only',
                 profile=('Tổng giám đốc thử', 'management', 'Tổng giám đốc'), modules='reports')
        fixture.tokens['demo-ceo'] = login(fixture.db, 'demo-ceo', 'quote-intake-test-only')
        request('demo-ceo', demo + '/files/2', expected=404)
        request('demo-ceo', demo, action='delete', demo_id=str(first), expected=404)
        request('admin', demo + '/pdf', expected=404)
        request('admin', demo, action='approve', demo_id=str(first), expected=422)
        approval_url, approval = request('admin', demo, action='finance_demo', demo_id=str(first))
        self.assertEqual(approval_url, demo + '?step=approval')
        self.assertIn('Duyệt thử PDF', approval)
        self.assertIn('DEMO-BG', approval)
        url = f'http://127.0.0.1:{fixture.server.server_port}{demo}/pdf?preview=1'
        headers = {'Cookie': 'erp_session=' + fixture.tokens['admin']}
        with urlopen(Request(url, headers=headers), timeout=10) as response:
            self.assertTrue(response.read().startswith(b'%PDF-'))
            self.assertIn('DEMO-BG-', response.headers['Content-Disposition'])
        request('sales', demo + '/pdf', expected=403)
        request('admin', demo, action='create')
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM quotation_demo_cases').fetchone()[0], 1)
        demo_id = str(first)
        initial_pdf = quote_demo.attachment(fixture.db, 'admin')[1]
        order_step = demo + '?step=order'
        self.assertIn('Duyệt thử PDF ở bước trước', request('admin', order_step)[1])
        request('admin', demo, action='send_demo', demo_id=demo_id, expected=422)
        _, approved = request('admin', demo, action='approve', demo_id=demo_id)
        self.assertIn('Đã duyệt thử', approved)
        request('admin', demo, action='accept_demo', demo_id=demo_id, expected=422)
        sent_path, sent = request('admin', demo, action='send_demo', demo_id=demo_id)
        self.assertEqual(sent_path, order_step)
        self.assertIn('value="accept_demo"', sent)
        _, order = request('admin', demo, action='accept_demo', demo_id=demo_id)
        for evidence in (f'DEMO-SO-{first:06d}', f'DEMO-BG-{first:06d}', '3.000 hộp', '1.000 hộp', 'Phiên bản 1'):
            self.assertIn(evidence, order)
        self.assertEqual(quote_demo.attachment(fixture.db, 'admin')[1], initial_pdf)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM customer_pos').fetchone()[0], real_orders)
        request('admin', demo, action='accept_demo', demo_id=demo_id, expected=422)
        request('admin', demo, action='delete', demo_id=demo_id)
        request('admin', demo + '/files/2', expected=404)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM quotation_demo_cases').fetchone()[0], 0)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM quotations').fetchone()[0], production_records)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM workplace_tasks').fetchone()[0], production_tasks)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM workplace_events').fetchone()[0], production_notices)
        self.assertEqual(fixture.db.execute('SELECT count(*) FROM customers').fetchone()[0], before)
        self.assertIn('Bột dinh dưỡng mẫu', request('sales', path)[1])
