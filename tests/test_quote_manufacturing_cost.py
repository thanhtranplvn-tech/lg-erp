import unittest

import quotation_costing as costing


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
