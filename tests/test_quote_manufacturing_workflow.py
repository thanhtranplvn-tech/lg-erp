import json
import re
import unittest
from urllib.request import Request, urlopen

from auth import add_user, login
from crm import add_customer
import test_quality_lots


class QuoteManufacturingWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, department, title, modules in (
            ('sales-other', 'sales', 'Nhân viên', 'crm,sales,tasks'),
            ('planner', 'planning', 'Nhân viên', 'purchasing,tasks'),
            ('finance', 'finance-hr', 'Kế toán', 'finance,tasks,quote_finance_review'),
            ('director', 'management', 'Tổng giám đốc', 'reports,tasks,quote_final_approval'),
        ):
            password = 'quote-workflow-fixture-only'
            add_user(fixture.db, name, password, profile=(name, department, title), modules=modules)
            fixture.tokens[name] = login(fixture.db, name, password)
        self.visit = fixture.request
        self.customer = str(add_customer(fixture.db, {'name': 'Khách hàng thử nghiệm', 'phone': '0900000000'}, actor='sales'))

    def test_draft_is_private_preserves_partial_data_and_submits_once(self):
        draft, page = self.visit('sales', '/quotations/new', action='save_draft', customer_id=self.customer,
                                 quotation_products='[{"name":"Bột mẫu","kind":"powder"}]',
                                 files=(('yeu-cau.txt', b'Attachment retained'),))
        self.assertRegex(draft, r'^/quotations/new\?draft=\d+$')
        draft_id = draft.split('=')[1]
        self.assertIn('Bột mẫu', page)
        self.assertIn('yeu-cau.txt', page)
        self.assertIn(draft, self.visit('sales', '/quotations')[1])
        self.assertNotIn(draft, self.visit('planner', '/quotations')[1])
        self.visit('sales-other', draft, expected=404)
        self.visit('sales-other', '/quotations/new', action='save_draft', draft_id=draft_id, draft_revision='1', expected=404)
        self.visit('sales', '/quotations/new', action='save_draft', draft_id=draft_id, draft_revision='0', expected=422)
        row = dict(name='Bột mẫu', kind='powder', package='sachet', sale='box', scope='full', net='18', per_box='20', lot='1000')
        fields = dict(action='send_request', draft_id=draft_id, draft_revision='1', customer_id=self.customer,
                      due='2099-06-01', quotation_products=json.dumps([row]))
        quote, page = self.visit('sales', '/quotations/new', **fields)
        self.assertIn('Chờ KHVT', page)
        self.assertIn('360 kg', page)
        self.assertIn('yeu-cau.txt', page)
        self.visit('sales', draft, expected=404)
        self.visit('sales', '/quotations/new', expected=404, **fields)
        self.assertNotEqual(quote, draft)

    def test_sales_proposal_reopens_pricing_and_only_delivers_approved_pdf(self):
        items = [dict(name='Bột mẫu', variant=variant, kind='powder', package=package, sale=sale,
                      scope='full', net='2,5', per_box='37', lot='1000', alternatives='3000')
                 for variant, package, sale in (('Hộp', 'sachet', 'box'), ('Hũ', 'jar', 'pack'))]
        path, _ = self.visit('sales', '/quotations/new', due='2099-06-01', customer_id=self.customer,
                             quotation_products=json.dumps(items))
        self.visit('planner', path, action='receive', revision='0')

        def submit(revision):
            products = [dict(intake_line=str(line), vat='8', profile='manual', manual_labor='100',
                             labor_note='Giá thử nghiệm', components=[]) for line in (1, 2)]
            options = dict(revision=str(revision), finance_reviewer='finance', lead_time='15 ngày',
                           calculation=json.dumps(dict(book='', products=products)))
            _, page = self.visit('planner', path + '/costing', action='preview', **options)
            digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', page)[1]
            self.visit('planner', path + '/costing', action='submit', estimate_digest=digest, **options)

        def pdf(actor, url):
            request = Request(f'http://127.0.0.1:{self.fixture.server.server_port}{url}',
                              headers={'Cookie': 'erp_session=' + self.fixture.tokens[actor]})
            with urlopen(request, timeout=10) as response:
                return response.read()

        submit(1)
        self.visit('finance', path, action='finance_approve', revision='2', signer='director')
        first = pdf('director', path + '/approval-pdf/1')
        self.visit('sales-other', path, action='sales_propose', revision='3', sales_price='200.000 đ', expected=403)
        self.visit('director', path, action='approve_final', revision='3', note='Đúng nội dung đã rà soát')
        self.assertEqual(first, pdf('sales', path + '/signed-files/1'))
        self.assertIn('Đúng nội dung đã rà soát', self.visit('director', path)[1])
        _, page = self.visit('sales', path, action='sales_propose', revision='4', sales_price='200.000 đ/hộp',
                             market_comparison='Đề xuất theo sản lượng mới')
        self.assertIn('Chờ KHVT', page)
        self.assertIn('Phiên bản 2', page)
        self.visit('sales', path + '/signed-files/1', expected=404)
        self.visit('sales', path + '/signed-files/2', expected=404)
        self.visit('planner', path, action='receive', revision='5')
        self.assertIn('200.000 đ/hộp', self.visit('planner', path + '/costing')[1])
        submit(6)
        self.visit('finance', path, action='finance_approve', revision='7', signer='director')
        revised = pdf('director', path + '/approval-pdf/2')
        self.assertNotEqual(first, revised)
        self.visit('director', path, action='return_final', revision='8', note='Kiểm tra lại điều kiện giao')
        self.visit('sales', path + '/signed-files/2', expected=404)
        submit(9)
        self.visit('finance', path, action='finance_approve', revision='10', signer='director')
        corrected = pdf('director', path + '/approval-pdf/3')
        self.assertNotEqual(revised, corrected)
        self.visit('director', path, action='approve_final', revision='11')
        self.assertEqual(corrected, pdf('sales', path + '/signed-files/3'))
        self.assertEqual(first, pdf('director', path + '/signed-files/1'))
        self.visit('sales', path, action='sent', revision='12', channel='Email')
        identity = path.rsplit('/', 1)[1]
        _, repeat = self.visit('sales', f'/quotations/new?source={identity}')
        self.assertIn('Bột mẫu', repeat)
        self.assertIn('Đặt lại', repeat)
        self.visit('sales-other', f'/quotations/new?source={identity}', expected=404)
