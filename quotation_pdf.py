from datetime import date
from functools import lru_cache
from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock
from unicodedata import normalize

from material_catalog import MATERIAL_ENGLISH
from products import today
from quotation_tariff import EXCLUSIONS, SERVICE_TERMS
from quotation_costing import COMPONENT_GROUPS, DEFAULT_VALIDITY_DAYS, money, validity_date


LOGO = Path(__file__).with_name('life-gift-logo.jpg')
COMPANY_NAMES = {
    'vi': 'CÔNG TY TNHH DƯỢC PHẨM LIFE GIFT VIỆT NAM',
    'en': 'LIFE GIFT VIET NAM PHARMACEUTICAL COMPANY LIMITED',
}
TAX_ID = '1101929181'
PHONE = '0272 372 3486'
EMAIL = 'info@lifegiftvietnam.com'
WEBSITE = 'lifegiftvietnam.com'
FONT_LOCK = Lock()
FONT_PATHS = (
    ('/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'),
    ('C:/Windows/Fonts/times.ttf', 'C:/Windows/Fonts/timesbd.ttf'),
)
MOQ_GROUPS = (('material_moq', 'Nguyên liệu'), ('packaging_moq', 'Bao bì'))
FEE_STATES = {'allocate': 'Đã phân bổ vào đơn giá', 'customer': 'Khách tự chi trả', 'included': 'Đã gồm', 'separate': 'Tính riêng', 'pending': 'Chờ xác nhận'}


FEE_STATES['stored'] = 'Lưu kho cho khách'
VOCABULARY = {
    'lưu kho cho khách': 'Prepaid customer stock',
    'hộp': 'box',
    'gói': 'sachet',
    'viên': 'piece',
    'viên nang': 'capsule',
    'viên nang cứng': 'hard capsule',
    'viên nén': 'tablet',
    'viên nén bao phim': 'film-coated tablet',
    'gói bột': 'powder sachet',
    'gói thạch': 'jelly sachet',
    'gói nước': 'liquid sachet',
    'nước đóng chai': 'bottled liquid',
    'siro': 'syrup',
    'gói cốm': 'granule sachet',
    'túi lọc': 'tea bag',
    'lọ': 'bottle',
    'chai': 'bottle',
    'hũ': 'jar',
    'vỉ': 'blister',
    'lô': 'batch',
    'lít': 'litre',
    'bộ': 'set',
    'cuộn': 'roll',
    'tem': 'label',
    'nhãn': 'label',
    'túi': 'bag',
    'cái': 'piece',
    'đơn vị gia công': 'processing unit',
    'bao bì trực tiếp': 'primary pack',
    'thành phẩm': 'finished unit',
    'gia công': 'manufacturing',
    **MATERIAL_ENGLISH,
    'bao bì': 'packaging',
    'bao bì chưa phân cấp': 'packaging',
    'vật tư khác': 'other materials',
    'đã phân bổ vào đơn giá': 'Allocated to unit price',
    'khách tự chi trả': 'Payable by customer',
    'đã gồm': 'Included',
    'tính riêng': 'Charged separately',
    'chờ xác nhận': 'Pending confirmation',
    'làm mẫu': 'Sampling',
    'kiểm nghiệm': 'Testing',
    'hồ sơ / công bố': 'Product registration',
    'trục in': 'Printing cylinder',
    'bản phim': 'Printing plate',
    'nghiên cứu': 'Research',
    'thiết kế': 'Design',
    'in ấn': 'Printing',
    'vận chuyển': 'Delivery',
}


@lru_cache(maxsize=1)
def setup_fonts():
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError as error:
        raise ValueError('Máy chủ cần cài thư viện ReportLab để xuất thư báo giá PDF.') from error
    pair = next((pair for pair in FONT_PATHS if all(Path(name).is_file() for name in pair)), None)
    if pair is None:
        raise ValueError('Máy chủ cần bộ phông DejaVu Serif để in tiếng Việt trên PDF.')
    pdfmetrics.registerFont(TTFont('LifeGiftSerif', pair[0]))
    pdfmetrics.registerFont(TTFont('LifeGiftSerifBold', pair[1]))
    pdfmetrics.registerFontFamily('LifeGiftSerif', normal='LifeGiftSerif', bold='LifeGiftSerifBold')


