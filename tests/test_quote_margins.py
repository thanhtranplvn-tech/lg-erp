import json
import re
import unittest
from decimal import Decimal
from urllib.request import Request, urlopen

import quotation_costing as costing
import quotation_margins as margins
import test_quote_manufacturing_workflow as workflow


def prepare(fixture, *, proposed=False):
    item = dict(name='Bột mẫu', kind='powder', package='sachet', sale='box', scope='full', net='3',
                per_box='20', lot='5000', alternatives='10000')
    path, _ = fixture.visit('sales', '/quotations/new', customer_id=fixture.customer, due='2099-06-01',
                            quotation_products=json.dumps([item]))
    fixture.visit('planner', path, action='receive', revision='0')
    product = dict(intake_line='1', vat='8', profile='4', components=[])
    if proposed:
        product['quantity_options'] = [dict(quantity='5000'), dict(quantity='10000'),
                                       dict(quantity='20000', khvt=True, labor_rate='280', labor_reason='Theo lô')]
    data = dict(book=costing.BOOK_ID, quote_mode='fee', products=[product])
    fields = dict(finance_reviewer='finance', revision='1', calculation=json.dumps(data))
    _, preview = fixture.visit('planner', path + '/costing', action='preview', **fields)
    digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', preview)[1]
    fixture.visit('planner', path + '/costing', action='submit', estimate_digest=digest, **fields)
    fixture.visit('finance', path, action='finance_approve', revision='2', signer='director')
    return path


