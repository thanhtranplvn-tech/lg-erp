import attachment_store
import json
import sqlite3
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.request import Request, urlopen
from zipfile import ZipFile

from auth import add_user, login
from crm import add_customer
from quotation_cost_views import material_summary
from quotation_costing import product_quote
from quotation_labor import read_rates
import quotation_pdf
import test_quality_lots


def workbook():
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr('xl/workbook.xml', '''<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
          <sheets><sheet name="Bảng mẫu" sheetId="1" r:id="rId1"/></sheets></workbook>''')
        archive.writestr('xl/_rels/workbook.xml.rels', '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
          <Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>''')
        archive.writestr('xl/worksheets/sheet1.xml', '''<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
          <row r="7"><c r="B7" t="inlineStr"><is><t>Dạng sản phẩm</t></is></c><c r="C7" t="inlineStr"><is><t>Quy cách</t></is></c>
          <c r="D7"><v>100000</v></c><c r="E7"><v>200000</v></c></row>
          <row r="8"><c r="B8" t="inlineStr"><is><t>Gói bột mẫu</t></is></c><c r="C8" t="inlineStr"><is><t>2 g</t></is></c>
          <c r="D8"><v>500</v></c><c r="E8"><v>375</v></c></row>
          <row r="9"><c r="C9" t="inlineStr"><is><t>4 g</t></is></c><c r="D9"><v>580</v></c><c r="E9"><v>460</v></c></row>
          </sheetData></worksheet>''')
    return output.getvalue()


class QuoteCostingTest(unittest.TestCase):
    def test_import_carries_form_forward_and_requires_explicit_sheet(self):
        rates = read_rates(workbook(), 'Bảng mẫu')
        self.assertEqual(rates[1], {'form': 'Gói bột mẫu', 'pack': '4 g', 'tiers': [[100000, 580], [200000, 460]]})
        with self.assertRaisesRegex(ValueError, 'tab'):
            read_rates(workbook(), 'Khác')

    def test_pack_conversion_moq_and_vat_keep_order_quantities(self):
        materials = {'1': dict(code='BB-000001', kind='packaging', name='Thùng mẫu', unit='thùng', price=2000)}
        item = dict(material='1', group='carton', quantity='1', unit='thùng', per='24', basis='pack', moq='8')
        product = dict(name='Sản phẩm mẫu', specification='24 hộp/thùng', unit='Hộp', pack_size='1',
                       quantities='120 240', vat='10', profile='manual', manual_labor='1000',
                       labor_note='Quy cách thử', components=[item], charge_moq=True)
        first, second = product_quote(product, [], materials)['tiers']
        self.assertEqual((first['quantity'], first['lines'][0]['used'], first['lines'][0]['balance']), (120, '5', '3'))
        self.assertEqual(first['lines'][0]['group'], 'carton')
        self.assertIn('Đơn giá vốn 2.000 đ/thùng', material_summary(first['lines'][0]))
        self.assertEqual((first['before_vat'], first['after_vat'], first['balance_fee'], first['total']),
                         (1083, 1191, 6600, 149520))
        self.assertEqual((second['quantity'], second['balance_fee']), (240, 0))
        untaxed = product_quote(dict(product, vat='0'), [], materials)['tiers'][0]
        self.assertEqual((untaxed['after_vat'], untaxed['total']), (1083, 135960))
        with self.assertRaisesRegex(ValueError, 'Nhóm vật tư'):
            product_quote(dict(product, components=[dict(item, group='excipient')]), [], materials)

    def test_quantity_notes_follow_their_quantities_when_sorted(self):
        product = dict(name='Sản phẩm mẫu', specification='Hộp 20 gói', unit='Hộp', pack_size='20',
                       vat='8', profile='manual', manual_labor='1000', labor_note='Quy cách thử', components=[],
                       customer_note='Ghi chú cho cả sản phẩm', quantity_options=[
                           {'quantity': '10000', 'note': 'Giao thành hai đợt'},
                           {'quantity': '5000', 'note': 'Phí trục in báo riêng'},
                       ])
        result = product_quote(product, [], {})
        self.assertEqual(result['customer_note'], 'Ghi chú cho cả sản phẩm')
        self.assertEqual([(tier['quantity'], tier['customer_note']) for tier in result['tiers']],
                         [(5000, 'Phí trục in báo riêng'), (10000, 'Giao thành hai đợt')])
        with self.assertRaisesRegex(ValueError, 'khác nhau'):
            product_quote(dict(product, quantity_options=product['quantity_options'][:1] * 2), [], {})

    def test_costing_freezes_a_single_customer_pdf_through_approval(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, title, modules in (
            ('planner', 'planning', 'Nhân viên KHVT', 'purchasing,tasks'),
            ('reviewer', 'finance-hr', 'Kế toán', 'finance,tasks,quote_finance_review'),
            ('director', 'management', 'Tổng Giám đốc', 'reports,tasks,quote_final_approval'),
            ('other-sales', 'sales', 'Nhân viên KD', 'sales,crm,tasks'),
        ):
            add_user(fixture.db, name, 'quote-costing-test-only', profile=(name, team, title), modules=modules)
            fixture.tokens[name] = login(fixture.db, name, 'quote-costing-test-only')
        request = fixture.request
        library = '/quotations/cost-library'
        request('planner', library, action='import', sheet='Bảng mẫu', files=(('mau.xlsx', workbook()),), expected=403)
        labor_path, labor_page = request('admin', library, action='import', sheet='Bảng mẫu', labor_kind='cost', files=(('mau.xlsx', workbook()),))
        self.assertEqual(labor_path, library + '?view=labor&book=1')
        self.assertIn('Đơn giá Gói bột mẫu · 2 g', labor_page)
        self.assertIn('scope="row">100.000</th><td>500</td>', labor_page)
        other_pack = request('planner', labor_path + '&profile=1')[1]
        self.assertIn('Đơn giá Gói bột mẫu · 4 g', other_pack)
        self.assertIn('scope="row">100.000</th><td>580</td>', other_pack)
        self.assertNotIn('Nạp bảng chi phí gia công từ Excel', other_pack)
        published = request('planner', library + '?view=labor&profile=11')[1]
        self.assertIn('Đơn giá trước VAT (đ/viên)', published)
        self.assertIn('scope="row">150.000</th><td>340</td>', published)
        fallback = request('planner', library + '?view=labor&book=missing&profile=999')[1]
        self.assertIn('Đơn giá Gói nước · 2–20 g/gói', fallback)
        _, upload_error = request('admin', library, action='import', sheet='Sai tab',
                                  files=(('mau.xlsx', workbook()),), expected=422)
        self.assertIn('class="panel labor-upload" open', upload_error)
        self.assertIn('value="Sai tab"', upload_error)
        self.assertNotIn('Đơn giá vốn vật tư', labor_page)
        self.assertNotIn('Bảng giá tra cứu', request('admin', library)[1])
        request('sales', labor_path, expected=403)
        component = fixture.material.rsplit('/', 1)[1]
        supplier = dict(price_valid_until='2001-01-01', price_reference='NCC-MAU-01')
        _, catalog = request('admin', library, action='rate', material=component, price='100.000', **supplier)
        self.assertIn('NCC-MAU-01', catalog)
        request('admin', library, action='rate', material=component, price='200.000',
                price_valid_until='sai-ngay', expected=422)
        customer = add_customer(fixture.db, dict(name='Khách hàng thử tính giá', phone='0912345678'), actor='sales')
        path, _ = request('sales', '/quotations/new', customer_id=str(customer), product='Bột hòa tan mẫu',
                          specification='Hộp 20 gói', quantity='5000 hoặc 10000 hộp', due='2099-04-01',
                          market_comparison='Căn cứ giá nội bộ không in ra')
        request('planner', path, action='receive', revision='0')
        self.assertIn(path + '/costing', request('planner', path)[1])
        costing = request('planner', path + '/costing')[1]
        self.assertIn('data-cost-view="materials" aria-pressed="true"', costing)
        self.assertIn('data-cost-panel="labor" hidden', costing)
        payload = dict(book='1', letter_language='vi-en', terms_en='Approved sample', terms='Sản xuất theo mẫu hai bên xác nhận.', products=[dict(
            name='Bột hòa tan mẫu', specification='Hộp 20 gói', unit='Hộp', pack_size='20',
            customer_note='Giá gồm bao bì theo quy cách', specification_en='20 sachets per box', quantity_options=[
                {'quantity': '10000', 'note': 'Giao thành hai đợt', 'note_en': 'Two deliveries'},
                {'quantity': '5000', 'note': 'Phí trục in báo riêng'},
            ],
            vat='8', material_markup='40', packaging_markup='20', labor_margin='25', rounding='1',
            profile='0', components=[dict(material=component, quantity='2000', unit='mg', basis='piece',
                                           per='1', loss='10', moq='250')],
        )])
        form = dict(revision='1', calculation=json.dumps(payload), valid_until='', lead_time='15 ngày',
                    finance_reviewer='reviewer')
        _, preview = request('planner', path + '/costing', action='preview', **form)
        self.assertIn('21.052', preview)
        self.assertIn('Phí trục in báo riêng', preview)
        self.assertIn('15 ngày từ ngày ghi trên thư', preview)
        digest = preview.split('name="estimate_digest" value="')[1].split('"')[0]
        edited = dict(payload, terms='Điều kiện vừa thay đổi')
        request('planner', path + '/costing', action='submit', estimate_digest=digest, expected=422,
                **dict(form, calculation=json.dumps(edited)))
        request('admin', library, action='rate', material=component, price='101000')
        request('planner', path + '/costing', action='submit', estimate_digest=digest, expected=422, **form)
        request('admin', library, action='rate', material=component, price='100000', **supplier)
        request('planner', path + '/costing', action='submit', estimate_digest=digest, **form)
        self.assertIn('01/01/2001', preview)
        self.assertIn('Cần đối chiếu', request('reviewer', path)[1])
        self.assertNotIn('01/01/2001', request('sales', path)[1])
        original = fixture.db.execute('SELECT snapshot FROM quotation_cost_estimates').fetchone()[0]
        saved = json.loads(original)
        self.assertEqual(saved['letter_language'], 'vi-en')
        self.assertEqual(saved['products'][0]['specification_en'], '20 sachets per box')
        self.assertEqual(saved['products'][0]['tiers'][1]['customer_note_en'], 'Two deliveries')
        altered = json.loads(original)
        altered['products'][0]['tiers'][0]['total'] += 1
        with fixture.db:
            fixture.db.execute('UPDATE quotation_cost_estimates SET snapshot=?', (json.dumps(altered),))
        _, invalid = request('reviewer', path, action='finance_approve', revision='2', signer='director', expected=422)
        self.assertIn('Thành tiền đang là', invalid)
        self.assertIn('Chờ KT–NS kiểm tra', request('reviewer', path)[1])
        with fixture.db:
            fixture.db.execute('UPDATE quotation_cost_estimates SET snapshot=?', (original,))
        finance_draft = path + '/finance-draft/1'
        self.assertIn(finance_draft + '?viewer=1', request('reviewer', path)[1])
        self.assertIn('Mở PDF', request('reviewer', finance_draft + '?viewer=1')[1])
        base = f'http://127.0.0.1:{fixture.server.server_port}'
        cookie = {'Cookie': 'erp_session=' + fixture.tokens['reviewer']}
        with urlopen(Request(base + finance_draft + '?preview=inline', headers=cookie)) as response:
            self.assertEqual(response.headers.get_content_type(), 'application/pdf')
            self.assertTrue(response.read().rstrip().endswith(b'%%EOF'))
        request('sales', finance_draft + '?preview=inline', expected=404)
        approval = path + '/approval-pdf/1'
        request('director', approval + '?preview=1', expected=404)
        with patch('quotations.quotation_pdf.render', side_effect=ValueError('Không xuất được PDF thử')):
            request('reviewer', path, action='finance_approve', revision='2', signer='director', expected=422)
        self.assertIn('Chờ KT–NS kiểm tra', request('reviewer', path)[1])
        with patch('quotations.today', return_value='2026-12-28'), patch('quotations.quotation_pdf.render', wraps=quotation_pdf.render) as render:
            request('reviewer', path, action='finance_approve', revision='2', signer='director')
            self.assertEqual(render.call_args.args[3], '2027-01-12')
            self.assertEqual(render.call_args.kwargs['issued_on'].isoformat(), '2026-12-28')
        self.assertEqual(fixture.db.execute('SELECT valid_until FROM quotation_versions').fetchone()[0], '2027-01-12')
        self.assertIn(approval + '?viewer=1', request('director', path)[1])
        self.assertIn('Thư báo giá trình duyệt', request('director', approval + '?viewer=1')[1])
        request('sales', approval + '?preview=1', expected=404)
        request('sales', approval + '?viewer=1', expected=404)
        request('director', path, action='approve_final', revision='3', expected=422,
                files=(('ban-khac.pdf', b'%PDF-1.4\n'),))
        identity = path.rsplit('/', 1)[1]
        with self.assertRaises(sqlite3.IntegrityError), fixture.db:
            fixture.db.execute('INSERT INTO quotation_signatures(quotation_id,version,signer,name,data) VALUES (?,1,?,?,?)',
                               (identity, 'director', 'ban-khac.pdf', b'%PDF-1.4\n'))
        def read_pdf(actor, route):
            base = f'http://127.0.0.1:{fixture.server.server_port}'
            headers = {'Cookie': 'erp_session=' + fixture.tokens[actor]}
            with urlopen(Request(base + route + '?preview=1', headers=headers), timeout=10) as response:
                self.assertEqual(response.headers.get_content_type(), 'application/pdf')
                return response.read()

        draft = read_pdf('director', approval)
        self.assertEqual(read_pdf('reviewer', approval), draft)
        request('director', path, action='approve_final', revision='3')
        approved = request('sales', path)[1]
        self.assertIn('PDF đã duyệt', approved)
        self.assertNotIn('Nguyên liệu kiểm tra', approved)
        request('other-sales', path + '/signed-files/1?preview=1', expected=404)
        stored = fixture.db.execute('SELECT data FROM quotation_signatures').fetchone()[0]
        generated = fixture.db.execute('SELECT pdf FROM quotation_cost_estimates').fetchone()[0]
        self.assertEqual(stored, generated)
        stored = attachment_store.load(fixture.db, stored)
        self.assertTrue(stored.startswith(b'%PDF-'))
        self.assertEqual(stored, attachment_store.load(fixture.db, generated))
        self.assertEqual(read_pdf('sales', path + '/signed-files/1'), draft)
        signed = path + '/signed-files/1'
        self.assertIn(signed + '?viewer=1', approved)
        self.assertIn('Thư báo giá đã duyệt', request('sales', signed + '?viewer=1')[1])
        note = 'Cần sửa quy cách đóng gói'
        request('other-sales', path, action='hold', revision='4', note=note, expected=403)
        request('sales', path, action='hold', revision='4', expected=422)
        _, held = request('sales', path, action='hold', revision='4', note=note)
        self.assertIn('Tạm giữ', held)
        self.assertIn(note, held)
        self.assertIn(note, request('director', path)[1])
        self.assertIn('Tạm giữ · Báo giá · Bột hòa tan mẫu', request('director', '/notifications')[1])
        event = fixture.db.execute("SELECT id FROM workplace_events WHERE task_id=? AND action='hold'", (identity,)).fetchone()[0]
        self.assertEqual(request('director', '/notifications', action='open', event=str(event))[0], path)
        request('sales', signed + '?preview=1', expected=404)
        request('sales', signed, expected=404)
        request('sales', path, action='sent', revision='5', expected=403)
        self.assertEqual(read_pdf('director', signed), draft)
        request('director', path, action='release_hold', revision='5')
        self.assertEqual(read_pdf('sales', signed), draft)
        self.assertIn('Tiếp tục gửi · Báo giá · Bột hòa tan mẫu', request('sales', '/notifications')[1])
        request('sales', path, action='hold', revision='6', note=note)
        request('director', path, action='return_final', revision='7', note='Cập nhật quy cách rồi trình lại.')
        request('sales', signed, expected=404)
        revised_form = dict(form, revision='8', calculation=json.dumps(edited))
        _, revised_preview = request('planner', path + '/costing', action='preview', **revised_form)
        revised_digest = revised_preview.split('name="estimate_digest" value="')[1].split('"')[0]
        request('planner', path + '/costing', action='submit', estimate_digest=revised_digest, **revised_form)
        request('reviewer', path, action='finance_approve', revision='9', signer='director')
        revised_pdf = read_pdf('director', path + '/approval-pdf/2')
        request('director', path, action='approve_final', revision='10')
        request('sales', signed, expected=404)
        self.assertNotEqual(draft, revised_pdf)
        self.assertEqual(read_pdf('sales', path + '/signed-files/2'), revised_pdf)
        sent = request('sales', path, action='sent', revision='11', channel='Email')[1]
        self.assertIn('Đã gửi khách', sent)
        self.assertIn(path + '/signed-files/2?viewer=1', sent)
        self.assertNotIn('Xác nhận đã gửi khách</button>', sent)
        with urlopen(Request(base + path + '/signed-files/2', headers={'Cookie': 'erp_session=' + fixture.tokens['sales']})) as response:
            self.assertEqual(response.headers.get_content_type(), 'application/pdf')
            self.assertIn('attachment', response.headers['Content-Disposition'])
            self.assertEqual(response.read(), revised_pdf)
