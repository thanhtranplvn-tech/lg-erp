import json
import re
import sqlite3
import unittest
from decimal import Decimal
from urllib.request import Request, urlopen

from auth import add_user, login
from crm import add_customer
import quote_intake
import quotation_costing
from quotation_products import FORMS, PRESETS, ProductInputError, convert, initialize, presets, requested_quantities
import test_quality_lots


def samples():
    return [
        dict(name='Thạch mẫu', kind='jelly', package='sachet', sale='box', net='20', per_box='15',
             lot='500', scope='pack', materials='customer', packaging='life-gift',
             bulk_amount='150', bulk_unit='kg', bulk_date='2099-05-29'),
        dict(name='Nước mẫu', kind='water', package='sachet', sale='box', net='30', per_box='10',
             lot='1000', alternatives='3000', scope='full', materials='life-gift', packaging='life-gift'),
        dict(name='Viên nén mẫu', kind='tablet', package='blister', sale='box', shape='Oval', coating='film',
             per_pack='10', tablets_box='60', lot='1000', scope='full', materials='life-gift', packaging='mixed'),
    ]


class QuoteProductsTest(unittest.TestCase):
    def test_flat_saved_preset_replaces_existing_intermediate_layers(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        initialize(db)
        data = json.dumps(dict(kind='granules', package='sachet', sale='box', per_box='15'))
        db.execute('INSERT INTO quotation_packaging_presets(id,label,data,actor) VALUES (1,?,?,?)',
                   ('Hộp mẫu 15 gói', data, 'tester'))
        preset = presets(db)['saved-1']
        self.assertEqual(preset['packaging_layers'], [])
        self.assertEqual(preset['direct_per_layer'], '')
        self.assertEqual(preset['per_box'], '15')

    def test_nested_packaging_keeps_individual_counts_and_totals_per_quantity(self):
        product = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', net='3',
                       lot='3000', alternatives='5000', direct_per_layer='10',
                       packaging_layers=[{'name': 'túi', 'per_parent': '2'}])
        result = convert(product)
        self.assertEqual(result['packaging_layers'], [{'name': 'túi', 'per_parent': 2, 'per_sale': 2}])
        self.assertEqual(result['values']['per_box'], '20')
        self.assertEqual(result['package_size'], 20)
        self.assertEqual(result['net_per_sale'], '0.06')
        self.assertIn('Hộp × 2 túi × 10 gói', result['specification'])
        self.assertEqual([(amount * result['packaging_layers'][0]['per_sale'], amount * result['package_size'],
                           amount * Decimal(result['net_per_sale'])) for amount in result['quantities']],
                         [(6000, 60000, Decimal('180')), (10000, 100000, Decimal('300'))])
        self.assertEqual(convert(result['values']), result)

    def test_nested_blisters_and_layer_validation(self):
        product = dict(samples()[2], direct_per_layer='2', packaging_layers=[
            {'name': 'túi', 'per_parent': '2'}, {'name': 'khay', 'per_parent': '3'},
        ])
        result = convert(product)
        self.assertEqual([layer['per_sale'] for layer in result['packaging_layers']], [2, 6])
        self.assertEqual((result['package_size'], result['pack_size']), (12, 120))
        self.assertEqual((result['values']['blisters_box'], result['values']['tablets_box']), ('12', '120'))
        for changes, field in [
            ({'sale': 'pack'}, 'sale'),
            ({'direct_per_layer': '0'}, 'direct_per_layer'),
            ({'direct_per_layer': '1000000'}, 'direct_per_layer'),
            ({'packaging_layers': [{'name': '', 'per_parent': '2'}]}, 'packaging_layers.1.name'),
            ({'packaging_layers': [{'name': 'khay', 'per_parent': '0'}]}, 'packaging_layers.1.per_parent'),
            ({'packaging_layers': product['packaging_layers'] * 2}, 'packaging_layers'),
        ]:
            with self.subTest(changes=changes), self.assertRaises(ProductInputError) as error:
                quote_intake.read({'quotation_products': json.dumps([product | changes])})
            self.assertEqual(error.exception.field, field)

    def test_lot_is_counted_once_and_measure_accepts_its_printed_unit(self):
        product = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', net='3g',
                       per_box='20', lot='3.000', alternatives='3.000 5000 5.000 7.000')
        result = convert(product)
        self.assertEqual(result['quantities'], [3000, 5000, 7000])
        self.assertEqual(result['values']['alternatives'], '5000 7000')
        self.assertEqual(result['net_per_sale'], '0.06')
        for value, expected in [('3 gr', '0.06'), ('3,5 g', '0.07')]:
            self.assertEqual(convert(dict(product, net=value))['net_per_sale'], expected)
        with self.assertRaisesRegex(ValueError, 'Định lượng'):
            convert(dict(product, net='3 ml'))
        with self.assertRaisesRegex(ValueError, '7 mức.*tối đa 6'):
            convert(dict(product, alternatives='1000 2000 3000 4000 5000 6000 7000'))
        with self.assertRaisesRegex(ValueError, 'Mức số lượng báo thêm'):
            convert(dict(product, alternatives='3,5'))

    def test_quantity_examples_accept_list_separators_and_the_selling_unit(self):
        product = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', net='3 g',
                       per_box='20', lot='3.000')
        for alternatives in ('5.000 7.000 Hộp', '5.000, 7.000', '5.000,7.000',
                             '3.000 Hộp; 5.000 HỘP,7.000hộp', '5000\n7000'):
            with self.subTest(alternatives=alternatives):
                result = convert(dict(product, alternatives=alternatives))
                self.assertEqual(result['quantities'], [3000, 5000, 7000])
                self.assertEqual(result['values']['alternatives'], '5000 7000')
        self.assertEqual(convert(product)['quantities'], [3000])
        self.assertEqual(requested_quantities('3.000', '500010', '10'), [3000, 500010])
        for alternatives in ('3,5', '5.000 gói', '5000-7000', '0', '1.000.000.001'):
            with self.subTest(alternatives=alternatives), self.assertRaisesRegex(ValueError, 'Mức số lượng báo thêm'):
                convert(dict(product, alternatives=alternatives))

    def test_factory_presets_cover_each_dosage_form(self):
        self.assertEqual({preset['kind'] for preset in PRESETS.values()}, set(FORMS))
        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                self.assertLessEqual(preset.keys(), {'label', 'kind', 'package'})
                chosen = dict(name='Sản phẩm mẫu', lot='1000', sale='box', scope='full',
                              net='2,5', per_box='37', capsule='00', shape='Tròn', coating='plain',
                              per_pack='10', tablets_box='30', strip='5')
                model = convert(chosen | preset)
                self.assertEqual(model['quantities'], [1000])
                self.assertEqual(model['values']['scope'], 'full')
                if preset['kind'] in ('jelly', 'granules', 'powder'):
                    self.assertEqual((model['package_size'], model['net_per_sale']), (37, '0.0925'))
                if preset['package'] == 'blister':
                    self.assertEqual(model['mold'], 'verify' if preset['kind'] == 'capsule' else 'fee')

    def test_custom_capsule_blister_uses_entered_quantity_and_mold_fee(self):
        data = dict(name='Nang mẫu', kind='capsule', package='blister', sale='box', capsule='00',
                    strip='custom', per_pack='12', tablets_box='24', lot='500')
        result = convert(data)
        self.assertEqual((result['package_size'], result['pack_size'], result['mold']), (2, 24, 'fee'))
        blister = convert(dict(data, sale='pack'))
        self.assertEqual((blister['unit'], blister['package_size'], blister['pack_size']), ('vỉ', 1, 12))
        with self.assertRaisesRegex(ValueError, 'chia hết'):
            convert(dict(data, tablets_box='25'))

    def test_packaging_units_and_mold_rules(self):
        products = samples()
        intake = quote_intake.read(dict(quotation_products=json.dumps(products)))
        self.assertEqual([(x['unit'], x['package_size'], x['pack_size'], x['net_per_sale'], x['net_unit'])
                          for x in intake['products']], [
            ('hộp', 15, 15, '0.3', 'kg'), ('hộp', 10, 10, '0.3', 'lít'), ('hộp', 6, 60, '', ''),
        ])
        self.assertEqual(intake['products'][1]['quantities'], [1000, 3000])
        self.assertEqual(intake['products'][2]['mold'], 'fee')
        with self.assertRaisesRegex(ValueError, 'đóng gói'):
            quote_intake.read(dict(quotation_products=json.dumps([dict(products[0], package='bar')])))
        capsule = dict(products[2], kind='capsule', capsule='00', strip='10', tablets_box='25')
        with self.assertRaisesRegex(ValueError, 'chia hết'):
            quote_intake.read(dict(quotation_products=json.dumps([capsule])))
        config = quote_intake.read(dict(quotation_products=json.dumps([dict(capsule, strip='5')])))['products'][0]
        self.assertEqual((config['values']['capsule'], config['package_size'], config['mold']), ('00', 5, 'verify'))
        tea = dict(products[0], kind='tea', package='filter', net='2', per_box='20', extras=['thread', 'wrapper'])
        result = quote_intake.read(dict(quotation_products=json.dumps([tea])))['products'][0]
        self.assertEqual((result['net_per_sale'], result['values']['extras']), ('0.04', ['thread', 'wrapper']))

    def test_one_customer_multiple_products_across_revision_and_pdf(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, title, modules in (
            ('planner-products', 'planning', 'Nhân viên KHVT', 'purchasing,tasks'),
            ('accountant-products', 'finance-hr', 'Kế toán', 'finance,tasks,quote_finance_review'),
            ('director-products', 'management', 'Tổng Giám đốc', 'reports,tasks,quote_final_approval'),
        ):
            add_user(fixture.db, name, 'quotes-products-fixture-only', profile=(name, team, title), modules=modules)
            fixture.tokens[name] = login(fixture.db, name, 'quotes-products-fixture-only')
        visit = fixture.request
        customer = add_customer(fixture.db, dict(name='Khách mua nhiều sản phẩm mẫu', phone='0900000000'), actor='sales')
        fields = dict(quotation_products=json.dumps(samples()), due='2099-05-15',
                      market_comparison='Căn cứ giá thử', intake_required_delivery='2099-06-15')
        path, page = visit('sales', '/quotations/new', customer_id=str(customer), **fields,
                           files=(('yeu-cau.txt', b'Du lieu mau'), ('quy-cach.txt', b'Mau')))
        for title in ('Thạch mẫu', 'Nước mẫu', 'Viên nén mẫu'):
            self.assertIn(title, page)
        self.assertIn('300 lít', page)
        matching = visit('admin', '/quotations?q=vien+nen')[1]
        self.assertIn(f'href="{path}"', matching)
        no_match = visit('admin', '/quotations?q=khong-co-san-pham')[1]
        self.assertNotIn(f'href="{path}"', no_match)
        visit('planner-products', path, action='receive', revision='0')
        visit('planner-products', path, action='clarify', revision='1', note='Cập nhật số lượng thạch')
        revised = samples()
        revised[0]['lot'] = '600'
        path, page = visit('sales', path, action='revise', revision='2',
                           **(fields | {'quotation_products': json.dumps(revised)}))
        self.assertIn('9.000', page)
        visit('planner-products', path, action='receive', revision='3')
        self.assertIn('quy-cach.txt', visit('planner-products', path)[1])
        visit('planner-products', path, action='return', revision='4', finance_reviewer='accountant-products',
              prices='Dựa theo tệp cũ', valid_until='2099-05-30', lead_time='15 ngày', expected=422)
        pricing_page = visit('planner-products', path + '/costing')[1]
        self.assertIn('Viên nén mẫu', pricing_page)
        self.assertIn('&quot;quantity&quot;: &quot;3000&quot;', pricing_page)
        def pricing(line, **values):
            return dict(intake_line=str(line), vat='0', profile='manual', manual_labor='100',
                        labor_note='Chi phí thử', labor_margin='0', components=[], **values)
        payload = dict(book='', products=[
            pricing(1), pricing(2, labor_basis='net'),
            pricing(3, labor_basis='package', mold_fee='2000000', mold_note='Chuẩn bị khuôn 7 ngày'),
        ])
        options = dict(revision='4', lead_time='15 ngày', finance_reviewer='accountant-products')
        error = visit('planner-products', path + '/costing', action='preview', expected=422,
                      calculation=json.dumps(dict(payload, products=payload['products'][:1])), **options)[1]
        self.assertIn('đủ các dòng', error)
        page = visit('planner-products', path + '/costing', action='preview', calculation=json.dumps(payload), **options)[1]
        self.assertIn('Phí khuôn', page)
        digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', page)[1]
        visit('planner-products', path + '/costing', action='submit', estimate_digest=digest,
              calculation=json.dumps(payload), **options)
        identity = int(path.rsplit('/', 1)[1])
        snapshot = quotation_costing.get_estimate(fixture.db, identity, 2)
        self.assertEqual([p['name'] for p in snapshot['products']], ['Thạch mẫu', 'Nước mẫu', 'Viên nén mẫu'])
        self.assertEqual([t['labor_cost'] for t in snapshot['products'][1]['tiers']], [30000, 90000])
        tier = snapshot['products'][2]['tiers'][0]
        self.assertEqual((tier['labor_cost'], tier['mold_fee'], tier['total']), (600000, 2000000, 2600000))
        visit('accountant-products', path, action='finance_approve', revision='5', signer='director-products')
        preset = dict(action='packaging_preset', source=f'{identity}/2/3', label='Viên nén · hộp 60 viên')
        visit('admin', '/quotations/cost-library', expected=422, **preset)
        pdf_path = path + '/approval-pdf/2'
        visit('sales', pdf_path, expected=404)
        visit('director-products', path, action='approve_final', revision='6')
        request = Request(f'http://127.0.0.1:{fixture.server.server_port}{path}/signed-files/2',
                          headers={'Cookie': 'erp_session=' + fixture.tokens['sales']})
        with urlopen(request, timeout=10) as response:
            self.assertTrue(response.read().startswith(b'%PDF-'))
        visit('admin', '/quotations/cost-library', **preset)
        form = visit('sales', '/quotations/new')[1]
        self.assertIn('Viên nén · hộp 60 viên', form)
        self.assertIn('<optgroup label="Mẫu từ báo giá đã duyệt">', form)
