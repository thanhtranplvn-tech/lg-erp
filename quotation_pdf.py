from datetime import date
from functools import lru_cache
from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock
from unicodedata import normalize

from products import today
from quotation_tariff import EXCLUSIONS
from quotation_costing import COMPONENT_GROUPS, DEFAULT_VALIDITY_DAYS, money, validity_date


LOGO = Path(__file__).with_name('life-gift-logo.jpg')
COMPANY_NAME = 'CÔNG TY TNHH DƯỢC PHẨM LIFE GIFT VIỆT NAM'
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


def moq_lines(tier):
    details = []
    for key, label in MOQ_GROUPS:
        status = tier.get(key)
        if not status:
            continue
        state = status['state']
        amount = status['amount']
        value = f' {money(amount)} đ' if state != 'pending' and amount else ''
        details.append(f'<b>{label}</b><br/>{FEE_STATES[state]}{value}')
    return '<br/>'.join(details)


def description_pages(paragraph, width, height, continuation_height):
    while paragraph.wrap(width, height)[1] > height:
        head, paragraph = paragraph.split(width, height)
        yield head
        height = continuation_height
    yield paragraph


def render(identity, version, snapshot, valid_until, lead_time, *, issued_on=None, demo=False, draft=False):
    with FONT_LOCK:
        setup_fonts()
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer

    navy, teal, gold, line = map(HexColor, ('#0D223D', '#0A696C', '#B7924E', '#D4DFE1'))
    width, height = A4
    side_margin, top_margin, bottom_margin = 37, 105, 78
    frame_padding, cell_padding = 6, 6
    body_width = width - 2 * (side_margin + frame_padding)
    body_height = height - top_margin - bottom_margin - 2 * frame_padding
    logo = ImageReader(str(LOGO))
    code = f'{"DEMO-BG" if demo else "BG"}-{identity:06d}'
    heading_text = 'THƯ BÁO GIÁ MẪU' if demo else 'THƯ BÁO GIÁ'

    if snapshot.get('quote_mode') == 'fee':
        heading_text = 'THƯ BÁO PHÍ GIA CÔNG'
    if draft:
        heading_text += ' · BẢN NHÁP'

    def decorate(canvas, doc):
        canvas.setTitle(f'{code} · {heading_text} Life Gift Việt Nam')
        canvas.setAuthor(COMPANY_NAME)
        canvas.drawImage(logo, 37, height - 78, 138, 44, preserveAspectRatio=True, anchor='w', mask='auto')
        canvas.setFillColor(navy)
        canvas.setFont('LifeGiftSerifBold', 10)
        canvas.drawRightString(width - 37, height - 44, COMPANY_NAME)
        canvas.setFont('LifeGiftSerif', 8.5)
        canvas.drawRightString(width - 37, height - 57, f'Mã số thuế {TAX_ID}  ·  Điện thoại {PHONE}')
        canvas.drawRightString(width - 37, height - 70, f'{EMAIL}  ·  {WEBSITE}')
        if doc.page > 1:
            canvas.drawRightString(width - 37, height - 95, f'{code} · Phiên bản {version}')
        if demo:
            canvas.setFont('LifeGiftSerifBold', 8.5)
            canvas.drawString(37, height - 95, 'DEMO · DỮ LIỆU MINH HỌA')
        canvas.setStrokeColor(gold)
        canvas.line(37, height - 83, width - 37, height - 83)
        canvas.setStrokeColor(teal)
        canvas.line(37, 66, width - 37, 66)
        canvas.setFillColor(teal)
        canvas.setFont('LifeGiftSerifBold', 8)
        office_x = width / 2 + 11
        canvas.drawString(37, 53, 'NHÀ MÁY')
        canvas.drawString(office_x, 53, 'VĂN PHÒNG KINH DOANH')
        canvas.setFillColor(navy)
        canvas.setFont('LifeGiftSerif', 8)
        canvas.drawString(37, 41, 'Lô A3, Khu công nghiệp Cầu Tràm')
        canvas.drawString(37, 30, 'Xã Rạch Kiến, tỉnh Tây Ninh, Việt Nam')
        canvas.drawString(office_x, 41, 'Số 68, đường 24B, phường An Lạc')
        canvas.drawString(office_x, 30, 'TP. Hồ Chí Minh, Việt Nam')
        canvas.drawRightString(width - 37, 17, f'Trang {doc.page}')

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
        Paragraph(f'Tây Ninh, ngày {issued_on.day:02d} tháng {issued_on.month:02d} năm {issued_on.year}', right),
        Paragraph(heading_text, title),
        Paragraph(f'<b>Số {code}</b> · Phiên bản {version}', body),
        Paragraph(f'<b>Kính gửi</b> {literal(snapshot["customer"])}', body),
    ]
    if snapshot['address']:
        content.append(Paragraph(literal(snapshot['address']), body))
    content.append(Paragraph('Life Gift Việt Nam trân trọng gửi Quý khách báo giá gia công theo quy cách và số lượng dưới đây.', body))
    content.append(Paragraph('Đơn vị tiền tệ VNĐ', right))
    tiers = [tier for product in snapshot['products'] for tier in product['tiers']]
    moq_breakdown = [tier[key] for tier in tiers for key, _ in MOQ_GROUPS if tier.get(key)]
    separate_moq = any(tier['balance_fee'] for tier in tiers)
    separate_fees = any(fee['state'] == 'separate' for tier in tiers for fee in tier.get('additional_fees', ()))
    show_moq = bool(moq_breakdown) or separate_moq
    labels = ['STT', 'Sản phẩm và quy cách', 'ĐVT', 'Số lượng', 'Đơn giá gồm VAT']
    if show_moq:
        labels.append('MOQ nguyên liệu và bao bì' if moq_breakdown else 'Phí MOQ')
    labels.append('Thành tiền gồm VAT')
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
        detail = f'<b>{literal(product["name"], compact=True)}</b><br/>{literal(product["specification"], compact=True)}'
        for tier_index, tier in enumerate(product['tiers']):
            row_detail = detail
            if snapshot.get('quote_mode') == 'fee':
                row_detail += (f'<br/>Phí gia công {money(tier["rate"])} đ/{literal(tier["labor_unit"])}'
                               f' · {money(tier["before_vat"])} đ/{literal(product["unit"])} trước VAT')
            if tier_index == 0 and product['customer_note']:
                row_detail += '<br/><b>Ghi chú cho quy cách</b> ' + literal(product['customer_note'], compact=True)
            if snapshot.get('quote_mode') == 'full':
                included = ['gia công']
                for line_item in tier['lines']:
                    if line_item.get('company_used') == '0':
                        continue
                    group = COMPONENT_GROUPS.get(line_item.get('group'))
                    label = group[0] if group else ('Nguyên liệu' if line_item['kind'] == 'material' else 'Bao bì')
                    if label not in included:
                        included.append(label)
                row_detail += (f'<br/>{money(tier["before_vat"])} đ/{literal(product["unit"])} trước VAT.'
                               + '<br/>Đơn giá bao gồm: ' + ', '.join(included) + '.')
            specific = tier.get('customer_note', '')
            if specific:
                row_detail += '<br/><b>Riêng mức này</b> ' + literal(specific, compact=True)
            if tier.get('mold_fee'):
                row_detail += f'<br/><b>Phí khuôn một lần gồm VAT</b> {money(tier["mold_fee"])} đ'
            for fee in tier.get('additional_fees', ()):
                label = literal(fee['label'], compact=True)
                state = fee['state']
                amount = f' {money(fee["amount"])} đ' if state in ('separate', 'allocate') else ''
                row_detail += f'<br/><b>{label}</b> {FEE_STATES[state]}{amount}'
            columns = [Paragraph(str(sequence), centered), Paragraph(row_detail, cell), Paragraph(literal(product['unit']), centered),
                       Paragraph(money(tier['quantity']), number),
                       Paragraph(money(tier['after_vat']) + f'<br/>VAT {literal(product["vat"])}%', number)]
            if show_moq:
                breakdown = moq_lines(tier)
                if breakdown:
                    columns.append(Paragraph(breakdown, cell))
                else:
                    columns.append(Paragraph(money(tier['balance_fee']) if tier['balance_fee'] else '—', number))
            columns.append(Paragraph(money(tier['total']), number))
            description_width = inner_widths[1]
            if columns[1].wrap(description_width, row_height)[1] <= row_height:
                rows.append(columns)
                continue
            # Split exceptionally long descriptions without relying on ReportLab's newer splitInRow option.
            continuation = Paragraph(f'<b>Tiếp mức {money(tier["quantity"])} {literal(product["unit"])}</b>'
                                     f' · STT {sequence}', cell)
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
    delivery = f' Thời gian giao dự kiến {literal(lead_time)}.' if lead_time else ''
    terms = [Spacer(1, 15), Paragraph('Điều kiện báo giá', conditions_heading),
             Paragraph(f'{validity}.{delivery}', body)]
    if snapshot.get('quote_mode') == 'fee':
        terms.append(Paragraph(EXCLUSIONS, body))
    if any(len(product['tiers']) > 1 for product in snapshot['products']):
        terms.append(Paragraph('Mỗi mức số lượng của một quy cách là một phương án đặt hàng riêng.', body))
    if separate_moq:
        terms.append(Paragraph('Khoản MOQ tính riêng đã được cộng vào thành tiền của phương án tương ứng.', body))
    if any(status['state'] == 'pending' for status in moq_breakdown):
        terms.append(Paragraph('Khoản MOQ chờ xác nhận sẽ được báo sau khi chốt số lượng đặt hàng.', body))
    if any(tier.get('mold_fee') for tier in tiers):
        terms.append(Paragraph('Phương án có phí khuôn đã cộng khoản phí một lần vào thành tiền.', body))
    if separate_fees:
        terms.append(Paragraph('Phụ phí tính riêng đã được cộng vào thành tiền của phương án tương ứng.', body))
    closing = 'Life Gift Việt Nam trân trọng cảm ơn Quý khách.'
    if snapshot['terms']:
        terms.append(Paragraph(literal(snapshot['terms']) + '<br/>' + closing, conditions_text))
    else:
        terms[-1].keepWithNext = True
        terms.append(Paragraph(closing, body))
    content.extend((table, *terms))
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=side_margin, rightMargin=side_margin,
                                 topMargin=top_margin, bottomMargin=bottom_margin)
    document.build(content, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue()
