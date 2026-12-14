import unittest

import quotation_costing as costing
from quotation_cost_views import cost_summary
from quotation_products import convert


MATERIALS = {
    '1': dict(code='NL-000001', kind='material', name='Nguyên liệu mẫu', unit='kg', price=100),
    '2': dict(code='BB-000002', kind='packaging', name='Hộp mẫu', unit='hộp', price=10),
}


def line(**fields):
    return dict(material='1', basis='pack', quantity='1') | fields


def product(components, **fields):
    return dict(name='Sản phẩm mẫu', specification='Hộp mẫu', unit='hộp', pack_size='1',
                quantities='10', vat='10', profile='manual', manual_labor='100',
                labor_note='Mức thử', components=components) | fields


class ManufacturingCostTest(unittest.TestCase):
    def test_shells_per_capsule_and_desiccants_per_bottle(self):
        request = dict(piece_unit='viên', package_unit='lọ', package_size=2, net_unit='kg',
                       net_per_sale='0.03', values=dict(kind='capsule'), mold=False)
        materials = dict(MATERIALS)
        materials['3'] = dict(code='NL-3', kind='material', group='capsule', name='Vỏ nang', unit='viên', price=110)
        materials['4'] = dict(code='BB-4', kind='packaging', group='desiccant', name='Hút ẩm', unit='gói', price=50)
        materials['5'] = dict(code='BB-5', kind='packaging', group='closure', name='Nắp', unit='nắp', price=10)
        items = [line(basis='piece', quantity='500', group='ingredient', unit='mg'),
                 line(material='3', basis='piece'), line(material='4', basis='package'),
                 line(material='5', basis='package', loss='1')]
        result = costing.product_quote(product(items, pack_size='60'), [], materials, request=request)
        self.assertNotIn('formula_warning', result)
        lines = result['tiers'][0]['lines']
        self.assertEqual([(row['group'], row['used']) for row in lines],
                         [('ingredient', '0.3'), ('capsule', '600'), ('desiccant', '20'), ('closure', '21')])

    def test_mass_review_does_not_count_packaging_or_waste(self):
        req = dict(piece_unit='viên', package_unit='lọ', package_size=1, net_unit='kg', net_per_sale='0.005',
                   values=dict(kind='capsule'), mold=False)
        items = [line(quantity='500,5', unit='mg', basis='piece', loss='7', group='ingredient'), line(material='2')]
        estimate = costing.product_quote(product(items, pack_size='10'), [], MATERIALS, req)
        self.assertIn('lệch +0,5 mg', estimate['formula_warning'])
        self.assertIn(estimate['formula_warning'], costing.review_points(estimate, '2099-01-01'))
        items[0]['quantity'] = '500'
        result = costing.product_quote(product(items, pack_size='10'), [], MATERIALS, req)
        self.assertNotIn('formula_warning', result)
        req['values']['kind'] = 'powder'
        req['piece_unit'] = 'gói'
        items[0].pop('loss')
        result = costing.product_quote(product(items, pack_size='10'), [], MATERIALS, req)
        self.assertTrue(any('hao hụt' in note for note in costing.review_points(result, '2099-01-01')))
        self.assertEqual(result['tiers'][0]['lines'][0]['used'], '0.05')

    def test_closing_stock_separate_from_billable_moq(self):
        for stock, expected in [('20', ('60', '100', '40', '40')), ('90', ('0', '0', '0', '10'))]:
            item = line(available=stock, moq='100', order_multiple='25')
            result = costing.product_quote(product([item], quantities='80'), [], MATERIALS)
            used = result['tiers'][0]['lines'][0]
            self.assertEqual(tuple(used[k] for k in ('shortage', 'purchase', 'balance', 'closing_stock')), expected)
            snapshot = dict(products=[result], labor_source='', terms='')
            self.assertIn('Tồn dự kiến sau sản xuất', cost_summary(snapshot))
            self.assertNotIn('Tồn dự kiến sau sản xuất', cost_summary(snapshot, internal=False))

    def test_supplier_estimate_prices_an_unstocked_material_only_for_this_quote(self):
        materials = {'1': dict(MATERIALS['1'], price=None)}
        estimate = line(supplier_estimate=True, estimate_supplier='NCC thử', estimate_price='125.000',
                        estimate_until='2099-08-31', moq='12')
        result = costing.product_quote(product([estimate]), [], materials)
        used = result['tiers'][0]['lines'][0]
        self.assertEqual((used['price_source'], used['rate'], used['cost']), ('supplier_estimate', 125000, 1250000))
        self.assertEqual((used['available'], used['shortage'], used['purchase'], used['balance']), ('0', '10', '12', '2'))
        snapshot = dict(products=[result], labor_source='', terms='')
        internal = cost_summary(snapshot, valid_until='2099-09-01')
        self.assertIn('NCC thử', internal)
        self.assertIn('Xác nhận lại đơn giá', internal)
        self.assertNotIn('NCC thử', cost_summary(snapshot, internal=False))
        self.assertIsNone(materials['1']['price'])
        for missing in ('estimate_supplier', 'estimate_price'):
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'NL-000001'):
                costing.product_quote(product([estimate | {missing: ''}]), [], materials)

    def test_catalog_price_source_is_carried_only_for_the_matching_rate(self):
        materials = MATERIALS | {'1': MATERIALS['1'] | dict(price_reference='NCC mẫu', price_valid_until='2026-12-20')}
        options = [line(), line(override_price='120', price_note='Báo giá mới'), line(price_reference='NCC khác')]
        tier = costing.product_quote(product(options), [], materials)['tiers'][0]
        self.assertEqual([(item['price_reference'], item['price_valid_until']) for item in tier['lines']],
                         [('NCC mẫu', '2026-12-20'), ('', ''), ('NCC khác', '')])

    def test_checks_group_findings_by_quantity_without_exposing_internal_prices(self):
        estimate = costing.product_quote(product([
            line(override_price='0', price_note='hàng mẫu', price_valid_until='2026-12-20'),
            line(material='2', supply='customer', customer_quantity='20', price_valid_until='2026-12-01'),
        ], quantities='10 20'), [], MATERIALS)
        points = costing.review_points(estimate, '2026-12-21')
        self.assertEqual(list(points.values()), [[10, 20], [10, 20]])
        self.assertTrue(any('20/12/2026' in msg and '21/12/2026' in msg for msg in points))
        self.assertTrue(all('BB-000002' not in msg for msg in points))
        self.assertEqual(len(costing.review_points(estimate, '2026-12-20')), 1)
        snapshot = dict(products=[estimate], labor_source='', terms='')
        internal = cost_summary(snapshot, valid_until='2026-12-21')
        self.assertIn('Cần đối chiếu (2)', internal)
        self.assertIn('10, 20 hộp', internal)
        public = cost_summary(snapshot, internal=False, valid_until='2026-12-21')
        self.assertNotIn('NL-000001', public)
        self.assertNotIn('Cần đối chiếu', public)

    def test_checks_total_vat_and_increasing_unit_price_in_quantity_order(self):
        estimate = costing.product_quote(product([line()], quantities='10 20'), [], MATERIALS)
        snapshot = dict(products=[estimate])
        costing.verify_estimate_amounts(snapshot)
        first, second = estimate['tiers']
        second['before_vat'] += 10
        first['total'] -= 1
        estimate['tiers'].reverse()
        points = costing.review_points(estimate, '2026-12-20')
        self.assertTrue(any('Đơn giá trước VAT tăng' in msg and levels == [20] for msg, levels in points.items()))
        self.assertTrue(any('Thành tiền' in msg and levels == [10] for msg, levels in points.items()))
        with self.assertRaisesRegex(ValueError, 'Đơn giá gồm VAT'):
            costing.verify_estimate_amounts(snapshot)

    def test_prices_each_intermediate_packaging_layer_for_each_requested_tier(self):
        request = convert(dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', net='3',
                               lot='3000', alternatives='5000', packaging_layers=[{'name': 'túi', 'per_parent': '2'}],
                               direct_per_layer='10', outer_packaging='Thùng', outer_quantity='24'))
        estimate = product([line(material='2', basis='layer1'), line(material='2', basis='outer')],
                           pack_size='20', quantities='3000 5000')
        first, second = costing.product_quote(estimate, [], MATERIALS, request=request)['tiers']
        self.assertEqual([item['used'] for item in first['lines']], ['6000', '125'])
        self.assertEqual([item['used'] for item in second['lines']], ['10000', '209'])

    def test_costs_only_the_company_share_and_rounds_the_order_to_multiples(self):
        tier = costing.product_quote(product([
            line(supply='mixed', customer_quantity='3', loss='10', available='2', moq='8',
                 order_multiple='5'),
            line(material='2', moq='12'),
        ], quantity_options=[dict(quantity='10', material_moq='included', packaging_moq='separate')]),
            [], MATERIALS)['tiers'][0]

        ingredient = tier['lines'][0]
        self.assertEqual((ingredient['used'], ingredient['customer_used'], ingredient['company_used']),
                         ('11', '3', '8'))
        self.assertEqual((ingredient['shortage'], ingredient['purchase'], ingredient['balance']),
                         ('6', '10', '4'))
        self.assertEqual(ingredient['cost'], 800)
        self.assertEqual(tier['material_moq'], dict(state='included', amount=440))
        self.assertEqual(tier['packaging_moq'], dict(state='separate', amount=22))
        self.assertEqual((tier['before_vat'], tier['after_vat'], tier['balance_fee'], tier['total']),
                         (230, 253, 22, 2552))

    def test_line_markup_can_inherit_group_or_override_with_zero_and_applies_to_moq(self):
        estimate = costing.product_quote(product([
            line(markup_override=''),
            line(markup_override='0', moq='15'),
            line(material='2', markup_override='50,5', moq='15'),
        ], material_markup='40', packaging_markup='20',
            quantity_options=[dict(quantity='10', material_moq='separate', packaging_moq='included')]), [], MATERIALS)
        tier = estimate['tiers'][0]
        self.assertNotIn('markup_override', tier['lines'][0])
        self.assertEqual([item['markup_override'] for item in tier['lines'][1:]], ['0', '50.5'])
        self.assertEqual([item['cost'] for item in tier['lines']], [1000, 1000, 100])
        self.assertEqual([item['balance_cost'] for item in tier['lines']], [0, 500, 50])
        self.assertEqual(tier['material_moq'], dict(state='separate', amount=550))
        self.assertEqual(tier['packaging_moq'], dict(state='included', amount=83))
        self.assertEqual((tier['before_vat'], tier['after_vat'], tier['balance_fee'], tier['total']),
                         (363, 399, 550, 4540))
        snapshot = dict(products=[estimate], labor_source='', terms='')
        self.assertIn('Cộng giá riêng 0%', cost_summary(snapshot))
        self.assertIn('Cộng giá riêng 50,5%', cost_summary(snapshot))
        self.assertNotIn('Cộng giá riêng', cost_summary(snapshot, internal=False))

    def test_line_markup_uses_the_group_percentage_limits(self):
        for value in ('-1', '501', 'lỗi'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Tỷ lệ cộng giá riêng.*NL-000001'):
                costing.product_quote(product([line(markup_override=value)]), [], MATERIALS)

    def test_whole_dong_costs_accept_vietnamese_thousands_separators(self):
        estimate = product([line(override_price='500.000', price_note='Báo giá nhà cung cấp')],
                           manual_labor='10.000', mold_fee='1.500.000', mold_note='Đã xác nhận',
                           additional_fees=[dict(kind='delivery', state='separate', amount='100.000')])
        request = dict(values={}, piece_unit='viên', package_unit='vỉ', net_per_sale='',
                       package_size=1, mold='fee')
        tier = costing.product_quote(estimate, [], MATERIALS, request)['tiers'][0]
        self.assertEqual(tier['lines'][0]['rate'], 500000)
        self.assertEqual(tier['rate'], 10000)
        self.assertEqual(tier['mold_fee'], 1500000)
        self.assertEqual(tier['additional_fees'][0]['amount'], 100000)
        self.assertEqual(tier['total'], 7210000)
        for invalid in ('1.00', '1.234,50', '10.000.000.000'):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'Chi phí gia công riêng'):
                costing.product_quote(product([], manual_labor=invalid), [], MATERIALS)

    def test_expected_stock_includes_confirmed_stock_and_excludes_customer_material(self):
        estimate = costing.product_quote(product([
            line(available='20.5'),
            line(material='2', supply='mixed', customer_quantity='3', available='2', moq='8'),
        ]), [], MATERIALS)
        snapshot = dict(products=[estimate], labor_source='', terms='')
        ingredient, packaging = estimate['tiers'][0]['lines']
        self.assertEqual((ingredient['purchase'], ingredient['balance']), ('0', '0'))
        self.assertEqual((packaging['company_used'], packaging['purchase'], packaging['balance']),
                         ('7', '8', '3'))

        rendered = cost_summary(snapshot)
        self.assertIn('Tồn dự kiến sau sản xuất 10,5 kg', rendered)
        self.assertIn('Tồn dự kiến sau sản xuất 3 hộp', rendered)
        self.assertNotIn('Tồn dự kiến sau sản xuất', cost_summary(snapshot, internal=False))

    def test_quantity_tiers_keep_separate_moq_decisions_and_provisional_amount(self):
        estimate = product([line(moq='20')], quantity_options=[
            dict(quantity='30', material_moq='separate'),
            dict(quantity='10', material_moq='pending'),
        ])
        first, second = costing.product_quote(estimate, [], MATERIALS)['tiers']
        self.assertEqual(first['material_moq'], dict(state='pending', amount=0))
        self.assertEqual(first['total'], 2200)
        self.assertEqual(second['material_moq'], dict(state='separate', amount=0))
        self.assertEqual(second['total'], 6600)

    def test_validates_indivisible_units_and_confirmed_customer_amount(self):
        with self.assertRaisesRegex(ValueError, 'số nguyên'):
            costing.product_quote(product([line(material='2', order_multiple='1,5')]), [], MATERIALS)
        with self.assertRaisesRegex(ValueError, 'khách'):
            costing.product_quote(product([line(supply='mixed')]), [], MATERIALS)

    def test_only_verified_or_explicitly_omitted_request_materials_can_be_submitted(self):
        request = dict(values=dict(material_requests=[
            dict(material_id='1', label='Nguyên liệu mẫu', supplier='mixed'),
            dict(material_id='', label='Tem đặt riêng', supplier='life-gift'),
        ]))
        estimate = product([], request_materials=[dict(line='2', decision='omit', reason='Khách đã bỏ tem')])
        with self.assertRaisesRegex(ValueError, 'Nguyên liệu mẫu'):
            costing.validate_request_materials(estimate, request)
        estimate['components'] = [line(request_line='1', supply='mixed', customer_quantity='2')]
        costing.validate_request_materials(estimate, request)
        estimate['components'][0]['material'] = '2'
        with self.assertRaisesRegex(ValueError, 'Nguyên liệu mẫu'):
            costing.validate_request_materials(estimate, request)

    def test_separate_services_add_once_to_each_alternative(self):
        proposed = product([], quantities='10 30', additional_fees=[
            dict(kind='testing', state='included'),
            dict(kind='design', state='pending'),
            dict(kind='delivery', state='separate', amount='500'),
        ])
        first, second = costing.product_quote(proposed, [], MATERIALS)['tiers']
        self.assertEqual(first['additional_fees'], [
            dict(label='Kiểm nghiệm', state='included', amount=None),
            dict(label='Thiết kế', state='pending', amount=None),
            dict(label='Vận chuyển', state='separate', amount=500),
        ])
        self.assertEqual((first['after_vat'], first['total'], second['total']), (110, 1600, 3800))
        proposed['additional_fees'][1]['amount'] = '700'
        with self.assertRaisesRegex(ValueError, 'báo riêng'):
            costing.product_quote(proposed, [], MATERIALS)

    def test_processing_only_includes_selected_services_but_never_materials_or_moq(self):
        from test_quote_manufacturing_pdf import render_with_text
        proposed = product([line(moq='500')], quote_mode='fee', quantities='10 20',
                           charge_moq=True, mold_fee='2000', additional_fees=[
                               dict(kind='sample', state='separate', amount='1.100'),
                               dict(kind='testing', state='allocate', amount='220'),
                               dict(kind='filing', state='included'),
                               dict(kind='design', state='pending'),
                               dict(kind='delivery', state='customer')])
        result = costing.product_quote(proposed, [], MATERIALS)
        for tier, unit_price, total in zip(result['tiers'], (120, 110), (2420, 3520)):
            self.assertEqual(tier['before_vat'], unit_price)
            self.assertEqual(tier['total'], total)
            self.assertEqual(costing.separate_charges(tier), 1100)
            self.assertEqual(tier['lines'], [])
            self.assertEqual((tier['balance_fee'], tier['mold_fee']), (0, 0))
            self.assertEqual(costing.tier_profit(result, tier)['revenue'], tier['quantity'] * 100)
        snapshot = dict(customer='Khách thử', address='', terms='', labor_source='', quote_mode='fee',
                        products=[result], letter_language='vi-en')
        costing.verify_estimate_amounts(snapshot)
        summary = cost_summary(snapshot)
        self.assertIn('Làm mẫu · Báo riêng · 1.100 đ gồm VAT', summary)
        self.assertNotIn('kiểm nghiệm, công bố, nghiên cứu', summary)
        _, pages = render_with_text(snapshot)
        text = ' '.join(pages)
        for phrase in ('Làm mẫu Tính riêng 1.100 đ', 'Kiểm nghiệm Đã phân bổ vào đơn giá 220 đ',
                       'Sampling Charged separately 1,100 VND', 'Testing Allocated to unit price 220 VND',
                       '2,420', '3,520', 'Hồ sơ / công bố Đã gồm', 'Thiết kế Chờ xác nhận'):
            self.assertIn(phrase, text)
        self.assertNotIn('packaging, testing, product registration', text)
        proposed['additional_fees'] = []
        plain = costing.product_quote(proposed, [], MATERIALS)['tiers'][0]
        self.assertNotIn('additional_fees', plain)
        self.assertEqual(plain['total'], 1100)

    def test_processing_only_does_not_drop_sales_service_requests(self):
        request = dict(values=dict(services=[dict(kind='testing', state='separate')]),
                       piece_unit='gói', package_unit='gói', package_size=1, net_per_sale='', net_unit='', mold='')
        proposed = product([], quote_mode='fee')
        with self.assertRaisesRegex(ValueError, 'Kiểm nghiệm'):
            costing.product_quote(proposed, [], {}, request)
        proposed['additional_fees'] = [dict(kind='testing', state='separate')]
        with self.assertRaisesRegex(ValueError, 'kiểm nghiệm'):
            costing.product_quote(proposed, [], {}, request)

    def test_request_services_have_no_price_and_require_a_khvt_decision(self):
        services = costing.requested_services([
            dict(kind='printing', state='included', amount='999'),
            dict(kind='sample', state='pending'),
            dict(kind='filing', state='pending'),
        ])
        self.assertEqual(services, [
            dict(kind='sample', state='pending'), dict(kind='filing', state='pending'),
            dict(kind='printing', state='included'),
        ])
        with self.assertRaisesRegex(ValueError, 'một lần'):
            costing.requested_services(services + services[:1])
        request = dict(values=dict(services=services), piece_unit='gói', package_unit='gói',
                       net_per_sale='', net_unit='', package_size=1, mold='')
        proposed = product([], quantities='10 30')
        with self.assertRaisesRegex(ValueError, 'Làm mẫu'):
            costing.product_quote(proposed, [], MATERIALS, request)
        proposed['additional_fees'] = [
            dict(kind='sample', state='separate'), dict(kind='filing', state='pending'),
            dict(kind='printing', state='included'),
        ]
        with self.assertRaisesRegex(ValueError, 'Phí làm mẫu'):
            costing.product_quote(proposed, [], MATERIALS, request)
        proposed['additional_fees'][0]['amount'] = '500'
        result = costing.product_quote(proposed, [], MATERIALS, request)
        self.assertEqual([tier['total'] for tier in result['tiers']], [1600, 3800])

        from test_quote_manufacturing_pdf import render_with_text
        pdf, pages = render_with_text(dict(customer='Khách mẫu', address='', products=[result], terms=''))
        self.assertTrue(pdf.startswith(b'%PDF'))
        details = ' '.join(pages)
        self.assertIn('Làm mẫu Tính riêng 500 đ', details)
        self.assertIn('Hồ sơ / công bố Chờ xác nhận', details)
        self.assertIn('In ấn Đã gồm', details)
        self.assertNotIn('999 đ', details)

    def test_rejects_an_unambiguous_labor_profile_for_another_form_or_package(self):
        proposed = product([], profile='0')
        request = dict(values=dict(kind='capsule', package='bottle'), piece_unit='viên', package_unit='lọ',
                       net_per_sale='', net_unit='', package_size=1, mold='')
        label = dict(form='Viên nén', pack='Đóng lọ', tiers=[[1, 105]])
        with self.assertRaisesRegex(ValueError, 'quy cách gia công'):
            costing.product_quote(proposed, [label], MATERIALS, request)
        label = dict(label, form='Viên nang cứng', pack='Ép vỉ')
        with self.assertRaisesRegex(ValueError, 'quy cách gia công'):
            costing.product_quote(proposed, [label], MATERIALS, request)
        label = dict(label, pack='Đóng lọ')
        costing.product_quote(proposed, [label], MATERIALS, request)


if __name__ == '__main__':
    unittest.main()
