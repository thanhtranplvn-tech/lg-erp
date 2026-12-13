from html import escape
from decimal import Decimal

from quotation_costing import describe_number, money, rounded
from quotation_margins import BASE_MARGIN, LABELS, fixed, percentages


def pct(value):
    return describe_number(value).replace('.', ',')


def editor(snapshot, values):
    rates = percentages(snapshot)
    sections = []
    has_markup = any(not key.startswith('labor_margin_') for key in rates)
    group_help = ('Tỷ lệ nguyên liệu và bao bì cộng trên giá vốn. Vật tư có tỷ lệ riêng giữ nguyên.'
                  if has_markup else '')
    for i, product in enumerate(snapshot['products'], 1):
        inputs = []
        for key, label in LABELS.items():
            name = f'{key}_{i}'
            if name not in rates:
                continue
            value = escape(values.get(name, pct(rates[name])))
            chips = ''
            if key == 'labor_margin':
                chips = '<span class="margin-choices">' + ''.join(
                    f'<button type="button" data-margin="{v}">{v}%</button>' for v in (25, 28, 30)) + '</span>'
            inputs.append(f'<div><label>{label} (%)<input inputmode="decimal" name="{name}" maxlength="10" '
                          f'data-saved="{pct(rates[name])}" value="{value}" required></label>{chips}</div>')
        is_fixed = fixed(snapshot, product)
        rows = []
        for tier in product['tiers']:
            rate = tier.get('standard_rate', tier['rate'])
            qty = Decimal(tier.get('labor_quantity', str(tier['produced'])))
            unit = escape(tier.get('labor_unit', 'đơn vị'))
            if is_fixed:
                amount = f'{money(rate)} → {money(tier["rate"])} đ/{unit}'
            else:
                sell = rounded(Decimal(rate) * qty * 100 / (100 - Decimal(product['labor_margin'])))
                amount = f'Giá vốn {money(rate)} đ/{unit} · Phí bán {money(sell)} đ/lô'
            rows.append(f'<li><span>{money(tier["quantity"])} {escape(product["unit"])}</span>'
                        f'<strong>{amount}</strong><span>Giá bán trước VAT <b>{money(tier["before_vat"])} đ/'
                        f'{escape(product["unit"])}</b></span></li>')
        hint = (f'Phí chuẩn → phí đang áp dụng. Biên gốc {BASE_MARGIN}% trên giá bán. '
                'ERP giữ giá chuẩn nếu không đổi tỷ lệ.' if is_fixed else
                'Biên gia công tính trên giá bán từ chi phí gốc đã nhập.')
        sections.append(f'<fieldset><legend>{i}. {escape(product["name"])}</legend><p>{hint}</p>'
                        f'<div class="margin-fields">{"".join(inputs)}</div><ul>{"".join(rows)}</ul></fieldset>')
    adjusted = snapshot.get('director_pricing')
    reset = ('<button class="secondary" name="action" value="reset_margins" formnovalidate>Khôi phục giá chuẩn</button>'
             if adjusted else '')
    opened = ' open' if adjusted or values.get('margin_form') else ''
    return f"""<input type="hidden" name="margin_form" value="1">
<details class="margin-editor" data-margin-editor{opened}><summary>Điều chỉnh lợi nhuận cho báo giá này</summary>
<p>Áp dụng cho mọi mức sản lượng của từng sản phẩm. {group_help}</p>
{''.join(sections)}
<div class="margin-buttons"><button name="action" value="adjust_margins">Tính lại và tạo PDF</button>{reset}</div>
<small>Giá mới chỉ chuyển cho Kinh doanh sau khi duyệt PDF.</small></details>
<p hidden role="status" class="alert" data-margin-dirty>Đã sửa tỷ lệ. Bấm Tính lại và tạo PDF trước khi duyệt.</p>
<script defer src="/quotation-margins.js"></script>"""


def log(db, identity, version, allow_pdf):
    rows = db.execute("""SELECT actor,changes,strftime('%d/%m/%Y %H:%M',created_at,'+7 hours')
                       FROM quotation_margin_history WHERE quotation_id=? AND version=? ORDER BY revision DESC""",
                      (identity, version)).fetchall()
    if not rows:
        return ''
    events = ''.join(f'<li><strong>{escape(actor)} · {stamp}</strong><br>{escape(changes)}</li>'
                     for actor, changes, stamp in rows)
    original = (f'<a href="/quotations/{identity}/approval-pdf/{version}?baseline=1" target="_blank" '
                'rel="noopener">Xem PDF gốc KT–NS đã kiểm tra</a>' if allow_pdf else '')
    return (f'<details class="action-panel"><summary>Lịch sử điều chỉnh giá · {len(rows)}</summary>'
            f'{original}<ul>{events}</ul></details>')
