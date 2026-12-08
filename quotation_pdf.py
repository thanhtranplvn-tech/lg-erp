from datetime import date
from functools import lru_cache
from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock
from unicodedata import normalize

from products import today
from quotation_costing import DEFAULT_VALIDITY_DAYS, money, validity_date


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


def render(identity, version, snapshot, valid_until, lead_time, *, issued_on=None, demo=False):
    with FONT_LOCK:
        setup_fonts()
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer

    navy, teal, gold, line = map(HexColor, ('#0D223D', '#0A696C', '#B7924E', '#D4DFE1'))
    width, height = A4
    logo = ImageReader(str(LOGO))
    code = f'{"DEMO-BG" if demo else "BG"}-{identity:06d}'
    heading_text = 'THƯ BÁO GIÁ MẪU' if demo else 'THƯ BÁO GIÁ'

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
    fees = any(tier['balance_fee'] for product in snapshot['products'] for tier in product['tiers'])
    labels = ['STT', 'Sản phẩm và quy cách', 'ĐVT', 'Số lượng', 'Đơn giá gồm VAT']
    if fees:
        labels.append('Phí MOQ')
    labels.append('Thành tiền gồm VAT')
    rows = [[Paragraph(label, heading_number if index >= 3 else heading if index == 1 else heading_centered)
             for index, label in enumerate(labels)]]
    for sequence, product in enumerate(snapshot['products'], 1):
        detail = f'<b>{literal(product["name"])}</b><br/>{literal(product["specification"])}'
        if product['customer_note']:
            detail += '<br/><b>Ghi chú sản phẩm</b> ' + literal(product['customer_note'], compact=True)
        for tier in product['tiers']:
            specific = tier.get('customer_note', '')
            row_detail = detail + ('<br/><b>Riêng mức này</b> ' + literal(specific, compact=True) if specific else '')
            if tier.get('mold_fee'):
                row_detail += f'<br/><b>Phí khuôn một lần gồm VAT</b> {money(tier["mold_fee"])} đ'
            columns = [Paragraph(str(sequence), centered), Paragraph(row_detail, cell), Paragraph(literal(product['unit']), centered),
                       Paragraph(money(tier['quantity']), number),
                       Paragraph(money(tier['after_vat']) + f'<br/>VAT {product["vat"]}%', number)]
            if fees:
                columns.append(Paragraph(money(tier['balance_fee']) if tier['balance_fee'] else '—', number))
            rows.append(columns + [Paragraph(money(tier['total']), number)])
    widths = [28, 143, 37, 62, 83, 71, 85] if fees else [28, 190, 37, 65, 89, 100]
    table = LongTable(rows, colWidths=widths, repeatRows=1, style=[
        ('BACKGROUND', (0, 0), (-1, 0), navy), ('ROWBACKGROUNDS', (0, 1), (-1, -1), [white, HexColor('#F2F7F7')]),
        ('GRID', (0, 0), (-1, -1), 0.4, line), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LEFTPADDING', (0, 0), (0, -1), 4), ('RIGHTPADDING', (0, 0), (0, -1), 4),
    ])
    expiry = date.fromisoformat(validity_date(issued_on, valid_until)).strftime('%d/%m/%Y')
    validity = (f'Hiệu lực {DEFAULT_VALIDITY_DAYS} ngày, đến {expiry}'
                if snapshot.get('auto_validity', not valid_until) else f'Hiệu lực đến {expiry}')
    terms = [Spacer(1, 15), Paragraph('<b>Điều kiện báo giá</b>', body),
             Paragraph(f'{validity}. Thời gian giao dự kiến {literal(lead_time)}.', body)]
    if any(len(product['tiers']) > 1 for product in snapshot['products']):
        terms.append(Paragraph('Mỗi mức số lượng của một sản phẩm là một phương án đặt hàng.', body))
    if fees:
        terms.append(Paragraph('Thành tiền từng phương án đã gồm khoản mua tối thiểu ở cột Phí MOQ.', body))
    if any(tier.get('mold_fee') for product in snapshot['products'] for tier in product['tiers']):
        terms.append(Paragraph('Phương án có phí khuôn đã cộng khoản phí một lần vào thành tiền.', body))
    if snapshot['terms']:
        terms.append(Paragraph(literal(snapshot['terms']), body))
    terms.append(Paragraph('Life Gift Việt Nam trân trọng cảm ơn Quý khách.', body))
    content.extend((table, KeepTogether(terms)))
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=37, rightMargin=37, topMargin=105, bottomMargin=78)
    document.build(content, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue()
