import unittest
from decimal import Decimal

from quotation_costing import product_quote, costing_rows, review_points, tier_profit
from quotation_cost_views import cost_summary
from quotation_products import convert
from quotation_tariff import PUBLISHED_BOOK


class FilmProfitTest(unittest.TestCase):
    def setUp(self):
        self.request = convert(dict(name='Mẫu', kind='capsule', package='blister', sale='box', capsule='0',
                                    strip='10', blisters_box='6', pill_mg='500', lot='3000', alternatives='5000'))
        self.materials = {
            '1': dict(code='BB-1', name='Màng nhôm ép vỉ', group='primary', kind='packaging', unit='Kg', price=300000),
            '2': dict(code='BB-2', name='PVC trong', group='blister_form', kind='packaging', unit='kg', price=60000),
            '3': dict(code='BB-3', name='Hộp', group='secondary', kind='packaging', unit='cái', price=1000),
        }
        self.foil = dict(material='1', quantity='45', unit='mg', basis='piece', per='1', loss='7', moq='20')
        self.options = [dict(quantity='5000'), dict(quantity='3000', packaging_moq='separate')]

    def calculate(self, lines, **extra):
        profiles = PUBLISHED_BOOK['profiles']
        profile = next(i for i, row in enumerate(profiles) if row['kind'] == 'capsule')
        data = dict(intake_line='1', quantity_options=self.options, profile=str(profile), components=lines,
                    vat='8', labor_margin='28', mold_note='Sẵn', tier_rule='floor', packaging_markup='20') | extra
        prepared = costing_rows([self.request], [data], strict=True)[0]
        return product_quote(prepared, profiles, self.materials, self.request)

    def test_weight_per_tablet_per_blister_and_per_box(self):
        pvc = dict(self.foil, material='2', unit='g', quantity='0,4', basis='package')
        box = dict(material='3', quantity='1', basis='pack', loss='7')
        result = self.calculate([self.foil, pvc, box])
        first, second = result['tiers']
        foil = first['lines'][0]
        self.assertEqual([line['used'] for line in first['lines']], ['8.667', '7.704', '3210'])
        self.assertEqual((foil['purchase'], foil['closing_stock']), ('20', '11.333'))
        self.assertEqual((foil['film']['count'], foil['film']['blisters']), ('180000', 18000))
        self.assertEqual(second['lines'][0]['used'], '14.445')
        with self.assertRaisesRegex(ValueError, 'đơn vị định mức màng'):
            self.calculate([dict(self.foil, unit='')])
        alternative = self.calculate([dict(self.foil, quantity='45', unit='g', per='1.000')])
        self.assertEqual(alternative['tiers'][0]['lines'][0]['used'], '8.667')
        old = self.calculate([dict(self.foil, basis='pack')])
        self.assertEqual(old['tiers'][0]['lines'][0]['used'], '0.14445')
        self.assertTrue(any('chọn Viên' in text for text in review_points(old, '2099-01-01')))

    def test_inputs_by_lot_are_not_scaled_twice(self):
        line = dict(self.foil, basis='film_lot', film_lots={'5000':'12', '3000':'8,5'})
        self.assertEqual([t['lines'][0]['used'] for t in self.calculate([line])['tiers']], ['8.5', '12'])
        for bad in (dict(line, material='3'), dict(line, film_lots={'5000':'12'})):
            with self.assertRaises(ValueError):
                self.calculate([bad])

    def test_internal_labor_does_not_change_selling_price_or_leak(self):
        result = self.calculate([self.foil])
        first = result['tiers'][0]
        self.assertEqual(result['labor_margin'], '0')
        self.assertEqual(first['rate'], 340)
        self.options[1]['labor_cost_total'] = '50.000.000'
        actual = self.calculate([self.foil])
        updated = actual['tiers'][0]
        self.assertEqual(first['total'], updated['total'])
        self.assertEqual(updated['labor_cost_total'], 50000000)
        self.assertNotIn('labor_cost_total', actual['tiers'][1])
        self.assertEqual((first['labor_sale'], first['labor_cost']), (61200000, 44064000))
        self.assertEqual(updated['labor_cost'], 50000000)
        self.assertEqual(tier_profit(actual, updated)['profit'] - tier_profit(result, first)['profit'], -5936000)
        self.options[1]['labor_cost_total'] = '99.000.000'
        loss = self.calculate([self.foil])
        self.assertTrue(any('đang lỗ' in text for text in review_points(loss, '2099-01-01')))
        snapshot = dict(products=[actual], terms='', labor_source='')
        internal = cost_summary(snapshot)
        public = cost_summary(snapshot, internal=False)
        for text in ('Lợi nhuận dự tính', 'Biên lãi', 'Lãi gia công', '8,667 Kg'):
            self.assertIn(text, internal)
            self.assertNotIn(text, public)

    def test_profit_excludes_tax_and_unpriced_services_counts_charged_surplus_once(self):
        tier = dict(before_vat=130, quantity=10, labor_cost=500, cost=1000, balance_fee=220,
                    mold_fee=500, additional_fees=[dict(state='separate', amount=330), dict(state='allocate', amount=110)],
                    lines=[dict(kind='material', balance_cost=150), dict(kind='packaging', balance_cost=100)],
                    material_moq=dict(state='separate'), packaging_moq=dict(state='included'))
        data = tier_profit(dict(vat='10'), tier)
        self.assertEqual((data['revenue'], data['cost'], data['profit'], data['margin']), (1400, 1250, 150, Decimal('10.71')))
        tier['packaging_moq']['state'] = 'pending'
        self.assertEqual(tier_profit(dict(vat='10'), tier)['surplus_cost'], 150)
