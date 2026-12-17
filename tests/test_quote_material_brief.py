import json
import re
import unittest
from html import unescape

from auth import add_user, login
from crm import add_customer
from purchase_budgets import material_code
import public_assets
import quote_intake
import quotation_briefs as briefs
import quotation_costing as costing
import test_quality_lots


class QuoteMaterialBriefTest(unittest.TestCase):
    def test_sales_material_requirements_reach_costing_and_revision_without_stock_or_prices(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        add_user(fixture.db, 'brief-planner', 'brief-fixture-password-only',
                 profile=('KHVT mẫu', 'planning', 'Nhân viên'), modules='purchasing,tasks')
        fixture.tokens['brief-planner'] = login(fixture.db, 'brief-planner', 'brief-fixture-password-only')
        material = fixture.material.rsplit('/', 1)[1]
        code = material_code(int(material), 'material')
        fixture.db.execute("INSERT INTO quotation_component_prices(material_id,price,actor) VALUES (?,987654321,'admin')", (material,))
        fixture.db.commit()
        request = fixture.request
        customer = add_customer(fixture.db, dict(name='Khách hàng phiếu nguyên liệu mẫu', phone='0900000000'), actor='sales')
        form = request('sales', f'/quotations/new?customer={customer}')[1]
        dates_script = public_assets.versioned('<script defer src="/erp-dates.js"></script>')
        self.assertIn(dates_script, form)
        self.assertIn('type="date" name="due"', form)
        for label in ('Nguồn công thức', 'Mã phiên bản / Tài liệu công thức', 'Quy cách bao bì cấp 1', 'Thêm dòng vật tư'):
            self.assertIn(label, form)
        self.assertNotIn(code, form)
        catalog_route = '/quotations/request-materials'
        catalog = json.loads(request('sales', catalog_route)[1])
        self.assertEqual(catalog[material]['code'], code)
        self.assertEqual(set(catalog[material]), {'label', 'name', 'code', 'kind', 'unit'})
        request('brief-planner', catalog_route, expected=403)
        product = dict(name='Bột nguyên liệu mẫu', kind='powder', package='sachet', sale='box',
                       net='18', per_box='20', lot='1000', scope='full', materials='mixed', packaging='mixed',
                       formula_source='customer', formula_ref='CT-DEMO V02', note='Vị vani mẫu đối chiếu',
                       registration='Nhãn cũ nhờ RA rà', bb1='Gói stick in riêng', bb2='Hộp 20 gói',
                       target_price='35.000 đ/hộp, giá mục tiêu từ khách', pending_evidence='Chờ bản vẽ có xác nhận',
                       material_requests=[
                           dict(label=code, kind='material',
                                supplier='customer', amount='20,5', unit='kg', expected_date='2099-06-21',
                                evidence='COA mẫu', requirement='Khách gửi để Kho kiểm tra'),
                           dict(label='Hộp giấy in riêng', kind='packaging', supplier='customer',
                                requirement='Chờ ra bản vẽ'),
                       ])
        fields = dict(due='2099-06-03', market_comparison='Căn cứ giá thử', intake_request_type='transfer',
                      intake_market='Việt Nam', intake_required_delivery='2099-07-29',
                      quotation_products=json.dumps([product], ensure_ascii=False))
        path, page = request('sales', '/quotations/new', customer_id=str(customer), **fields)
        for detail in ('CT-DEMO V02', 'Nhãn cũ nhờ RA rà', 'Gói stick in riêng', 'Hộp giấy in riêng',
                       '20,5 kg', 'COA mẫu', 'Chờ bản vẽ có xác nhận'):
            self.assertIn(detail, page)
        identity = int(path.rsplit('/', 1)[-1])
        stored = quote_intake.load(fixture.db, identity, 1)
        items = stored['products'][0]['values']['material_requests']
        self.assertEqual(items[0]['material_id'], material)
        self.assertEqual(items[0]['code'], code)
        self.assertEqual(items[0]['amount'], '20.5')
        self.assertEqual(items[1]['material_id'], '')
        waiting = request('brief-planner', path)[1]
        self.assertLess(waiting.index('>Tiếp nhận</button>'), waiting.index('Phiếu đầu vào Kinh doanh'))
        self.assertIn('Hạn báo giá</dt><dd><time datetime="2099-06-03">03/06/2099</time>', waiting)
        self.assertIn('<details class="quote-product-details"><summary>Công thức và quy cách bao bì · 2 dòng vật tư', waiting)
        self.assertIn('Giao vật tư 21/06/2099', waiting)
        request('brief-planner', path, action='receive', revision='0')
        planner = request('brief-planner', path + '/costing')[1]
        self.assertIn(dates_script, planner)
        line = planner.split('<template id="cost-line">', 1)[1].split('</template>', 1)[0]
        self.assertIn('data-pick-material>+ Thêm vật tư', line)
        self.assertIn('data-delete-material>Bỏ vật tư', line)
        self.assertIn('id="cost-confirm-materials" disabled', planner)
        self.assertIn('type="date" name="valid_until"', planner)
        self.assertIn('Lấy vật tư từ phiếu Kinh doanh', planner)
        payload = re.search(r'<textarea hidden id="cost-data">([^<]+)</textarea>', planner)[1]
        data = json.loads(unescape(payload))
        self.assertEqual(data['requested'][0]['values']['material_requests'], items)
        self.assertEqual(data['requested'][0]['material_pending'], [[], ['số lượng khách cấp', 'ngày giao dự kiến']])
        self.assertEqual(data['initial']['products'][0]['components'], [])
        request('brief-planner', path, action='clarify', revision='1', note='Bổ sung chứng từ')
        revision_view = request('sales', path)[1]
        self.assertIn('CT-DEMO V02', revision_view)
        request('sales', path, action='revise', revision='2', **fields)
        self.assertEqual(quote_intake.load(fixture.db, identity, 2), stored)

    def test_material_line_validation_and_no_invented_catalog_match(self):
        fields = dict(name='Bột mẫu', kind='powder', package='sachet', sale='box', net='18', per_box='20', lot='1000')
        bad = dict(label='Vật tư mẫu', kind='material', supplier='customer', amount='20')
        with self.assertRaisesRegex(ValueError, 'đơn vị'):
            quote_intake.read({'quotation_products': json.dumps([fields | {'material_requests': [bad]}])})
        row = bad | {'unit': 'kg', 'material_id': '999999999'}
        config = quote_intake.read({'quotation_products': json.dumps([fields | {'material_requests': [row]}])})['products'][0]
        self.assertEqual(config['values']['material_requests'][0]['label'], 'Vật tư mẫu')

    def test_customer_supply_reports_missing_facts_on_the_material_row(self):
        options = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box',
                       net='3', per_box='20', lot='3000', materials='life-gift', packaging='mixed',
                       supply_note='Khách cấp hộp giấy, sẽ gửi thông tin sau')
        product = quote_intake.read({'quotation_products': json.dumps([options])})['products'][0]
        self.assertIn('Dòng bao bì khách cấp', briefs.items_to_confirm(product['values'], 'new'))
        supplied = dict(label='Hộp giấy mẫu', kind='packaging', supplier='customer',
                        requirement='Khách sẽ gửi thông tin')
        packing = dict(label='Gói mẫu', kind='packaging', supplier='life-gift')
        product = quote_intake.read({'quotation_products': json.dumps([
            options | {'material_requests': [supplied, packing]},
        ])})['products'][0]
        customer_row, company_row = product['values']['material_requests']
        self.assertEqual(briefs.material_pending(customer_row), ['số lượng khách cấp', 'ngày giao dự kiến'])
        self.assertEqual(briefs.material_pending(customer_row | {'amount': '3000', 'unit': 'hộp'}),
                         ['ngày giao dự kiến'])
        self.assertEqual(briefs.material_pending(customer_row | {'amount': '3000', 'unit': 'hộp',
                                                                  'expected_date': '2099-06-21'}), [])
        self.assertEqual(briefs.material_pending(company_row), [])
        self.assertNotIn('Dòng bao bì khách cấp', briefs.items_to_confirm(product['values'], 'new'))

    def test_costing_counts_only_the_confirmed_customer_amount(self):
        row = dict(label='Nguyên liệu mẫu', kind='material', supplier='mixed', material_id='1',
                   amount='20', unit='kg', expected_date='2099-06-21')
        sales = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box',
                     net='3', per_box='20', lot='10', material_requests=[row])
        request = quote_intake.read({'quotation_products': json.dumps([sales])})['products'][0]
        pricing_row = dict(material='1', basis='pack', quantity='1', request_line='1', supply='mixed')
        pricing = dict(name='Cốm mẫu', specification='Hộp 20 gói', unit='hộp', pack_size='20', quantities='10',
                       vat='10', profile='manual', manual_labor='100', labor_note='Phí mẫu', components=[pricing_row])
        catalog = {'1': dict(code='NL-000001', kind='material', name='Nguyên liệu mẫu', unit='kg', price=100)}
        costing.validate_request_materials(pricing, request, catalog)
        with self.assertRaisesRegex(ValueError, 'số lượng khách xác nhận'):
            costing.product_quote(pricing, [], catalog, request)
        pricing_row['customer_quantity'] = '3'
        line = costing.product_quote(pricing, [], catalog, request)['tiers'][0]['lines'][0]
        self.assertEqual((line['customer_used'], line['company_used'], line['purchase'], line['cost']),
                         ('3', '7', '7', 700))
