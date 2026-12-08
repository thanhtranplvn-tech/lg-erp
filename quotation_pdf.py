from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock
from unicodedata import normalize

from quotation_costing import money


LOGO = Path(__file__).with_name('life-gift-logo.jpg')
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


def render(identity, version, snapshot, valid_until, lead_time):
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

    def decorate(canvas, doc):
        canvas.setTitle(f'BG-{identity:06d} · Thư báo giá Life Gift Việt Nam')
        canvas.setAuthor('Life Gift Việt Nam')
        canvas.drawImage(logo, 37, height - 77, 138, 44, preserveAspectRatio=True, anchor='w', mask='auto')
        canvas.setFillColor(navy)
        canvas.setFont('LifeGiftSerifBold', 9)
        canvas.drawRightString(width - 37, height - 48, 'CÔNG TY TNHH SẢN XUẤT ĐẦU TƯ LIFE GIFT VIỆT NAM')
        if doc.page > 1:
            canvas.setFont('LifeGiftSerif', 8)
            canvas.drawRightString(width - 37, height - 65, f'BG-{identity:06d} · Phiên bản {version}')
        canvas.setStrokeColor(gold)
        canvas.line(37, height - 82, width - 37, height - 82)
        canvas.setStrokeColor(teal)
        canvas.line(37, 39, width - 37, 39)
        canvas.setFont('LifeGiftSerif', 8)
        canvas.drawString(37, 25, 'lifegiftvietnam.com   |   info@lifegiftvietnam.com')
        canvas.drawRightString(width - 37, 25, f'Trang {doc.page}')

    body = ParagraphStyle('Body', fontName='LifeGiftSerif', fontSize=10, leading=14, spaceAfter=6, textColor=navy)
    title = ParagraphStyle('Title', parent=body, fontName='LifeGiftSerifBold', fontSize=23, leading=29,
                           alignment=TA_CENTER, spaceAfter=13, spaceBefore=7)
    right = ParagraphStyle('Right', parent=body, alignment=TA_RIGHT)
    cell = ParagraphStyle('Cell', parent=body, fontSize=8.8, leading=12, spaceAfter=0)
    number = ParagraphStyle('Number', parent=cell, alignment=TA_RIGHT)
    heading = ParagraphStyle('Th', parent=cell, fontName='LifeGiftSerifBold', textColor=white)

    def literal(value):
        return escape(normalize('NFC', value)).replace('\n', '<br/>')

    today = (datetime.now(timezone.utc) + timedelta(hours=7)).date()
    content = [
        Paragraph(f'Tây Ninh, ngày {today.day:02d} tháng {today.month:02d} năm {today.year}', right),
        Paragraph('THƯ BÁO GIÁ', title),
        Paragraph(f'<b>Số BG-{identity:06d}</b> · Phiên bản {version}', body),
        Paragraph(f'<b>Kính gửi</b> {literal(snapshot["customer"])}', body),
    ]
    if snapshot['address']:
        content.append(Paragraph(literal(snapshot['address']), body))
    content.append(Paragraph('Life Gift Việt Nam cảm ơn Quý khách đã quan tâm đến dịch vụ sản xuất. '
                             'Chúng tôi kính gửi Quý khách bảng giá theo yêu cầu.', body))
    content.append(Paragraph('Đơn vị tiền tệ VNĐ', right))
    fees = any(tier['balance_fee'] for product in snapshot['products'] for tier in product['tiers'])
    labels = ['STT', 'Sản phẩm và quy cách', 'ĐVT', 'Số lượng', 'Đơn giá gồm VAT']
    if fees:
        labels.append('Phí MOQ')
    labels.append('Thành tiền gồm VAT')
    rows = [[Paragraph(label, heading) for label in labels]]
    for sequence, product in enumerate(snapshot['products'], 1):
        detail = f'<b>{literal(product["name"])}</b><br/>{literal(product["specification"])}'
        if product['customer_note']:
            detail += '<br/>' + literal(product['customer_note'])
        for tier in product['tiers']:
            columns = [Paragraph(str(sequence), cell), Paragraph(detail, cell), Paragraph(literal(product['unit']), cell),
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
    expiry = date.fromisoformat(valid_until).strftime('%d/%m/%Y')
    terms = [Spacer(1, 15), Paragraph('<b>Điều kiện báo giá</b>', body),
             Paragraph(f'Hiệu lực đến {expiry}. Thời gian giao dự kiến {literal(lead_time)}.', body)]
    if any(len(product['tiers']) > 1 for product in snapshot['products']):
        terms.append(Paragraph('Mỗi mức số lượng của một sản phẩm là một phương án đặt hàng.', body))
    if fees:
        terms.append(Paragraph('Thành tiền từng phương án đã gồm khoản mua tối thiểu ở cột Phí MOQ.', body))
    if snapshot['terms']:
        terms.append(Paragraph(literal(snapshot['terms']), body))
    terms.append(Paragraph('Life Gift Việt Nam trân trọng cảm ơn Quý khách.', body))
    content.extend((table, KeepTogether(terms)))
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=37, rightMargin=37, topMargin=94, bottomMargin=51)
    document.build(content, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue()
