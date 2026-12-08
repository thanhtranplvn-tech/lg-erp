import json
import re
import unittest
from html import unescape

from auth import add_user, login
from crm import add_customer
from purchase_budgets import material_code
import quote_intake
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
        self.assertIn('<script defer src="/erp-dates.js"></script>', form)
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
                       net='18', per_box='20', lot='1000', scope='full', materials='mixed', packaging='life-gift',
                       formula_source='customer', formula_ref='CT-DEMO V02', note='Vị vani mẫu đối chiếu',
                       registration='Nhãn cũ nhờ RA rà', bb1='Gói stick in riêng', bb2='Hộp 20 gói',
                       target_price='35.000 đ/hộp, giá mục tiêu từ khách', pending_evidence='Chờ bản vẽ có xác nhận',
                       material_requests=[
                           dict(label=code, kind='material',
                                supplier='customer', amount='20,5', unit='kg', expected_date='2099-06-21',
                                evidence='COA mẫu', requirement='Khách gửi để Kho kiểm tra'),
                           dict(label='Hộp giấy in riêng', kind='packaging', supplier='life-gift',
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
        self.assertIn('<script defer src="/erp-dates.js"></script>', planner)
        self.assertIn('type="date" name="valid_until"', planner)
        self.assertIn('Lấy vật tư từ phiếu Kinh doanh', planner)
        payload = re.search(r'<textarea hidden id="cost-data">([^<]+)</textarea>', planner)[1]
        data = json.loads(unescape(payload))
        self.assertEqual(data['requested'][0]['values']['material_requests'], items)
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