def description_pages(paragraph, width, height, continuation_height):
    while paragraph.wrap(width, height)[1] > height:
        head, paragraph = paragraph.split(width, height)
        yield head
        height = continuation_height
    yield paragraph


def render(identity, version, snapshot, valid_until, lead_time, *, issued_on=None, demo=False, draft=False):
    snapshot = snapshot | {'products': [p | {'tiers': [t for t in p['tiers'] if not t.get('omit')]}
                                        for p in snapshot['products']]}
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import BaseDocTemplate, Frame, NextPageTemplate, PageBreak, PageTemplate

    with FONT_LOCK:
        setup_fonts()
    language = snapshot.get('letter_language', 'vi')
    if language not in ('vi', 'en', 'vi-en'):
        raise ValueError('Chọn ngôn ngữ thư báo giá hợp lệ.')
    languages = ('vi', 'en') if language == 'vi-en' else (language,)
    output = BytesIO()
    author = ' / '.join(COMPANY_NAMES[lang] for lang in languages)
    document = BaseDocTemplate(output, pagesize=A4, leftMargin=37, rightMargin=37, topMargin=105, bottomMargin=78,
                               author=author)
    content = []
    for lang in languages:
        story, decorate = letter_pages(identity, version, snapshot, valid_until, lead_time, issued_on, demo, draft, lang)
        frame = Frame(document.leftMargin, document.bottomMargin, document.width, document.height, id=lang)
        document.addPageTemplates(PageTemplate(id=lang, frames=[frame], onPage=decorate))
        if content:
            content.extend((NextPageTemplate(lang), PageBreak()))
        content.extend(story)
    document.build(content)
    return output.getvalue()


