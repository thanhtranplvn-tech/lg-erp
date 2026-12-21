import json
import re
import unittest
from urllib.request import Request, urlopen

import quote_intake
from auth import add_user, login
from crm import add_customer
from products import today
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

    def test_ready_made_file_follows_finance_review_and_signing(self):
        product = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', scope='full',
                       net='3', per_box='20', lot='3000', alternatives='5000')
        path, _ = self.visit('sales', '/quotations/new', customer_id=self.customer, due='2099-06-01',
                             quotation_products=json.dumps([product]), files=(('quy-cach.txt', b'Specification'),))
        identity = int(path.rsplit('/', 1)[1])
        original = quote_intake.load(self.fixture.db, identity, 1)
        _, page = self.visit('planner', path, action='receive', revision='0')
        self.assertIn(path + '/costing', page)
        submit = dict(action='return', revision='1', finance_reviewer='finance')
        draft_file = (('bao-gia.csv', b'Quantity,Price\n3000,5000'),)
        self.visit('planner', path, expected=422, **submit)
        self.visit('sales', path, expected=403, files=draft_file, **submit)
        self.visit('planner', path, files=draft_file, **submit)
        self.assertIn('Gửi báo giá có sẵn', page)
        draft = path + '/finance-draft/1'
        self.assertIn(draft + '?preview=1', self.visit('finance', path)[1])
        self.assertIn('5000', self.visit('finance', draft + '?preview=1')[1])
        self.visit('sales', draft, expected=404)
        self.visit('finance', path, action='finance_return', revision='2', note='Sửa đơn giá')
        updated = (('bao-gia-v2.csv', b'Quantity,Price\n3000,5200'),)
        self.visit('planner', path, files=updated, **dict(submit, revision='3'))
        self.assertEqual(quote_intake.load(self.fixture.db, identity, 2), original)
        self.assertEqual(self.visit('planner', path + '/files/2')[1], 'Specification')
        self.assertEqual(self.visit('finance', draft)[1], draft_file[0][1].decode())
        self.visit('finance', path, action='finance_approve', revision='4', signer='director')
        result = path + '/result-files/2'
        signed = path + '/signed-files/2'
        self.assertIn(result + '?preview=1', self.visit('director', path)[1])
        self.assertIn('5200', self.visit('director', result + '?preview=1')[1])
        self.visit('sales', result, expected=404)
        self.visit('sales', signed, expected=404)
        self.visit('director', path, action='approve_final', revision='5', expected=422)
        signed_file = (('bao-gia-da-ky.pdf', b'%PDF-1.4\nApproved version'),)
        self.visit('director', path, action='approve_final', revision='5', files=signed_file)
        sales_page = self.visit('sales', path)[1]
        self.assertIn(signed + '?viewer=1', sales_page)
        self.assertIn(f'href="{signed}" download', sales_page)
        self.assertEqual(self.visit('sales', signed)[1], signed_file[0][1].decode())
        self.visit('sales-other', signed, expected=404)
        self.assertIn('Đã gửi khách', self.visit('sales', path, action='sent', revision='6')[1])

    def test_auto_draft_receipt_ownership_and_conflict(self):
        path = '/quotations/new'
        fields = dict(action='autosave', quotation_products='[{"name":"Bột mẫu"}]', manage_attachments='1')
        response = json.loads(self.visit('sales', path, **fields, files=(('CT.txt', b'content'),))[1])
        self.assertIn('CT.txt', response['files'])
        fields.update(draft_id=response['id'], draft_revision=response['revision'])
        self.visit('sales-other', path, expected=422, **fields)
        updated = json.loads(self.visit('sales', path, **fields)[1])
        self.assertEqual(updated['revision'], '2')
        self.assertIn('CT.txt', updated['files'])
        self.visit('sales', path, expected=422, **fields)
        self.assertIn('Bột mẫu', self.visit('sales', path + '?draft=' + response['id'])[1])

    def test_draft_is_private_preserves_partial_data_and_submits_once(self):
        products = '[{"name":"Bột mẫu","kind":"powder"}]'
        draft, page = self.visit('sales', '/quotations/new', action='save_draft', customer_id=self.customer,
                                 quotation_products=products,
                                 files=(('chon-nham.txt', b'Wrong draft file'), ('quy-cach.txt', b'Attachment retained')))
        self.assertRegex(draft, r'^/quotations/new\?draft=\d+$')
        draft_id = draft.split('=')[1]
        self.assertIn('Bột mẫu', page)
        self.assertIn('chon-nham.txt', page)
        self.assertIn('quy-cach.txt', page)
        self.assertIn(draft, self.visit('sales', '/quotations')[1])
        self.assertNotIn(draft, self.visit('planner', '/quotations')[1])
        self.visit('sales-other', draft, expected=404)
        edit = dict(action='save_draft', draft_id=draft_id, draft_revision='1', customer_id=self.customer,
                    quotation_products=products, manage_attachments='1')
        self.visit('sales-other', '/quotations/new', expected=404, remove_attachment_1='1', **edit)
        self.visit('sales', '/quotations/new', expected=422, remove_attachment_1='1', **(edit | {'draft_revision': '0'}))
        _, error = self.visit('sales', '/quotations/new', expected=422, **edit,
                              files=tuple((f'mau-{number}.txt', b'Fixture') for number in range(4)))
        self.assertIn('data-quote-invalid-field="attachment"', error)
        _, page = self.visit('sales', '/quotations/new', remove_attachment_1='1', **edit,
                             files=(('yeu-cau-moi.txt', b'Correct draft file'),))
        self.assertNotIn('chon-nham.txt', page)
        self.assertIn('quy-cach.txt', page)
        self.assertIn('yeu-cau-moi.txt', page)
        draft_file = f'/quotations/drafts/{draft_id}/files'
        self.assertEqual(self.visit('sales', draft_file + '/1')[1], 'Attachment retained')
        self.assertEqual(self.visit('sales', draft_file + '/2')[1], 'Correct draft file')
        row = dict(name='Bột mẫu', kind='powder', package='sachet', sale='box', scope='full', net='18', per_box='20', lot='1000')
        fields = dict(action='send_request', draft_id=draft_id, draft_revision='2', customer_id=self.customer,
                      due='2099-06-01', quotation_products=json.dumps([row]))
        self.visit('sales', '/quotations/new', expected=422, **(fields | {'customer_id': ''}))
        self.assertEqual(self.visit('sales', draft_file + '/1')[1], 'Attachment retained')
        quote, page = self.visit('sales', '/quotations/new', **fields)
        self.assertIn('Chờ KHVT', page)
        self.assertIn('360 kg', page)
        self.assertIn('quy-cach.txt', page)
        self.assertIn('yeu-cau-moi.txt', page)
        sent = quote + '?already_sent=1'
        for path, replay in ((draft, {}), ('/quotations/new', fields)):
            loaded, page = self.visit('sales', path, **replay)
            self.assertEqual(loaded, sent)
            self.assertIn('đã được gửi', page)
            self.assertIn('quy-cach.txt', page)
        self.visit('sales-other', draft, expected=404)
        self.visit('sales-other', '/quotations/new', expected=404, **fields)
        _, stale = self.visit('sales', '/quotations/new', expected=422, **(fields | {'draft_revision': '1'}))
        self.assertIn('đã được gửi', stale)
        self.assertNotIn(draft, self.visit('sales', '/quotations')[1])
        self.assertIn('Chờ KHVT', self.visit('planner', quote)[1])
        self.assertEqual(self.fixture.db.execute('SELECT COUNT(*) FROM quotations').fetchone()[0], 1)
        self.assertNotEqual(quote, draft)

    def test_sends_quoted_quantities_and_replaces_only_the_marked_file_in_revision(self):
        product = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', scope='full',
                       net='3g', per_box='20', lot='3000', alternatives='3.000 Hộp; 5.000 Hộp')
        fields = dict(action='send_request', customer_id=self.customer, due='2099-06-01',
                      quotation_products=json.dumps([product]))
        too_many = product | {'net': '3', 'alternatives': '4000 5000 6000 7000 8000 9000'}
        _, error = self.visit('sales', '/quotations/new', expected=422,
                              **(fields | {'quotation_products': json.dumps([too_many])}))
        self.assertIn('Sản phẩm 1', error)
        self.assertIn('tối đa 6 mức', error)
        self.assertIn('data-quote-invalid-product="1"', error)
        self.assertIn('data-quote-invalid-field="alternatives"', error)
        wrong_unit = product | {'net': '3 ml'}
        _, error = self.visit('sales', '/quotations/new', expected=422,
                              **(fields | {'quotation_products': json.dumps([product, wrong_unit])}))
        self.assertIn('data-quote-invalid-product="2"', error)
        self.assertIn('data-quote-invalid-field="net"', error)
        self.assertIn('3 ml', error)
        _, error = self.visit('sales', '/quotations/new', expected=422, **(fields | {'customer_id': ''}))
        self.assertIn('data-quote-invalid-field="customer_id"', error)
        path, page = self.visit('sales', '/quotations/new', **fields,
                                files=(('nham.txt', b'Original version'), ('giu.txt', b'Common version')))
        self.assertIn('Chờ KHVT', page)
        self.assertIn('180 kg', page)
        identity = int(path.rsplit('/', 1)[1])
        intake = quote_intake.load(self.fixture.db, identity, 1)
        self.assertEqual(intake['products'][0]['quantities'], [3000, 5000])
        self.assertIn('Cốm mẫu', self.visit('planner', path)[1])
        self.visit('planner', path, action='receive', revision='0')
        self.visit('planner', path, action='clarify', revision='1', note='Thay tệp nhầm')
        revise = dict(fields, action='revise', revision='2', manage_attachments='1', remove_attachment_1='1')
        self.visit('sales-other', path, expected=403, **revise)
        _, page = self.visit('sales', path, **revise, files=(('cap-nhat.txt', b'New version'),))
        self.assertIn('Phiên bản 2', page)
        self.assertIn('Chờ KHVT', page)
        self.assertEqual(self.visit('planner', path + '/files/1')[1], 'Original version')
        self.assertEqual(self.visit('planner', path + '/files/1/2')[1], 'Common version')
        self.assertEqual(self.visit('planner', path + '/files/2')[1], 'Common version')
        self.assertEqual(self.visit('planner', path + '/files/2/2')[1], 'New version')

    def test_customer_formula_link_survives_draft_and_shared_product_submission(self):
        row = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', scope='full',
                   net='3', per_box='20', lot='3000', formula_source='customer', formula_file='Công thức khách.pdf')
        fields = dict(customer_id=self.customer, due='2099-06-01', intake_mode='structured',
                      quotation_products=json.dumps([row, row | {'name': 'Cốm vị cam'}], ensure_ascii=False))
        data = b'%PDF-1.4\n' + b'Customer formula' * 100
        draft, page = self.visit('sales', '/quotations/new', action='save_draft', **fields,
                                 files=((row['formula_file'], data),))
        self.assertIn('data-quote-file="Công thức khách.pdf"', page)
        self.assertEqual(page.count('data-document-add'), 4)
        self.assertIn('Chọn từ máy', page)
        self.assertEqual(page.count('name="attachment"'), 1)
        self.visit('sales-other', f"/quotations/drafts/{draft.split('=')[1]}/files/1", expected=404)
        path, _ = self.visit('sales', '/quotations/new', action='send_request', draft_id=draft.split('=')[1],
                             draft_revision='1', manage_attachments='1', **fields)
        intake = quote_intake.load(self.fixture.db, int(path.split('/')[-1]), 1)
        self.assertEqual([p['document_ordinals'] for p in intake['products']], [{'formula_file': 1}] * 2)
        self.assertEqual(self.visit('planner', path + '/files/1')[1], data.decode())
        self.visit('qc-staff', path + '/files/1', expected=403)
        self.visit('sales-other', path + '/files/1', expected=404)

    def test_quote_confidential_details_follow_current_assignment_across_revisions(self):
        row = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', scope='full',
                   net='3', per_box='20', lot='3000', formula_source='customer', formula_ref='CT-RIENG',
                   formula_file='cong-thuc.txt', bb1_file='cong-thuc.txt')
        fields = dict(customer_id=self.customer, due='2099-06-01', quotation_products=json.dumps([row]),
                      market_comparison='Ghi chú riêng')
        files = (('khach-gui.txt', b'Unclassified formula'), ('cong-thuc.txt', b'Formula content'))
        path, _ = self.visit('sales', '/quotations/new', **fields, files=files)
        self.visit('planner', path, action='receive', revision='0')
        self.visit('planner', path, action='clarify', revision='1', note='Trao đổi riêng')
        self.visit('sales', path, action='revise', revision='2', manage_attachments='1', **fields)
        restricted = self.visit('sales-other', path)[1]
        self.assertIn('Chờ KHVT', restricted)
        self.assertIn('Chỉ xem tiến độ', restricted)
        for value in ('CT-RIENG', 'Ghi chú riêng', 'Trao đổi riêng', 'cong-thuc.txt', 'khach-gui.txt',
                      path + '/files/', 'quotation_products', 'Phiên bản trước'):
            self.assertNotIn(value, restricted)
        for version in (1, 2):
            base = f'{path}/files/{version}'
            for suffix in ('', '/2', '/2?preview=1', '/2?preview=inline', '/2?viewer=1'):
                self.visit('sales-other', base + suffix, expected=404)
            for actor in ('sales', 'planner', 'admin', 'director'):
                self.assertEqual(self.visit(actor, base + '/2')[1], 'Formula content')
        self.visit('sales-other', path, action='revise', revision='3', **fields, expected=403)
        db = self.fixture.db
        with db:
            db.execute("UPDATE customers SET owner='sales-other' WHERE id=?", (self.customer,))
        self.assertIn('CT-RIENG', self.visit('sales-other', path)[1])
        self.assertEqual(self.visit('sales-other', path + '/files/2/2')[1], 'Formula content')
        with db:
            db.execute("UPDATE customers SET owner='sales' WHERE id=?", (self.customer,))
        self.visit('sales-other', path + '/files/2/2', expected=404)
        self.visit('planner', path, action='receive', revision='3')
        self.visit('planner', path, action='return', revision='4', result_recipient='sales-other',
                   finance_reviewer='finance', files=(('ket-qua.txt', b'Review'),))
        self.assertEqual(self.visit('finance', path + '/files/2/2')[1], 'Formula content')
        self.visit('finance', path + '/files/1/2', expected=404)
        self.visit('finance', path, action='finance_approve', signer='director', revision='5')
        self.assertEqual(self.visit('sales-other', path + '/files/2/2')[1], 'Formula content')
        self.visit('admin', path, action='sales_reassign', revision='6', result_recipient='sales', note='Đổi người nhận')
        self.visit('sales-other', path + '/files/2/2', expected=404)
        self.assertNotIn('CT-RIENG', self.visit('sales-other', path)[1])

    def test_quote_keeps_each_packaging_tier_and_links_files_to_its_version(self):
        row = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', scope='full', net='3',
                   packaging_layers=[{'name': 'túi trung gian', 'per_parent': '2'}], direct_per_layer='10',
                   lot='3000', alternatives='5000', formula_ref='CT-MAU V1', formula_file='cong-thuc-v1.txt',
                   bb1='Màng gói V1', bb1_file='ban-ve-v1.txt')
        fields = dict(customer_id=self.customer, due='2099-06-01', quotation_products=json.dumps([row]))
        _, error = self.visit('sales', '/quotations/new', expected=422, **fields)
        self.assertIn('data-quote-invalid-field="formula_file"', error)
        path, _ = self.visit('sales', '/quotations/new', **fields,
                             files=(('ban-ve-v1.txt', b'Label v1'), ('cong-thuc-v1.txt', b'Formula v1')))
        page = self.visit('planner', path)[1]
        for value in ('6.000 túi trung gian', '60.000 gói', '180 kg',
                      '10.000 túi trung gian', '100.000 gói', '300 kg', f'{path}/files/1/2?preview=1'):
            self.assertIn(value, page)
        identity = int(path.rsplit('/', 1)[1])
        entry = quote_intake.load(self.fixture.db, identity, 1)['products'][0]
        self.assertEqual(entry['document_ordinals'], {'formula_file': 2, 'bb1_file': 1})
        self.visit('planner', path, action='receive', revision='0')
        _, form = self.visit('planner', path + '/costing')
        self.assertIn(f'{path}/files/1/2?preview=1', form)
        self.assertIn(f'{path}/files/1?preview=1', form)
        self.assertIn('data-quantity-readout', form)
        self.assertIn('&quot;3000&quot;: &quot;6.000 túi trung gian · 60.000 gói · 180 kg tịnh&quot;', form)
        self.assertIn('&quot;5000&quot;: &quot;10.000 túi trung gian · 100.000 gói · 300 kg tịnh&quot;', form)
        self.visit('planner', path, action='clarify', revision='1', note='Cập nhật bản vẽ')
        revised = fields | dict(action='revise', revision='2', manage_attachments='1', remove_attachment_1='1',
                                quotation_products=json.dumps([row | {'bb1_file': 'ban-ve-v2.txt'}]))
        self.visit('sales', path, **revised, files=(('ban-ve-v2.txt', b'Label v2'),))
        new_entry = quote_intake.load(self.fixture.db, identity, 2)['products'][0]
        self.assertEqual(new_entry['document_ordinals'], {'formula_file': 1, 'bb1_file': 2})
        self.assertEqual(self.visit('planner', path + '/files/1')[1], 'Label v1')
        self.assertEqual(self.visit('planner', path + '/files/2/2')[1], 'Label v2')

    def test_packaging_and_moq_flow_from_sales_to_approved_customer_pdf(self):
        bottle, _ = self.visit('warehouse', '/purchase-materials/new', name='Lọ viên nang mẫu',
                               catalog_group='primary', unit='lọ', pack='Thùng', price='5.000')
        bottle_id = bottle.rsplit('/', 1)[1]
        ingredient_id = self.fixture.material.rsplit('/', 1)[1]
        granules = dict(name='Cốm mẫu', kind='granules', package='sachet', sale='box', net='3',
                        lot='3000', alternatives='5000', direct_per_layer='10',
                        packaging_layers=[dict(name='túi trung gian', per_parent='2')],
                        formula_file='dinh-muc-com.txt')
        capsules = dict(name='Viên nang mẫu', kind='capsule', package='bottle', sale='box', capsule='0',
                        per_pack='30', per_box='2', pill_mg='500', lot='1000', alternatives='2000',
                        packaging='mixed', bb1_file='quy-cach-lo.txt',
                        material_requests=[dict(material_id=bottle_id, kind='packaging', supplier='mixed',
                                                amount='1200', unit='lọ', expected_date='2099-05-20')])
        path, _ = self.visit('sales', '/quotations/new', customer_id=self.customer, due='2099-06-01',
                             quotation_products=json.dumps([granules, capsules]),
                             files=(('dinh-muc-com.txt', b'Granules formula'), ('quy-cach-lo.txt', b'Bottle spec')))
        planner = self.visit('planner', path)[1]
        for quantity in ('6.000 túi trung gian', '10.000 túi trung gian', '60.000 gói', '100.000 gói',
                         '180 kg', '300 kg', '2.000 lọ', '4.000 lọ', '60.000 viên', '120.000 viên'):
            with self.subTest(quantity=quantity):
                self.assertIn(quantity, planner)
        self.assertEqual(self.visit('planner', path + '/files/1')[1], 'Granules formula')
        self.assertEqual(self.visit('planner', path + '/files/1/2')[1], 'Bottle spec')
        self.visit('planner', path, action='receive', revision='0')
        costing_page = self.visit('planner', path + '/costing')[1]
        self.assertIn('<option value="desiccant">Túi hút ẩm</option>', costing_page)
        self.assertIn('Dùng giá tạm từ NCC', costing_page)
        catalog = json.loads(self.visit('planner', path + '/costing?catalog=1')[1])
        self.assertEqual(catalog[bottle_id]['price'], 5000)
        self.visit('sales', path + '/costing?catalog=1', expected=403)
        self.assertIn(f'href="{path}/files/1?preview=1"', costing_page)
        self.assertIn(f'href="{path}/files/1/2?preview=1"', costing_page)

        labor = dict(profile='manual', manual_labor='100', labor_note='Đơn giá thử nghiệm')
        mix = dict(material=ingredient_id, basis='net', quantity='1', moq='500', supplier_estimate=True,
                   estimate_price='500.000', estimate_supplier='NCC thử nghiệm')
        package = dict(material=bottle_id, request_line='1', basis='package', quantity='1',
                       supply='mixed', customer_quantity='1200', available='1100', moq='2000')
        products = [
            dict(labor, intake_line='1', vat='8', components=[mix],
                 quantity_options=[dict(quantity='3000'), dict(quantity='5000', material_moq='separate')]),
            dict(labor, intake_line='2', vat='10', components=[package],
                 quantity_options=[dict(quantity='1000'), dict(quantity='2000', packaging_moq='separate')]),
        ]
        options = dict(revision='1', finance_reviewer='finance',
                       calculation=json.dumps(dict(book='', products=products)))
        _, preview = self.visit('planner', path + '/costing', action='preview', **options)
        self.assertIn('Tồn dự kiến sau sản xuất', preview)
        digest = re.search(r'name="estimate_digest" value="([a-f0-9]{64})"', preview)[1]
        self.visit('planner', path + '/costing', action='submit', estimate_digest=digest, **options)

        from quotation_costing import get_estimate
        identity = int(path.rsplit('/', 1)[1])
        snapshot = get_estimate(self.fixture.db, identity, 1)
        self.assertEqual([(item['name'], item['vat']) for item in snapshot['products']],
                         [('Cốm mẫu', '8'), ('Viên nang mẫu', '10')])
        unstocked = snapshot['products'][0]['tiers'][0]['lines'][0]
        self.assertEqual((unstocked['price_source'], unstocked['available'], unstocked['purchase']),
                         ('supplier_estimate', '0', '500'))
        self.assertIsNone(self.fixture.db.execute('SELECT price FROM quotation_component_prices WHERE material_id=?',
                                                  (ingredient_id,)).fetchone())
        first, second = snapshot['products'][1]['tiers']
        self.assertEqual((first['lines'][0]['group'], first['lines'][0]['rate']), ('primary', 5000))
        self.assertEqual([(tier['quantity'], tier['produced']) for tier in (first, second)],
                         [(1000, 60000), (2000, 120000)])
        self.assertEqual([(line['used'], line['customer_used'], line['purchase'], line['balance'])
                          for line in (first['lines'][0], second['lines'][0])],
                         [('2000', '1200', '0', '0'), ('4000', '1200', '2000', '300')])

        def read_pdf(actor, url):
            request = Request(f'http://127.0.0.1:{self.fixture.server.server_port}{url}',
                              headers={'Cookie': 'erp_session=' + self.fixture.tokens[actor]})
            with urlopen(request, timeout=10) as response:
                return response.read()

        self.visit('finance', path, action='finance_approve', revision='2', signer='director')
        pending_pdf = read_pdf('director', path + '/approval-pdf/1')
        self.assertTrue(pending_pdf.startswith(b'%PDF'))
        self.visit('sales', path + '/signed-files/1', expected=404)
        self.visit('director', path, action='approve_final', revision='3', note='Duyệt báo giá thử')
        self.assertEqual(pending_pdf, read_pdf('sales', path + '/signed-files/1'))
        self.assertNotIn('Tồn dự kiến sau sản xuất', self.visit('sales', path)[1])

        self.visit('sales', path, action='sent', revision='4', channel='Email')
        new_order = '/records/customer-pos/new'
        _, form = self.visit('sales', f'{new_order}?quote={identity}&version=1')
        self.assertIn('Mức số lượng và giá đã chốt', form)
        self.assertIn('VAT 8%', form)
        fields = dict(action='create', quote_id=str(identity), quote_version='1', customer_id=self.customer,
                      customer_accepted='1', delivery='2099-07-04')
        _, error = self.visit('sales', new_order, expected=422, **fields, quantity='3500', quantity_2='2000')
        self.assertIn('mức số lượng đã duyệt', error)
        self.assertEqual(self.fixture.db.execute('SELECT count(*) FROM customer_pos').fetchone()[0], 0)
        order, page = self.visit('sales', new_order, **fields, quantity='5000', quantity_2='2000',
                                 price='1', vat='0')
        self.assertIn('Đơn giá đã chốt', page)
        self.assertNotIn('Đơn giá đã chốt', self.visit('warehouse', order)[1])

        order_id = int(order.rsplit('/', 1)[1])
        lines = self.fixture.db.execute('''SELECT id,quantity,accepted_pricing FROM customer_po_lines
                                          WHERE po_id=? ORDER BY id''', (order_id,)).fetchall()
        for line, item in zip(lines, snapshot['products']):
            tier = item['tiers'][1]
            self.assertEqual(line[1], tier['quantity'])
            self.assertEqual(json.loads(line[2]), dict(before_vat=tier['before_vat'], after_vat=tier['after_vat'],
                                                       vat=item['vat'], total=tier['total']))
            self.assertGreater(tier['balance_fee'], 0)
        quantities = {f'quantity_{key}': str(quantity) for key, quantity, _ in lines}
        change = dict(action='edit', revision='0', delivery='2099-07-05')
        wrong = quantities | {f'quantity_{lines[0][0]}': '3000'}
        self.visit('sales', order, expected=422, **change, **wrong)
        self.visit('sales', order, **change)
        self.assertEqual(self.fixture.db.execute('''SELECT id,quantity,accepted_pricing FROM customer_po_lines
                                                  WHERE po_id=? ORDER BY id''', (order_id,)).fetchall(), lines)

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
        self.visit('sales', path, action='sent', revision='12', channel='Email', care_due=today())
        queue = '/workplace/queue'
        self.assertIn('Phản hồi báo giá', self.visit('sales', queue)[1])
        first = self.fixture.db.execute("SELECT id FROM sales_care WHERE kind='quote'").fetchone()[0]
        contact = dict(action='care_result', appointment=str(first), result='won')
        self.visit('sales-other', queue, expected=403, **contact)
        self.visit('sales', queue, expected=422, **contact, order='SO-000001')
        identity = path.rsplit('/', 1)[1]
        new_order = '/records/customer-pos/new'
        source = f'{new_order}?quote={identity}&version=3'
        quote_page = self.visit('sales', path)[1]
        self.assertIn(f'{new_order}?quote={identity}&amp;version=3', quote_page)
        self.assertNotIn('Khách đồng ý · Lập đơn bán hàng', self.visit('sales-other', path)[1])
        self.visit('sales-other', source, expected=403)
        self.visit('sales', f'{new_order}?quote={identity}&version=2', expected=422)
        _, form = self.visit('sales', source)
        self.assertIn('2.5 g/gói', form)
        self.assertIn('37 gói/hộp', form)
        self.assertIn('Hũ', form)
        self.assertNotIn('Giá vốn', form)
        self.assertEqual(self.fixture.db.execute('SELECT count(*) FROM customer_pos').fetchone()[0], 0)
        fields = dict(action='create', quote_id=identity, quote_version='3', customer_id=self.customer)
        self.visit('sales', new_order, expected=422, **fields, quantity='2100', delivery='2099-07-04')
        self.visit('sales', new_order, expected=422, **fields, customer_accepted='1', quantity='2100')
        self.visit('sales', new_order, expected=422, **fields, customer_accepted='1', delivery='2099-07-04')
        self.visit('sales-other', new_order, expected=403, **fields, customer_accepted='1', quantity='2100', delivery='2099-07-04')
        self.visit('sales', new_order, expected=422, **(fields | {'quote_version': '2'}), customer_accepted='1',
                   quantity='2100', delivery='2099-07-04')
        self.visit('sales', new_order, expected=422, **fields, customer_accepted='1', quantity='2100',
                   delivery='2099-07-04')
        order, page = self.visit('sales', new_order, **fields, customer_accepted='1', quantity='3000', delivery='2099-07-04',
                                 product='Tên giả mạo')
        self.assertNotIn('Tên giả mạo', page)
        self.assertIn('Hẹn tái đơn', page)
        saved = self.visit('sales', queue, **contact, order='SO-000001')[1]
        self.assertIn('Đã có đơn bán hàng', saved)
        self.assertIn('1 đơn đã đối chiếu', self.visit('director', queue)[1])
        self.visit('sales', queue, expected=422, **contact, order='SO-000001')
        self.assertNotIn('Khách cần chăm sóc hôm nay', self.visit('warehouse', queue)[1])
        line_id = self.fixture.db.execute('SELECT id FROM customer_po_lines WHERE po_id=1').fetchone()[0]
        schedule = dict(action='care_schedule', kind='reorder', source=str(line_id), version='0', care_due=today())
        self.visit('sales-other', queue, expected=403, **schedule)
        self.visit('sales', queue, **schedule)
        self.visit('sales', queue, expected=422, **schedule)
        reminder = self.fixture.db.execute("SELECT id FROM sales_care WHERE kind='reorder'").fetchone()[0]
        retry = dict(action='care_result', appointment=str(reminder), result='next', note='Khách hẹn gọi lại')
        self.visit('sales', queue, expected=422, **retry, care_due='2000-01-01')
        self.visit('sales', queue, **retry, care_due='2099-07-10')
        self.assertIn('Khách hẹn gọi lại', self.visit('sales', queue)[1])
        self.assertIn('Hẹn tái đơn', self.visit('sales', order)[1])
        self.assertIn('10/07/2099', self.visit('sales', queue + '?care_tab=upcoming')[1])
        self.assertIn(f'{path}#quote-version-3', page)
        self.assertIn('2099-07-04', page)
        line = self.fixture.db.execute('SELECT source,product,unit,quantity FROM customer_po_lines').fetchall()
        self.assertEqual(line, [(f'quote:{identity}:3:1', 'Bột mẫu', 'hộp', 3000)])
        self.visit('admin', path, expected=422, action='delete_quote', revision='13', confirm_code=f'BG-{int(identity):06d}')
        self.assertIn(f'BG-{int(identity):06d} · Phiên bản 3 · Dòng 1', self.visit('warehouse', order)[1])
        _, repeat = self.visit('sales', f'/quotations/new?source={identity}')
        self.assertIn('Bột mẫu', repeat)
        self.assertIn('Đặt lại', repeat)
        self.visit('sales-other', f'/quotations/new?source={identity}', expected=404)