class DirectorMarginsTest(unittest.TestCase):
    def test_single_lot_fee_needs_internal_reason_for_loss(self):
        fixture = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        path = prepare(fixture)
        visit, db = fixture.visit, fixture.fixture.db
        identity = int(path.rsplit('/',1)[-1])
        other = costing.get_estimate(db,identity,1)['products'][0]['tiers'][1]['total']
        values = dict(margin_form='1',labor_margin_1='28',fee_5000_1='100')
        _,page = visit('director',path,action='adjust_margins',revision='3',**values)
        self.assertIn('Phương án có lỗ',page)
        self.assertIn('TGĐ chốt đơn giá gia công riêng',page)
        first,second = costing.get_estimate(db,identity,1)['products'][0]['tiers']
        self.assertEqual((first['rate'], second['total']),(100,other))
        approval = dict(values,action='approve_final',revision='4',confirm_price='yes')
        visit('director',path,expected=422,**approval)
        visit('director',path,loss_reason='Thử kênh nội bộ',**approval)
        self.assertIn('Thử kênh nội bộ',visit('director',path)[1])
        self.assertNotIn('Thử kênh nội bộ',visit('sales',path)[1])

    def test_planning_suggestion_can_be_excluded_from_final_letter(self):
        fixture = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        visit, db = fixture.visit, fixture.fixture.db
        path = prepare(fixture, proposed=True)
        self.assertIn('name="omit_20000_1"', visit('director', path)[1])
        self.assertNotIn('name="omit_5000_1"', visit('director', path)[1])
        choices = dict(labor_margin_1='28', omit_20000_1='1', margin_form='1')
        visit('director', path, action='approve_final', revision='3', expected=422, **choices)
        visit('director', path, action='adjust_margins', revision='3', **choices)
        visit('director', path, action='approve_final', revision='4', confirm_price='yes', **choices)
        saved = costing.get_estimate(db, int(path.split('/')[-1]), 1)
        self.assertTrue(saved['products'][0]['tiers'][2]['omit'])
        self.assertNotIn('20.000 hộp', costing.sale_summary(saved))
        visit('sales', path, action='sent', revision='5', channel='Email')
        order = dict(action='create', quote_id=path.split('/')[-1], quote_version='1',
                     customer_id=fixture.customer, customer_accepted='1', delivery='2099-07-04')
        error = visit('sales', '/records/customer-pos/new', expected=422, quantity='20000', **order)[1]
        self.assertIn('mức số lượng đã duyệt', error)
        visit('sales', '/records/customer-pos/new', quantity='10000', **order)

    def test_tariff_markup_moq_and_separate_product(self):
        items = [dict(material='1', basis='pack', quantity='1', moq='15'),
                 dict(material='2', basis='pack', quantity='2', markup_override='0', moq='30')]
        materials = {str(n):dict(name='Mẫu', kind=kind, code=str(n), price=100, unit='kg')
                     for n, kind in enumerate(('material', 'packaging'), 1)}
        values = dict(name='Mẫu', unit='hộp', specification='Hộp 1 gói', pack_size='1', profile='manual',
                      manual_labor='1000', labor_note='Thử', components=items, vat='10', material_markup='40',
                      packaging_markup='20', quantity_options=[dict(quantity='10', material_moq='separate',
                                                                   packaging_moq='included')])
        product = costing.product_quote(values, [dict(published=True)], materials)
        snapshot = dict(products=[product, json.loads(json.dumps(product))])
        original = margins.percentages(snapshot)
        self.assertEqual(original['labor_margin_1'], 28)
        for target, expected in [(30, 1029), (25, 960), (28, 1000)]:
            rates = dict(original, labor_margin_1=Decimal(target), material_markup_1=Decimal(50))
            changed = margins.reprice(snapshot, rates)
            self.assertEqual(changed['products'][1], product)
            tier = changed['products'][0]['tiers'][0]
            self.assertEqual(tier['rate'], expected)
            self.assertEqual(tier['balance_fee'], 825)
            self.assertEqual(tier['before_vat'], expected + 150 + 200 + 100)
            self.assertEqual(tier['total'], tier['after_vat'] * 10 + 825)
            self.assertEqual(tier['lines'][1]['markup_override'], '0')
            self.assertEqual(tier['estimated_labor_cost'], 7200)
        self.assertEqual(snapshot['products'][0]['tiers'][0]['rate'], 1000)
        self.assertEqual(margins.reprice(snapshot, original), snapshot)

    def test_only_assigned_director_can_reset_or_approve_the_exact_pdf(self):
        fixture = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        visit, db = fixture.visit, fixture.fixture.db
        path = prepare(fixture)
        identity = int(path.split('/')[-1])

        def pdf(actor, suffix):
            request = Request(f'http://127.0.0.1:{fixture.fixture.server.server_port}{path}{suffix}',
                              headers={'Cookie': 'erp_session=' + fixture.fixture.tokens[actor]})
            with urlopen(request, timeout=10) as response:
                return response.read()

        approval = '/approval-pdf/1'
        first = pdf('director', approval)
        self.assertIn('Điều chỉnh lợi nhuận', visit('director', path)[1])
        for actor in ('finance', 'planner', 'sales', 'admin'):
            visit(actor, path, action='adjust_margins', revision='3', labor_margin_1='30', expected=403)
        for invalid in ('-1', '100', 'abc', ''):
            visit('director', path, action='adjust_margins', revision='3', labor_margin_1=invalid, expected=422)
        visit('director', path, action='approve_final', revision='3', labor_margin_1='30', expected=422)
        _, page = visit('director', path, action='adjust_margins', revision='3', labor_margin_1='30')
        self.assertIn('28% → 30%', page)
        self.assertNotEqual(first, pdf('director', approval))
        self.assertEqual(first, pdf('finance', approval + '?baseline=1'))
        visit('director', path, action='reset_margins', revision='3', expected=422)
        visit('director', path, action='reset_margins', revision='4')
        self.assertEqual(first, pdf('director', approval))
        for rev, pct in [('5','30'), ('6','25,0')]:
            visit('director', path, action='adjust_margins', revision=rev, labor_margin_1=pct)
        updated = costing.get_estimate(db, identity, 1)
        self.assertEqual([t['rate'] for t in updated['products'][0]['tiers']], [518,384])
        visit('director', path, action='approve_final', revision='7', expected=422)
        final = pdf('director', approval)
        visit('director', path, action='approve_final', revision='7', confirm_price='yes', labor_margin_1='25')
        self.assertEqual(pdf('sales', '/signed-files/1'), final)
        self.assertNotIn('Biên lãi gia công', visit('sales', path)[1])
        visit('director', path, action='reset_margins', revision='8', expected=403)
        self.assertEqual(db.execute('SELECT count(*) FROM quotation_margin_history').fetchone()[0], 4)
