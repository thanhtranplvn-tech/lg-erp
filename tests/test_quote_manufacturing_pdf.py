from collections import defaultdict
from datetime import date
import unittest
from unittest.mock import patch

from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import LongTable, Paragraph

import quotation_pdf


def render_with_text(snapshot, expiry='', lead=''):
    pages = defaultdict(list)
    draw = Paragraph.draw

    def capture(paragraph):
        pages[paragraph.canv.getPageNumber()].append(paragraph.getPlainText())
        return draw(paragraph)

    with patch.object(Paragraph, 'draw', capture):
        data = quotation_pdf.render(1, 2, snapshot, expiry, lead, issued_on=date(2026, 12, 8))
    return data, [' '.join(text) for text in pages.values()]


class QuoteManufacturingPdfTest(unittest.TestCase):
    def test_full_price_translates_all_material_groups_without_showing_costs(self):
        lines = [dict(kind=kind, group=key, company_used='1', name='Tên riêng nội bộ')
                 for key, (_, kind) in quotation_pdf.COMPONENT_GROUPS.items()]
        tier = dict(quantity=100, after_vat=10800, before_vat=10000, total=1080000,
                    balance_fee=0, lines=lines, customer_note='')
        product = dict(name='Demo', specification='Box', unit='Hộp', vat='8', tiers=[tier], customer_note='')
        _, pages = render_with_text(dict(customer='Demo', address='', quote_mode='full',
                                         letter_language='en', products=[product], terms=''))
        text = ' '.join(pages)
        self.assertNotIn('Tên riêng nội bộ', text)
        for label in ('capsule shells', 'desiccants', 'blister lidding foil', 'adhesives and tape', 'product labels'):
            self.assertIn(label, text)
        for label, _ in quotation_pdf.COMPONENT_GROUPS.values():
            self.assertIn(label.casefold(), quotation_pdf.VOCABULARY)

    def test_english_and_bilingual_letters_use_the_same_priced_tier(self):
        product = dict(name='Mẫu A', name_en='Sample A', specification='Hộp 20 gói',
                       specification_en='20 sachets per box', unit='Hộp', vat='8', customer_note='',
                       tiers=[dict(quantity=5000, after_vat=10800, before_vat=10000, rate=500,
                                   labor_unit='gói', total=54000000, balance_fee=0,
                                   customer_note='Theo mẫu', customer_note_en='As sampled')])
        snapshot = dict(customer='Demo Co.', address='', quote_mode='fee', products=[product],
                        terms='Điều khoản mẫu', terms_en='Sample terms', lead_time_en='By agreement')
        vi_name = 'CÔNG TY TNHH DƯỢC PHẨM LIFE GIFT VIỆT NAM'
        en_name = 'LIFE GIFT VIET NAM PHARMACEUTICAL COMPANY LIMITED'
        headers = []
        draw_right = Canvas.drawRightString

        def capture_header(canvas, x, y, text, *args, **kwargs):
            if text in (vi_name, en_name):
                headers.append(text)
            return draw_right(canvas, x, y, text, *args, **kwargs)

        with patch.object(Canvas, 'drawRightString', capture_header):
            _, vi = render_with_text(snapshot)
            self.assertEqual(headers, [vi_name])
            headers.clear()
            _, en = render_with_text(dict(snapshot, letter_language='en'))
            self.assertEqual(headers, [en_name])
            headers.clear()
            _, both = render_with_text(dict(snapshot, letter_language='vi-en'))
            self.assertEqual(headers, [vi_name, en_name])
        self.assertEqual(both, vi + en)
        english = ' '.join(en)
        for label in ('MANUFACTURING FEE QUOTATION', 'Sample A', '20 sachets per box',
                      '500 VND/sachet', 'As sampled', '54,000,000', 'Sample terms', 'By agreement',
                      'excludes raw materials'):
            self.assertIn(label, english)
        self.assertIn(en_name, english)
        self.assertNotIn('Hộp 20 gói', english)
        self.assertIn('54.000.000', ' '.join(vi))
        product['tiers'].append(product['tiers'][0] | dict(quantity=10000, khvt=True, omit=True,
                                                           customer_note='Nội bộ', customer_note_en='Internal'))
        _, filtered = render_with_text(dict(snapshot, letter_language='vi-en'))
        self.assertEqual(filtered, both)

    def test_cost_and_notes_follow_each_approved_packaging_option_and_order_size(self):
        snapshot = dict(customer='Khách mẫu & <đối tác>', address='', terms='Điều khoản chung đã duyệt',
                        products=[
            dict(name='Bột mẫu', specification='Dạng gói · Hộp 20 gói', unit='Hộp', vat='8',
                 customer_note='Ghi chú dành cho hộp', tiers=[
                     dict(quantity=100, after_vat=12345, total=1295000, balance_fee=13000, mold_fee=2500,
                          material_moq=dict(state='included', amount=7777),
                          packaging_moq=dict(state='separate', amount=13000),
                          customer_note='Chỉ áp dụng cho lô thử đầu tiên',
                          additional_fees=[
                              dict(label='Kiểm nghiệm', state='included', amount=None),
                              dict(label='Thiết kế', state='separate', amount=45000),
                              dict(label='Vận chuyển', state='pending', amount=None),
                              dict(label='Phí A', state='allocate', amount=2000),
                              dict(label='Phí B', state='customer', amount=None),
                          ],
                          lines=[dict(code='MÃ TÀI LIỆU NỘI BỘ')]),
                     dict(quantity=200, after_vat=11200, total=2240000, balance_fee=0,
                          material_moq=dict(state='pending', amount=0),
                          packaging_moq=dict(state='included', amount=0)),
                 ]),
            dict(name='Bột mẫu', specification='Dạng bột · Hũ 300 g', unit='Hũ', vat='10',
                 customer_note='Ghi chú dành cho hũ', tiers=[
                     dict(quantity=300, after_vat=15500, total=4650000, balance_fee=0, mold_fee=0),
                 ]),
        ])
        data, pages = render_with_text(snapshot, expiry='2026-12-30')
        self.assertTrue(data.startswith(b'%PDF'))
        text = ' '.join(pages)
        self.assertIn('Khách mẫu & <đối tác>', text)
        for entry in ('Hộp 20 gói', 'Hũ 300 g', 'Nguyên liệu', 'Bao bì', '7.777', '13.000',
                      'Đã gồm', 'Tính riêng', 'Chờ xác nhận', 'Phí khuôn một lần', '2.500',
                      'VAT 8%', 'VAT 10%', 'Chỉ áp dụng cho lô thử đầu tiên',
                      'Điều khoản chung đã duyệt', 'Hiệu lực đến 30/12/2026'):
            self.assertIn(entry, text)
        self.assertEqual(text.count('Ghi chú dành cho hộp'), 1)
        self.assertEqual(text.count('Ghi chú dành cho hũ'), 1)
        first_option = text.split('Chỉ áp dụng cho lô thử đầu tiên', 1)[1].split(' Hộp 100 ', 1)[0]
        self.assertIn('Kiểm nghiệm Đã gồm', first_option)
        self.assertIn('Thiết kế Tính riêng 45.000 đ', first_option)
        self.assertIn('Vận chuyển Chờ xác nhận', first_option)
        self.assertNotRegex(first_option, r'(?:Đã gồm|Chờ xác nhận)\s+0 đ')
        self.assertIn('Phí A Đã phân bổ vào đơn giá 2.000 đ', text)
        self.assertIn('Phí B Khách tự chi trả', text)
        self.assertIn('1.295.000', text)
        self.assertNotIn('1.340.000', text)
        self.assertNotIn('Thời gian giao dự kiến', text)
        self.assertNotIn('MÃ TÀI LIỆU NỘI BỘ', text)
        self.assertNotIn('Tổng cộng', text)

    def test_long_quotation_repeats_column_headers_and_prints_all_terms(self):
        products = [
            dict(name=f'Sản phẩm giả lập {index}', specification='Hộp 40 viên nang · Bao bì vật tư mẫu',
                 unit='Hộp', vat='8', customer_note='Ghi chú riêng cho quy cách đã thông qua.',
                 tiers=[dict(quantity=level, after_vat=15000, total=level * 15000 + 12000, balance_fee=0,
                             material_moq=dict(state='pending', amount=0),
                             packaging_moq=dict(state='included', amount=0),
                             additional_fees=[dict(label='Vận chuyển', state='separate', amount=12000)],
                             customer_note='Mức thay thế có quy định giao hàng riêng theo thỏa thuận.')
                        for level in (100, 200, 300, 400, 500, 600)])
            for index in range(1, 11)
        ]
        terms = '\n'.join(f'Điều khoản dài số {number} đã duyệt.' for number in range(1, 150))
        _, pages = render_with_text(dict(customer='Khách hàng giả lập', address='', products=products, terms=terms),
                                    lead='12 ngày')
        product_pages = [page for page in pages if 'Sản phẩm giả lập' in page]
        self.assertGreater(len(product_pages), 2)
        for page in product_pages:
            self.assertIn('Sản phẩm và quy cách', page)
            self.assertIn('Thành tiền gồm VAT', page)
            self.assertIn('Vận chuyển Tính riêng 12.000 đ', page)
        text = ' '.join(pages)
        self.assertIn('Điều khoản dài số 149 đã duyệt.', text)
        self.assertIn('Hiệu lực 15 ngày, đến 23/12/2026', text)
        self.assertIn('Thời gian giao dự kiến 12 ngày', text)

    def test_historical_combined_moq_keeps_its_existing_amount(self):
        snapshot = dict(customer='Khách hàng mẫu', address='', terms='', products=[
            dict(name='Sản phẩm mẫu', specification='Quy cách cũ', unit='Hộp', vat='8', customer_note='',
                 tiers=[dict(quantity=100, after_vat=12000, total=1210000, balance_fee=10000)])
        ])
        _, pages = render_with_text(snapshot)
        text = ' '.join(pages)
        self.assertIn('Phí MOQ', text)
        self.assertIn('10.000', text)

    def test_a_long_option_keeps_all_pricing_and_notes_when_the_row_spans_pages(self):
        product = dict(name='Bột mẫu ' + 'W' * 130,
                       specification='Hộp 20 gói ' + 'W' * 100 + ' · Thùng ' + 'W' * 120,
                       unit='Hộp', vat='8', customer_note='A' * 320, tiers=[
                           dict(quantity=100, after_vat=50000, total=5160000, balance_fee=100000, mold_fee=10000,
                                material_moq=dict(state='separate', amount=100000), customer_note='B' * 240,
                                additional_fees=[dict(label=label, state='separate', amount=10000)
                                                 for label in ('Kiểm nghiệm', 'Thiết kế', 'Vận chuyển')])
                       ])
        def legacy_table(*args, **kwargs):
            if 'splitInRow' in kwargs:
                raise TypeError('LongTable không hỗ trợ splitInRow')
            return LongTable(*args, **kwargs)

        with patch('reportlab.platypus.LongTable', side_effect=legacy_table):
            _, pages = render_with_text(dict(customer='Khách hàng giả lập', address='', products=[product], terms=''))
        self.assertGreater(len(pages), 1)
        text = ' '.join(pages)
        self.assertIn('Bột mẫu', text)
        self.assertIn('Tiếp mức 100 Hộp', text)
        self.assertIn('Phí khuôn một lần', text)
        self.assertIn('Vận chuyển Tính riêng 10.000 đ', text)
        self.assertEqual(text.count('5.160.000'), 1)