def letter_pages(identity, version, snapshot, valid_until, lead_time, issued_on, demo, draft, lang):
    def tr(vi, en):
        return en if lang == 'en' else vi

    def number_text(value):
        return f'{value:,}' if lang == 'en' else money(value)

    def field(record, key):
        return (record.get(key + '_en') if lang == 'en' else '') or record.get(key, '')

    def term(value):
        return VOCABULARY.get(value.casefold(), value) if lang == 'en' else value

    currency = tr('đ', 'VND')
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import LongTable, Paragraph, Spacer

    navy, teal, gold, line = map(HexColor, ('#0D223D', '#0A696C', '#B7924E', '#D4DFE1'))
    width, height = A4
    side_margin, top_margin, bottom_margin = 37, 105, 78
    frame_padding, cell_padding = 6, 6
    body_width = width - 2 * (side_margin + frame_padding)
    body_height = height - top_margin - bottom_margin - 2 * frame_padding
    logo = ImageReader(str(LOGO))
    code = f'{"DEMO-BG" if demo else "BG"}-{identity:06d}'
    heading_text = tr('THƯ BÁO GIÁ MẪU', 'SAMPLE QUOTATION') if demo else tr('THƯ BÁO GIÁ', 'QUOTATION')

    if snapshot.get('quote_mode') == 'fee':
        heading_text = tr('THƯ BÁO PHÍ GIA CÔNG', 'MANUFACTURING FEE QUOTATION')
    if draft:
        heading_text += tr(' · BẢN NHÁP', ' · DRAFT')

    def decorate(canvas, doc):
        canvas.setTitle(f'{code} · {heading_text} · {COMPANY_NAMES[lang]}')
        canvas.drawImage(logo, 37, height - 78, 138, 44, preserveAspectRatio=True, anchor='w', mask='auto')
        canvas.setFillColor(navy)
        canvas.setFont('LifeGiftSerifBold', 10)
        canvas.drawRightString(width - 37, height - 44, COMPANY_NAMES[lang])
        canvas.setFont('LifeGiftSerif', 8.5)
        canvas.drawRightString(width - 37, height - 57, f'{tr("Mã số thuế", "Tax ID")} {TAX_ID}  ·  {tr("Điện thoại", "Tel.")} {PHONE}')
        canvas.drawRightString(width - 37, height - 70, f'{EMAIL}  ·  {WEBSITE}')
        if doc.page > 1:
            canvas.drawRightString(width - 37, height - 95, f'{code} · {tr("Phiên bản", "Version")} {version}')
        if demo:
            canvas.setFont('LifeGiftSerifBold', 8.5)
            canvas.drawString(37, height - 95, tr('DEMO · DỮ LIỆU MINH HỌA', 'DEMO · SAMPLE DATA'))
        canvas.setStrokeColor(gold)
        canvas.line(37, height - 83, width - 37, height - 83)
        canvas.setStrokeColor(teal)
        canvas.line(37, 66, width - 37, 66)
        canvas.setFillColor(teal)
        canvas.setFont('LifeGiftSerifBold', 8)
        office_x = width / 2 + 11
        canvas.drawString(37, 53, tr('NHÀ MÁY', 'FACTORY'))
        canvas.drawString(office_x, 53, tr('VĂN PHÒNG KINH DOANH', 'SALES OFFICE'))
        canvas.setFillColor(navy)
        canvas.setFont('LifeGiftSerif', 8)
        canvas.drawString(37, 41, tr('Lô A3, Khu công nghiệp Cầu Tràm', 'Lot A3, Cau Tram Industrial Park'))
        canvas.drawString(37, 30, tr('Xã Rạch Kiến, tỉnh Tây Ninh, Việt Nam', 'Rach Kien Commune, Tay Ninh Province, Vietnam'))
        canvas.drawString(office_x, 41, tr('Số 68, đường 24B, phường An Lạc', '68 Street 24B, An Lac Ward'))
        canvas.drawString(office_x, 30, tr('TP. Hồ Chí Minh, Việt Nam', 'Ho Chi Minh City, Vietnam'))
        canvas.drawRightString(width - 37, 17, f'{tr("Trang", "Page")} {doc.page}')

    body = ParagraphStyle('Body', fontName='LifeGiftSerif', fontSize=10, leading=14, spaceAfter=6, textColor=navy)
    title = ParagraphStyle('Title', parent=body, fontName='LifeGiftSerifBold', fontSize=23, leading=29,
                           alignment=TA_CENTER, spaceAfter=13, spaceBefore=7)
    right = ParagraphStyle('Right', parent=body, alignment=TA_RIGHT)
    conditions_heading = ParagraphStyle('ConditionsHeading', parent=body, fontName='LifeGiftSerifBold', keepWithNext=True)
    conditions_text = ParagraphStyle('ConditionsText', parent=body, allowWidows=False)
    cell = ParagraphStyle('Cell', parent=body, fontSize=8.8, leading=12, spaceAfter=0)
    centered = ParagraphStyle('CenteredCell', parent=cell, alignment=TA_CENTER)
    number = ParagraphStyle('Number', parent=cell, alignment=TA_RIGHT)
    heading = ParagraphStyle('Th', parent=cell, fontName='LifeGiftSerifBold', textColor=white)
    heading_centered = ParagraphStyle('ThCenter', parent=heading, alignment=TA_CENTER)
    heading_number = ParagraphStyle('ThNumber', parent=heading, alignment=TA_RIGHT)

    def literal(value, *, compact=False):
        normalized = normalize('NFC', value)
        return escape(' '.join(normalized.split()) if compact else normalized).replace('\n', '<br/>')

    issued_on = issued_on or date.fromisoformat(today())
    content = [
        Paragraph(tr(f'Tây Ninh, ngày {issued_on.day:02d} tháng {issued_on.month:02d} năm {issued_on.year}',
                     f'Tay Ninh, {issued_on:%d %B %Y}'), right),
        Paragraph(heading_text, title),
        Paragraph(f'<b>{tr("Số", "No.")} {code}</b> · {tr("Phiên bản", "Version")} {version}', body),
        Paragraph(f'<b>{tr("Kính gửi", "To")}</b> {literal(snapshot["customer"])}', body),
    ]
    if snapshot['address']:
        content.append(Paragraph(literal(snapshot['address']), body))
    content.append(Paragraph(tr('Life Gift Việt Nam trân trọng gửi Quý khách báo giá gia công theo quy cách và số lượng dưới đây.', 'Thank you for your enquiry. We are pleased to quote for the specifications and quantities below.'), body))
    content.append(Paragraph(tr('Đơn vị tiền tệ VNĐ', 'Currency: VND'), right))
    tiers = [tier for product in snapshot['products'] for tier in product['tiers']]
    moq_breakdown = [tier[key] for tier in tiers for key, _ in MOQ_GROUPS if tier.get(key)]
    separate_moq = any(tier['balance_fee'] for tier in tiers)
    separate_fees = any(fee['state'] == 'separate' for tier in tiers for fee in tier.get('additional_fees', ()))
    show_moq = bool(moq_breakdown) or separate_moq
    labels = tr(['STT', 'Sản phẩm và quy cách', 'ĐVT', 'Số lượng', 'Đơn giá gồm VAT'],
                ['No.', 'Product and specification', 'Unit', 'Quantity', 'Unit price incl. VAT'])
    if show_moq:
        labels.append(tr('MOQ nguyên liệu và bao bì', 'Material and packaging MOQ') if moq_breakdown else tr('Phí MOQ', 'MOQ fee'))
    labels.append(tr('Thành tiền gồm VAT', 'Total incl. VAT'))
    rows = [[Paragraph(label, heading_number if index >= 3 else heading if index == 1 else heading_centered)
             for index, label in enumerate(labels)]]
    if moq_breakdown:
        widths = [26, 143, 34, 57, 79, 96, 74]
    else:
        widths = [28, 143, 37, 62, 83, 71, 85] if show_moq else [28, 190, 37, 65, 89, 100]
    inner_widths = [width - (8 if column == 0 else 12) for column, width in enumerate(widths)]
    header_height = max(cell.wrap(inner, body_height)[1] for cell, inner in zip(rows[0], inner_widths)) + 2 * cell_padding
    row_height = body_height - header_height - 2 * cell_padding
    intro_height = sum(item.wrap(body_width, body_height)[1] + item.getSpaceBefore() + item.getSpaceAfter()
                       for item in content)
    for sequence, product in enumerate(snapshot['products'], 1):
        detail = f'<b>{literal(field(product, "name"), compact=True)}</b><br/>{literal(field(product, "specification"), compact=True)}'
        for tier_index, tier in enumerate(product['tiers']):
            row_detail = detail
            if snapshot.get('quote_mode') == 'fee':
                row_detail += (f'<br/>{tr("Phí gia công", "Manufacturing fee")} {number_text(tier["rate"])} {currency}/{literal(term(tier["labor_unit"]))}'
                               f' · {number_text(tier["before_vat"])} {currency}/{literal(term(field(product, "unit")))} {tr("trước VAT", "excl. VAT")}')
            if tier_index == 0 and field(product, 'customer_note'):
                row_detail += tr('<br/><b>Ghi chú cho quy cách</b> ', '<br/><b>Specification note</b> ') + literal(field(product, 'customer_note'), compact=True)
            if snapshot.get('quote_mode') == 'full':
                included = ['gia công']
                for line_item in tier['lines']:
                    if line_item.get('company_used') == '0':
                        continue
                    group = COMPONENT_GROUPS.get(line_item.get('group'))
                    label = group[0] if group else ('Nguyên liệu' if line_item['kind'] == 'material' else 'Bao bì')
                    if label not in included:
                        included.append(label)
                row_detail += (f'<br/>{number_text(tier["before_vat"])} {currency}/{literal(term(field(product, "unit")))} {tr("trước VAT", "excl. VAT")}.'
                               + tr('<br/>Đơn giá bao gồm: ', '<br/>Unit price includes: ') + ', '.join(term(label) for label in included) + '.')
            specific = field(tier, 'customer_note')
            if specific:
                row_detail += tr('<br/><b>Riêng mức này</b> ', '<br/><b>Tier note</b> ') + literal(specific, compact=True)
            if tier.get('mold_fee'):
                row_detail += f'<br/><b>{tr("Phí khuôn một lần gồm VAT", "One-time tooling fee incl. VAT")}</b> {number_text(tier["mold_fee"])} {currency}'
            for fee in tier.get('additional_fees', ()):
                label = literal(term(fee['label']), compact=True)
                state = fee['state']
                amount = f' {number_text(fee["amount"])} {currency}' if state in ('separate', 'allocate') else ''
                row_detail += f'<br/><b>{label}</b> {term(FEE_STATES[state])}{amount}'
            columns = [Paragraph(str(sequence), centered), Paragraph(row_detail, cell), Paragraph(literal(term(field(product, 'unit'))), centered),
                       Paragraph(number_text(tier['quantity']), number),
                       Paragraph(number_text(tier['after_vat']) + f'<br/>VAT {literal(product["vat"])}%', number)]
            if show_moq:
                details = []
                for key, label in MOQ_GROUPS:
                    status = tier.get(key)
                    if status:
                        state, value = status['state'], status['amount']
                        amount = f' {number_text(value)} {currency}' if state != 'pending' and value else ''
                        details.append(f'<b>{term(label)}</b><br/>{term(FEE_STATES[state])}{amount}')
                breakdown = '<br/>'.join(details)
                if breakdown:
                    columns.append(Paragraph(breakdown, cell))
                else:
                    columns.append(Paragraph(number_text(tier['balance_fee']) if tier['balance_fee'] else '—', number))
            columns.append(Paragraph(number_text(tier['total']), number))
            description_width = inner_widths[1]
            if columns[1].wrap(description_width, row_height)[1] <= row_height:
                rows.append(columns)
                continue
            # Split exceptionally long descriptions without relying on ReportLab's newer splitInRow option.
            continuation = Paragraph(f'<b>{tr("Tiếp mức", "Continued: quantity")} {number_text(tier["quantity"])} {literal(term(field(product, "unit")))}</b>'
                                     f' · {tr("STT", "No.")} {sequence}', cell)
            continuation_height = row_height - continuation.wrap(description_width, row_height)[1]
            first_height = row_height
            if len(rows) == 1 and row_height - intro_height >= 8 * cell.leading:
                first_height -= intro_height
            pages = description_pages(columns[1], description_width, first_height, continuation_height)
            columns[1] = next(pages)
            rows.append(columns)
            rows.extend(['', [continuation, fragment], *([''] * (len(columns) - 2))] for fragment in pages)
    table = LongTable(rows, colWidths=widths, repeatRows=1, style=[
        ('BACKGROUND', (0, 0), (-1, 0), navy), ('ROWBACKGROUNDS', (0, 1), (-1, -1), [white, HexColor('#F2F7F7')]),
        ('GRID', (0, 0), (-1, -1), 0.4, line), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), cell_padding), ('BOTTOMPADDING', (0, 0), (-1, -1), cell_padding),
        ('LEFTPADDING', (0, 0), (0, -1), 4), ('RIGHTPADDING', (0, 0), (0, -1), 4),
    ])
    expiry = date.fromisoformat(validity_date(issued_on, valid_until)).strftime('%d/%m/%Y')
    validity = (f'Hiệu lực {DEFAULT_VALIDITY_DAYS} ngày, đến {expiry}'
                if snapshot.get('auto_validity', not valid_until) else f'Hiệu lực đến {expiry}')
    if lang == 'en':
        validity = (f'Valid for {DEFAULT_VALIDITY_DAYS} days, until {expiry}'
                    if snapshot.get('auto_validity', not valid_until) else f'Valid until {expiry}')
    delivery_text = (snapshot.get('lead_time_en') if lang == 'en' else '') or lead_time
    delivery = f' {tr("Thời gian giao dự kiến", "Estimated delivery")} {literal(delivery_text)}.' if delivery_text else ''
    terms = [Spacer(1, 15), Paragraph(tr('Điều kiện báo giá', 'Quotation terms'), conditions_heading),
             Paragraph(f'{validity}.{delivery}', body)]
    if snapshot.get('quote_mode') == 'fee' and any(tier.get('additional_fees') for tier in tiers):
        terms.append(Paragraph(tr(SERVICE_TERMS, 'The manufacturing quotation excludes raw materials, excipients and '
                                  'primary and secondary packaging. Services apply as listed for each option. '
                                  'Fees included in or allocated to the unit price are not charged again. '
                                  'Pending fees are excluded from the total.'), body))
    elif snapshot.get('quote_mode') == 'fee':
        terms.append(Paragraph(tr(EXCLUSIONS, 'The pre-VAT manufacturing fee covers processing only. It excludes raw materials, '
                                  'excipients, primary and secondary packaging, testing, product registration, '
                                  'research and other incidental costs.'), body))
    if any(len(product['tiers']) > 1 for product in snapshot['products']):
        terms.append(Paragraph(tr('Mỗi mức số lượng của một quy cách là một phương án đặt hàng riêng.', 'Each quantity tier for a specification is a separate order option.'), body))
    if any(item['state'] == 'stored' for item in moq_breakdown):
        terms.append(Paragraph(tr('Vật tư mua dư đã thanh toán được lưu kho theo thỏa thuận. Khi tái đơn, phần còn đủ điều kiện sử dụng sẽ không bị tính tiền lần nữa.',
            'Paid surplus is held under the agreed storage terms. Reusable prepaid stock will not be charged again on repeat orders.'), body))
    if any(line.get('paid_draws') for tier in tiers for line in tier.get('lines',())):
        terms.append(Paragraph(tr('Đơn giá đã trừ phần vật tư lưu kho dự kiến sử dụng. Kho xác nhận lại khi chốt đơn.',
            'Prices already exclude the planned use of prepaid stock, subject to availability at order confirmation.'), body))
    if separate_moq:
        terms.append(Paragraph(tr('Khoản MOQ tính riêng đã được cộng vào thành tiền của phương án tương ứng.', 'Separately charged minimum order quantity (MOQ) fees are included in the corresponding total.'), body))
    if any(status['state'] == 'pending' for status in moq_breakdown):
        terms.append(Paragraph(tr('Khoản MOQ chờ xác nhận sẽ được báo sau khi chốt số lượng đặt hàng.', 'Pending MOQ charges will be quoted once the order quantity is confirmed.'), body))
    if any(tier.get('mold_fee') for tier in tiers):
        terms.append(Paragraph(tr('Phương án có phí khuôn đã cộng khoản phí một lần vào thành tiền.', 'Where applicable, the total includes the one-time tooling fee.'), body))
    if separate_fees:
        terms.append(Paragraph(tr('Phụ phí tính riêng đã được cộng vào thành tiền của phương án tương ứng.', 'The corresponding option total includes any separately charged service fees.'), body))
    closing = tr('Life Gift Việt Nam trân trọng cảm ơn Quý khách.', f'Thank you for considering {COMPANY_NAMES["en"]}.')
    if field(snapshot, 'terms'):
        terms.append(Paragraph(literal(field(snapshot, 'terms')) + '<br/>' + closing, conditions_text))
    else:
        terms[-1].keepWithNext = True
        terms.append(Paragraph(closing, body))
    content.extend((table, *terms))
    return content, decorate
