import json
import re
import unittest
from decimal import Decimal
from urllib.request import Request, urlopen

import test_quote_manufacturing_workflow as workflow
from quotation_costing import get_estimate, product_quote, tier_profit, review_points
from quotation_cost_views import cost_summary
from quotation_margins import percentages, reprice, set_total_margin
from quotation_tariff import BOOK_ID, PUBLISHED_BOOK, published_profile


class TierPricingTest(unittest.TestCase):
    def test_custom_fee_establishes_cost_before_director_adjustment(self):
        request = dict(values=dict(kind='granules', package='sachet', net='8'), piece_unit='gói',
                       package_unit='gói', net_per_sale='0.12', net_unit='kg', package_size=15, mold='')
        lot = dict(quantity='10000', labor_rate='600', labor_reason='Giá riêng')
        row = dict(name='Cốm', specification='15 gói/hộp', unit='hộp', pack_size='15', vat='8',
                   profile=str(published_profile(request)), tier_rule='floor', quote_mode='fee',
                   quantity_options=[lot], components=[])
        def calculate():
            return product_quote(row, PUBLISHED_BOOK['profiles'], {}, request)

        product = calculate()
        tier = product['tiers'][0]
        self.assertEqual((tier['reference_rate'], tier['rate'], tier['labor_sale']), (1980, 600, 90000000))
        self.assertEqual((tier['labor_cost'], tier['estimated_labor_cost']), (64800000, 64800000))
        self.assertEqual(tier_profit(product, tier)['profit'], 25200000)
        self.assertEqual(tier_profit(product, tier)['margin'], 28)
        snapshot = dict(products=[product], terms='', labor_source='', quote_mode='fee')
        self.assertIn('72% × 600 đ/gói × 150.000 gói = 64.800.000 đ', cost_summary(snapshot))
        self.assertNotIn('Vốn ước tính', cost_summary(snapshot, internal=False))
        for margin, rate in ((25, 576), (30, 617)):
            changed = reprice(snapshot, dict(labor_margin_1=Decimal(margin)))['products'][0]
            updated = changed['tiers'][0]
            self.assertEqual((updated['rate'], updated['labor_cost']), (rate, 64800000))
            self.assertEqual(tier_profit(changed, updated)['profit'], 150000 * rate - 64800000)
        self.assertEqual(tier['rate'], 600)

        lot['labor_cost_total'] = '80.000.000'
        actual = calculate()
        self.assertEqual(tier_profit(actual, actual['tiers'][0])['profit'], 10000000)
        actual_snapshot = dict(snapshot, products=[actual])
        self.assertIsNone(percentages(actual_snapshot)['labor_margin_1'])
        self.assertEqual(reprice(actual_snapshot, percentages(actual_snapshot)), actual_snapshot)
        self.assertIn('Vốn thực tế cả lô 80.000.000 đ', cost_summary(actual_snapshot))
        changed = reprice(actual_snapshot, dict(labor_margin_1=Decimal(25)))['products'][0]
        self.assertEqual(tier_profit(changed, changed['tiers'][0])['cost'], 80000000)
        self.assertEqual(changed['tiers'][0]['rate'], 712)
        self.assertEqual(tier_profit(changed, changed['tiers'][0])['margin'], Decimal('25.09'))
        self.assertEqual(percentages(dict(snapshot, products=[changed]))['labor_margin_1'], 25)
        self.assertEqual(reprice(actual_snapshot, dict(labor_margin_1=Decimal(28)))['products'][0]['tiers'][0]['rate'], 741)
        from quotation_margins import losses, read_rates
        rates = read_rates(actual_snapshot,dict(labor_margin_1='25',fee_10000_1='500'))
        special = reprice(actual_snapshot,rates)
        self.assertEqual(percentages(special),rates)
        self.assertEqual(special['products'][0]['tiers'][0]['rate'],500)
        self.assertEqual(tier_profit(special['products'][0],special['products'][0]['tiers'][0])['profit'],-5000000)
        self.assertTrue(losses(special))
        self.assertFalse(losses(actual_snapshot))
        with self.assertRaises(ValueError):
            read_rates(actual_snapshot,dict(fee_10000_1='-10'))

        # A saved pre-upgrade version must still display its original basis and loss.
        legacy = dict(tier, tariff_rate=1980, labor_cost=213840000, estimated_labor_cost=213840000, cost=213840000)
        del legacy['reference_rate']
        self.assertEqual(tier_profit(product, legacy)['profit'], -123840000)
        self.assertIn('72% × 1.980 đ/gói', cost_summary(dict(snapshot, products=[dict(product, tiers=[legacy])])))

    def test_full_quote_fee_override_and_actual_cost_are_local_to_one_lot(self):
        lot = dict(quantity='10000', labor_rate='600', labor_reason='Lô lớn')
        row = dict(name='Cốm', specification='15 gói/hộp', unit='hộp', pack_size='15', vat='8',
                   profile='manual', manual_labor='1980', labor_note='Giá chung', quote_mode='full',
                   quantity_options=[dict(quantity='5000'), lot],
                   components=[dict(material='1', basis='pack', quantity='1')])
        materials = {'1': dict(kind='packaging', code='BB', name='Hộp', price=3500, unit='cái')}
        def tiers():
            return product_quote(row, PUBLISHED_BOOK['profiles'], materials)['tiers']
        first, second = tiers()
        self.assertEqual((first['labor_cost'], second['labor_cost']), (106920000, 64800000))
        self.assertEqual((second['cost'], second['before_vat']), (99800000, 12500))
        lot.update(labor_cost_total='81.000.000')
        self.assertEqual(tiers()[1]['cost'], 116000000)
        self.assertEqual(tiers()[0], first)
        lot.clear()
        lot.update(quantity='10000')
        self.assertEqual(tiers()[1]['labor_cost'], 213840000)

    def test_box_price_by_quantity_preserves_catalog_and_other_materials(self):
        catalog = {
            '1': dict(kind='packaging', code='BB1', name='Hộp', price=3500, unit='cái'),
            '2': dict(kind='material', code='NL2', name='Nguyên liệu', price=100000, unit='kg'),
        }
        profiles = [dict(form='Mẫu', pack='1', tiers=[(3000, 500)])]
        quantities = [3000, 5000, 10000]
        product = dict(quote_mode='full', name='Mẫu', specification='Hộp', unit='hộp', pack_size='1',
                       profile='0', vat='8', review_moq=True, material_markup='40', packaging_markup='20',
                       quantity_options=[dict(quantity=str(q)) for q in quantities],
                       components=[dict(material='1', basis='pack', quantity='1',
                                        tier_prices={'5000': '3.200', '10000': '2800'}),
                                   dict(material='2', basis='pack', quantity='0.01',
                                        tier_prices={'10000': '90.000'})])
        tiers = product_quote(product, profiles, catalog)['tiers']
        self.assertEqual([[line['rate'] for line in tier['lines']] for tier in tiers],
                         [[3500, 100000], [3200, 100000], [2800, 90000]])
        self.assertEqual([tier['lines'][0]['cost'] for tier in tiers], [10500000, 16000000, 28000000])
        del product['components'][0]['tier_prices']['5000']
        revised = product_quote(product, profiles, catalog)['tiers']
        self.assertEqual(revised[1]['lines'][0]['rate'], 3500)
        self.assertEqual(revised[2], tiers[2])
        self.assertEqual(catalog['1']['price'], 3500)

    def test_lot_specific_inputs_and_moq(self):
        materials = {
            '1': dict(kind='material', code='NL1', name='A', price=1000, unit='kg'),
            '2': dict(kind='packaging', code='BB2', name='B', price=190, unit='cái'),
        }
        product = dict(quote_mode='full', name='Thử', specification='Hộp', unit='hộp', pack_size='1',
                       profile='0', vat='8', review_moq=True, material_markup='40', packaging_markup='20',
                       quantity_options=[dict(quantity='20', material_moq='separate'), dict(quantity='10')],
                       components=[dict(material='1', basis='pack', quantity='1', moq='30', tier_prices={'20':'800'}),
                                   dict(material='2', basis='pack', quantity='1', tier_prices={'20':'150'})])
        profiles = [dict(form='Mẫu', pack='1', tiers=[(10, 500)])]
        result = product_quote(product, profiles, materials)
        small, large = result['tiers']
        self.assertEqual(result['rounding'], 100)
        self.assertEqual((small['labor_sale'], small['labor_cost'], small['cost']), (5000, 3600, 15500))
        self.assertEqual([row['rate'] for row in small['lines']], [1000, 190])
        self.assertEqual([row['rate'] for row in large['lines']], [800, 150])
        self.assertEqual((small['before_vat'], large['before_vat'], large['balance_fee']), (2200, 1800, 12096))
        self.assertEqual(large['lines'][0]['balance_cost'], 8000)
        self.assertEqual(materials['1']['price'], 1000)
        snapshot = dict(products=[result], terms='', quote_mode='full', labor_source='')
        self.assertIn('Giá riêng theo cỡ lô', cost_summary(snapshot))
        self.assertNotIn('Giá riêng theo cỡ lô', cost_summary(snapshot, internal=False))
        rates = dict(percentages(snapshot), target_20_1=Decimal('23'))
        adjusted = reprice(snapshot, rates)['products'][0]
        a, b = adjusted['tiers']
        self.assertEqual((a['total'], a['before_vat']), (small['total'], 2200))
        self.assertEqual(b['balance_fee'], 12096)
        self.assertEqual(b['before_vat'], 1700)
        self.assertEqual(b['total'], 1700 * 108 // 100 * 20 + 12096)
        self.assertGreaterEqual(tier_profit(adjusted, b)['margin'], 23)
        self.assertLess(tier_profit(adjusted, dict(b, before_vat=1600))['margin'], 23)
        reversed_total = dict(result, tiers=[small, dict(large, total=small['total'] - 1)])
        self.assertTrue(any('Tổng tiền lô' in note for note in review_points(reversed_total, '2099-12-01')))
        for malformed in ({'20':'-1'}, {'30':'750'}, {'20':'0'}, ['700']):
            product['components'][0]['tier_prices'] = malformed
            with self.assertRaises(ValueError):
                product_quote(product, profiles, materials)

    def test_margin_examples_and_no_double_tax(self):
        product = dict(vat='8', rounding=100)
        for count, price in [(3000,59800), (10000,50100), (20000,48300)]:
            revenue = price * count
            cost = revenue * 77 // 100
            item = dict(quantity=count, cost=cost, labor_cost=0, lines=[], balance_fee=0, before_vat=50000)
            set_total_margin(product, item, Decimal('23'))
            totals = tier_profit(product, item)
            self.assertEqual((totals['revenue'], totals['profit'], totals['margin']),
                             (revenue, revenue * 23 // 100, 23))
            self.assertEqual(item['total'], revenue * 108 // 100)

    def test_director_reprices_one_tier_and_signed_order_inherits_it(self):
        f = workflow.QuoteManufacturingWorkflowTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        db, visit = f.fixture.db, f.visit
        request = dict(name='Bột thử', kind='powder', package='sachet', sale='box', scope='full', net='3',
                       per_box='20', lot='5000', alternatives='10000')
        path, _ = visit('sales', '/quotations/new', customer_id=f.customer, due='2099-06-01',
                        quotation_products=json.dumps([request]))
        identity = int(path.split('/')[-1])
        visit('planner', path, action='receive', revision='0')
        material = dict(material=f.fixture.material.rsplit('/', 1)[1], basis='net', quantity='1', supplier_estimate=True,
                        estimate_price='100.000', estimate_supplier='NCC thử', tier_prices={'10000':'80.000'})
        product = dict(intake_line='1', vat='8', profile='4', components=[material], material_markup='40')
        fields = dict(finance_reviewer='finance', revision='1',
                      calculation=json.dumps(dict(book=BOOK_ID, quote_mode='full', products=[product])))
        _, preview = visit('planner', path + '/costing', action='preview', **fields)
        self.assertIn('data-lot-prices', preview)
        self.assertIn('data-lot-price', preview)
        self.assertIn('data-reset-lot-price', preview)
        digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', preview)[1]
        visit('planner', path + '/costing', action='submit', estimate_digest=digest, **fields)
        visit('finance', path, action='finance_approve', revision='2', signer='director')
        original = get_estimate(db, identity, 1)['products'][0]
        edit = dict(margin_form='1', labor_margin_1='28', material_markup_1='40', target_10000_1='23')
        visit('director', path, expected=422, action='adjust_margins', revision='3', **dict(edit, target_10000_1='100'))
        _, page = visit('director', path, action='adjust_margins', revision='3', **edit)
        self.assertIn('Biên tổng TGĐ chọn 23%', page)
        updated = get_estimate(db, identity, 1)['products'][0]
        first, second = updated['tiers']
        self.assertEqual(first['total'], original['tiers'][0]['total'])
        self.assertNotEqual(second['total'], original['tiers'][1]['total'])
        self.assertEqual(second['lines'][0]['rate'], 80000)
        self.assertEqual(second['labor_cost'], 57600000)

        def pdf(actor, suffix):
            req = Request(f'http://127.0.0.1:{f.fixture.server.server_port}{path}{suffix}',
                          headers={'Cookie': 'erp_session=' + f.fixture.tokens[actor]})
            with urlopen(req, timeout=10) as response:
                return response.read()

        approved = pdf('director', '/approval-pdf/1')
        visit('director', path, action='approve_final', revision='4', confirm_price='yes', **edit)
        self.assertEqual(approved, pdf('sales', '/signed-files/1'))
        visit('sales', path, action='sent', revision='5')
        visit('sales', '/records/customer-pos/new', action='create', customer_id=f.customer, quote_id=str(identity),
              quote_version='1', customer_accepted='1', delivery='2099-07-04', quantity='10000')
        order = json.loads(db.execute('SELECT accepted_pricing FROM customer_po_lines').fetchone()[0])
        self.assertEqual(order['total'], second['total'])
        self.assertEqual(order['before_vat'], second['before_vat'])
        from factory_controls import plan_costs
        expected = tier_profit(updated,second)
        self.assertEqual(plan_costs(db, 1), (expected['revenue'],expected['cost']))
        db.execute("UPDATE customer_po_lines SET accepted_pricing=? WHERE po_id=1",
                   (json.dumps(dict(order,before_vat=order['before_vat']+1)),))
        self.assertIsNone(plan_costs(db,1))
