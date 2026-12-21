from html import unescape
import json
import re
import unittest

import quotation_costing as costing
from quotation_products import convert
import test_quote_manufacturing_workflow as workflow


def form_values(page):
    return json.loads(unescape(re.search(r'id="cost-data">([^<]+)</textarea>', page)[1]))['initial']


class QuoteReuseTest(unittest.TestCase):
    def test_unfinished_pricing_survives_reply_revision_and_failed_preview(self):
        f = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        visit, db = f.visit, f.fixture.db
        item = dict(name='Cốm thử', kind='granules', net='8', package='sachet', sale='box',
                    per_box='15', lot='5000', scope='full')
        values = dict(due='2099-06-01', quotation_products=json.dumps([item]), intake_quote_mode='full')
        path, _ = visit('sales', '/quotations/new', customer_id=f.customer, **values)
        visit('planner', path, action='receive', revision='0')
        url = path + '/costing'
        raw = dict(intake_line='1', vat='', profile='manual', manual_labor='', material_markup='30',
                   components=[dict(material=f.fixture.material.rsplit('/', 1)[1], unit='mg', quantity='15',
                                    estimate_supplier='Giá KHVT riêng', tier_prices={'5000': '95.000'},
                                    available='5', request_line='1', paid_lots=['1'])],
                   quantity_options=[dict(quantity='5000', note='Đang soát', labor_rate='250'),
                                     dict(quantity='', khvt=True, note='Chờ sản lượng')])
        def calculation():
            return json.dumps(dict(book='', quote_mode='full', products=[raw]))
        data = dict(revision='1', calculation=calculation(), draft_token='', finance_reviewer='finance')
        saved = json.loads(visit('planner', url, action='save_draft', **data)[1])
        self.assertTrue(saved['saved'])
        self.assertNotIn('Giá KHVT riêng', visit('admin', url)[1])
        visit('sales', url, action='save_draft', expected=403, **data)
        raw['components'][0]['quantity'] = '18'
        data['calculation'] = calculation()
        visit('planner', url, action='save_draft', expected=422, **data)
        data['draft_token'] = saved['token']
        _, error = visit('planner', url, action='preview', expected=422, **data)
        self.assertIn('Đã lưu nháp riêng', error)
        page = visit('planner', url)[1]
        self.assertIn('Đã mở lại bản nháp riêng', page)
        loaded = form_values(page)['products'][0]
        self.assertEqual(loaded['components'][0]['quantity'], '18')
        self.assertEqual(loaded['quantity_options'], raw['quantity_options'])
        data['draft_token'] = re.search('name="draft_token" value="([a-f0-9]+)"', page)[1]
        visit('planner', url, action='clarify', clarify_note='Xác nhận khối lượng', **data)
        page = visit('sales', path)[1]
        self.assertIn('Xác nhận khối lượng', page)
        self.assertNotIn('Giá KHVT riêng', page)
        visit('sales', path, action='reply', note='Kiểm tra lại', revision='2')
        self.assertEqual(db.execute('SELECT owner FROM workplace_tasks WHERE id=?', (path.split('/')[-1],)).fetchone()[0], 'planner')
        visit('planner', path, action='receive', revision='3')
        visit('planner', url, action='save_draft', expected=422, **data)
        page = visit('planner', url)[1]
        self.assertEqual(form_values(page)['products'][0]['components'], raw['components'])
        visit('planner', path, action='clarify', note='Thêm một cỡ lô', revision='4')
        values.update(quotation_products=json.dumps([item | dict(alternatives='10000')]))
        visit('sales', path, action='revise', revision='5', **values)
        self.assertEqual(db.execute('SELECT owner FROM workplace_tasks WHERE id=?', (path.split('/')[-1],)).fetchone()[0], 'planner')
        visit('planner', path, action='receive', revision='6')
        copied = form_values(visit('planner', url)[1])['products'][0]
        self.assertEqual(copied['components'][0]['quantity'], '18')
        self.assertNotIn('available', copied['components'][0])
        self.assertEqual(copied['quantity_options'][1]['quantity'], '10000')
        visit('planner', path, action='clarify', note='Sửa quy cách', revision='7')
        values.update(quotation_products=json.dumps([item | dict(per_box='20')]))
        visit('sales', path, action='revise', revision='8', **values)
        visit('planner', path, action='receive', revision='9')
        page = visit('planner', url)[1]
        self.assertFalse(form_values(page)['products'][0]['components'])
        recipes = json.loads(unescape(re.search(r'id="cost-data">([^<]+)</textarea>', page)[1]))['recipes']
        component = recipes[0]['components'][0]
        self.assertEqual(component['quantity'], '18')
        for key in ('available', 'paid_lots', 'tier_prices', 'request_line'):
            self.assertNotIn(key, component)
        self.assertNotIn('Giá KHVT riêng', visit('admin', url)[1])
        self.assertEqual(db.execute('SELECT COUNT(*) FROM quotation_cost_estimates').fetchone()[0], 0)

    def test_same_filename_different_bytes_never_prefills_components(self):
        import sqlite3
        import quote_intake
        from quotation_briefs import DOCUMENT_FIELDS
        from quotation_cost_views import revision_comparison
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        quote_intake.initialize(db)
        source = dict(inputs=dict(products=[dict(intake_line='1', components=[{'material':'1'}])]))
        for number, key in enumerate(DOCUMENT_FIELDS, 1):
            def version(n, data):
                row = dict(name='A', kind='powder', package='sachet', sale='box', net='3', per_box='15',
                           lot='5000', alternatives='10000' if n > 1 else '', **{key:'CT.pdf'})
                quote_intake.save(db, number, n, dict(inputs={}, products=[convert(row)]), [('CT.pdf', data)])
                return quote_intake.load(db, number, n)
            first, same, changed = version(1, b'A'), version(2, b'A'), version(3, b'B')
            self.assertEqual(costing.reuse_inputs(source, first, same)[1], ['1'])
            self.assertEqual(costing.reuse_inputs(source, first, changed)[1], [])
            self.assertIn('đã đổi', revision_comparison(first, changed))
            self.assertIn('10.000', revision_comparison(first, same))
            del first['products'][0]['document_digests']
            self.assertEqual(costing.reuse_inputs(source, first, same)[1], [])

    def test_reordered_replaced_and_duplicate_products(self):
        def item(name, per_box='20'):
            return convert(dict(name=name, kind='powder', package='sachet', sale='box', net='3',
                                per_box=per_box, lot='5000', alternatives='10000'))
        one, two = item('A'), item('B')
        source = dict(inputs=dict(terms='Đã báo', products=[
            dict(intake_line='1', vat='8', components=[dict(material='1', paid_lots=['a'], paid_skip='b',
                 film_lots={'5000': '30', '6000': '36'}, tier_purchases={'6000': '45'}, available='5')]),
            dict(intake_line='2', vat='10', components=[])]))
        old = dict(inputs={}, products=[one, two])
        def reuse(products):
            return costing.reuse_inputs(source, old, dict(inputs={}, products=products))
        result, matched = reuse([two, one])
        self.assertEqual(matched, ['1', '2'])
        self.assertEqual([row['vat'] for row in result['products']], ['10', '8'])
        line = result['products'][1]['components'][0]
        self.assertEqual(line, dict(material='1', film_lots={'5000': '30'}, tier_purchases={}))
        self.assertEqual(reuse([one, one])[0], None)
        self.assertEqual(reuse([item('A', '10')])[0], None)
        self.assertEqual(reuse([item('C'), two])[1], ['2'])
        self.assertIn('available', source['inputs']['products'][0]['components'][0])

    def test_costing_preview_then_signed_revision_with_an_extra_quantity(self):
        f = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        db, visit = f.fixture.db, f.visit
        product = dict(name='Cốm thử', kind='granules', net='8', package='sachet', sale='box',
                       per_box='15', lot='5000', scope='full')
        values = dict(due='2099-06-01', quotation_products=json.dumps([product]), intake_quote_mode='full')
        path, _ = visit('sales', '/quotations/new', customer_id=f.customer, **values)
        identity = int(path.rsplit('/', 1)[1])
        visit('planner', path, action='receive', revision='0')
        url = path + '/costing'
        raw = dict(intake_line='1', vat='8', profile='manual', manual_labor='300',
                   labor_note='Đã chốt', material_markup='30', warehouse_confirmation='Xác nhận cũ',
                   components=[dict(material=f.fixture.material.rsplit('/', 1)[1], basis='piece',
                                    quantity='8', unit='g', group='ingredient', loss='5', supplier_estimate=True,
                                    estimate_price='100.000', estimate_supplier='Nguồn nội bộ', available='2',
                                    tier_prices={'5000': '90.000'})],
                   quantity_options=[dict(quantity='5000', note='Mức gốc', labor_cost_total='15000000')])
        data = dict(book='', quote_mode='full', products=[raw])
        fields = dict(finance_reviewer='finance', revision='1', calculation=json.dumps(data), lead_time='12 ngày')
        _, page = visit('planner', url, action='preview', **fields)
        digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', page)[1]
        token = re.search(r'name="draft_token" value="([a-f0-9]{64})"', page)[1]
        self.assertIsNone(costing.get_estimate(db, identity, 1))
        opened = visit('planner', url)[1]
        self.assertIn('Đã mở lại bản tính thử', opened)
        self.assertIn('value="12 ngày"', opened)
        self.assertIn('value="finance" selected', opened)
        self.assertIn('Nguồn nội bộ', opened)
        self.assertNotIn('Nguồn nội bộ', visit('admin', url)[1])
        visit('sales', url, expected=403)
        self.assertEqual(form_values(visit('planner', url + '?fresh=1')[1])['products'][0]['components'], [])
        visit('planner', url, action='submit', estimate_digest=digest, draft_token='outdated', expected=422, **fields)
        visit('planner', url, action='submit', estimate_digest=digest, draft_token=token, **fields)
        self.assertEqual(db.execute('SELECT count(*) FROM quotation_cost_previews').fetchone()[0], 0)
        visit('finance', path, action='finance_approve', revision='2', signer='director')
        visit('director', path, action='approve_final', revision='3')
        signed = db.execute('SELECT data FROM quotation_signatures WHERE version=1').fetchone()[0]
        v1 = costing.get_estimate(db, identity, 1)
        values.update(quotation_products=json.dumps([product | dict(alternatives='10000')]))
        visit('sales', path, action='revise', revision='4', **values)
        visit('planner', path, action='receive', revision='5')
        page = visit('planner', url)[1]
        self.assertIn('Đã lấy lại bảng tính phiên bản 1', page)
        self.assertNotIn('value="12 ngày"', page)
        self.assertIn('Giao dự kiến 12 ngày', page)
        self.assertIn('Định mức 8 g', page)
        self.assertNotIn('Nguồn nội bộ', visit('sales', path)[1])
        visit('sales', url, expected=403)
        prepared = form_values(page)
        copied = prepared['products'][0]
        self.assertEqual(copied['manual_labor'], '300')
        self.assertEqual(copied['material_markup'], '30')
        self.assertFalse(copied['warehouse_confirmation'])
        self.assertNotIn('available', copied['components'][0])
        self.assertEqual(copied['components'][0]['tier_prices'], {'5000': '90.000'})
        first, new = copied['quantity_options']
        self.assertEqual((first['quantity'], first['note'], first['labor_cost_total']), ('5000', 'Mức gốc', '15000000'))
        self.assertEqual(new, dict(quantity='10000', note='', new_size=True))
        self.assertIsNone(costing.get_estimate(db, identity, 2))
        fields.update(revision='6', calculation=json.dumps(prepared))
        _, page = visit('planner', url, action='preview', **fields)
        digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', page)[1]
        visit('planner', url, action='submit', estimate_digest=digest, **fields)
        tiers = costing.get_estimate(db, identity, 2)['products'][0]['tiers']
        self.assertEqual([(t['quantity'], t['lines'][0]['rate']) for t in tiers], [(5000, 90000), (10000, 100000)])
        self.assertEqual(costing.get_estimate(db, identity, 1), v1)
        self.assertEqual(db.execute('SELECT data FROM quotation_signatures WHERE version=1').fetchone()[0], signed)
