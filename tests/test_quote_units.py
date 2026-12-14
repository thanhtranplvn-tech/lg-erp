import unittest
from decimal import Decimal

import test_quality_lots
from quotation_costing import LIBRARY_URL, current_tariff, product_quote
from quotation_products import convert
from quotation_tariff import PUBLISHED_BOOK, published_profile


class QuoteUnitTests(unittest.TestCase):
    def item(self, kind='water', unit='ml', value='8', package='sachet', **extra):
        return convert(dict(name='Thử đơn vị', kind=kind, package=package, sale='box', per_box='20',
                            net=value, measure_unit=unit, lot='5000', **extra))

    def test_units_and_full_batch_totals(self):
        for kind, unit, amount, package, total, net_unit, profile in (
            ('water', 'ml', '8', 'sachet', '0.16', 'lít', None),
            ('water', 'g', '8', 'sachet', '0.16', 'kg', 0),
            ('drink', 'lít', '0,5', 'flask', '10', 'lít', None),
            ('syrup', 'ml', '100', 'flask', '2', 'lít', None),
            ('jelly', 'ml', '10', 'sachet', '0.2', 'lít', None),
            ('powder', 'mg', '2000', 'sachet', '0.04', 'kg', 4),
            ('granules', 'mg', '4000', 'sachet', '0.08', 'kg', 7),
        ):
            with self.subTest(kind=kind):
                product = self.item(kind, unit, amount, package)
                self.assertEqual((product['net_per_sale'], product['net_unit']), (total, net_unit))
                self.assertIn(unit + '/' + product['piece_unit'], product['specification'])
                self.assertEqual(published_profile(product), profile)
                self.assertEqual(convert(product['values'])['specification'], product['specification'])
        pill = self.item('capsule', 'g', '', 'piece', capsule='0', pill_mg='0,5')
        self.assertEqual(pill['net_per_sale'], '0.01')
        self.assertEqual(published_profile(pill), 11)
        for unit in ('ml', 'lít', 'unknown'):
            with self.assertRaises(ValueError):
                self.item('powder', unit)

    def test_no_implicit_density_or_crossing_thresholds(self):
        water = self.item()
        row = dict(name='Mẫu', specification='20 gói/hộp', unit='hộp', pack_size='20', quantities='5000',
                   vat='8', profile='0', quote_mode='fee', components=[])
        def price(**kwargs):
            return product_quote(row | kwargs, PUBLISHED_BOOK['profiles'], {}, water)
        for density in ('', '0', '-1', 'abc', '2,500001'):
            with self.assertRaises(ValueError):
                price(density=density)
        with self.assertRaises(ValueError):
            price(density='1', water_grams='9')
        result = price(density='2,5')
        self.assertEqual(result['tiers'][0]['rate'], 670)
        self.assertEqual(result['density'], '2.5')
        self.assertEqual(price(profile='manual', manual_labor='555', labor_note='Đã xác nhận')['tiers'][0]['rate'], 555)
        self.assertEqual(published_profile(self.item('jelly', 'ml', '10'), density=Decimal('1.5')), 3)

    def test_editable_ranges_permissions_overlap_and_revisions(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        send = fixture.request
        db = fixture.db
        data = dict(action='range', range_revision='0', range_type='water/ml', low='2', high='20',
                    cut_0='100.000', price_0='580', position='new', profile='0')
        send('warehouse', LIBRARY_URL, expected=403, **data)
        for update in (dict(range_type='water/g'), dict(low='0'), dict(high='1'), dict(price_0='0'),
                       dict(cut_1='100', price_1='1'), dict(range_type='water/mg')):
            send('admin', LIBRARY_URL, expected=422, **(data | update))
        self.assertEqual(current_tariff(db)['revision'], 0)
        _, page = send('admin', LIBRARY_URL, **data)
        self.assertIn('Đơn giá Gói nước · 2–20 ml/gói', page)
        profiles = current_tariff(db)['profiles']
        self.assertEqual(published_profile(self.item(), profiles=profiles), 16)
        self.assertEqual(published_profile(self.item(unit='g'), profiles=profiles), 0)
        self.assertIsNone(published_profile(self.item()))
        send('admin', LIBRARY_URL, expected=422, **data)
        data.update(range_revision='1', position='16', high='12,5')
        send('admin', LIBRARY_URL, **data)
        changed = current_tariff(db)['profiles']
        self.assertIsNone(published_profile(self.item(value='13'), profiles=changed))
        self.assertEqual(published_profile(self.item(value='13'), profiles=profiles), 16)
        self.assertEqual(published_profile(self.item(unit='g', value='22'), density=Decimal('2'), profiles=changed), 16)
        data.update(range_revision='2', position='new', range_type='drink/lít', low='0,2', high='0,5')
        send('admin', LIBRARY_URL, **data)
        self.assertEqual(published_profile(self.item('drink', 'ml', '500', 'flask'), profiles=current_tariff(db)['profiles']), 17)
        send('admin', LIBRARY_URL, expected=422, **(data | dict(range_revision='3', range_type='drink/ml', low='500', high='600')))
