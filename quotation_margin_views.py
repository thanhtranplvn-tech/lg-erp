from html import escape
from decimal import Decimal

from quotation_costing import describe_number, labor_basis, money, rounded, tier_profit
from quotation_margins import BASE_MARGIN, LABELS, fixed, percentages, has_actual_cost, losses


def pct(value):
    return '' if value is None else describe_number(value).replace('.', ',')


def editor(snapshot, values):
    rates = percentages(snapshot)
    sections = []
    has_markup = any('_markup_' in key for key in rates)
    group_help = ('Tỷ lệ nguyên liệu và bao bì cộng trên giá vốn. Vật tư có tỷ lệ riêng giữ nguyên.'
                  if has_markup else '')
    for i, product in enumerate(snapshot['products'], 1):
        inputs = []
        actual = has_actual_cost(snapshot, product)
        for key, label in LABELS.items():
            name = f'{key}_{i}'
            if name not in rates:
                continue
            value = escape(values.get(name, pct(rates[name])))
            chips = ''
            if key == 'labor_margin':
                chips = '<span class="margin-choices">' + ''.join(
                    f'<button type="button" data-margin="{v}">{v}%</button>' for v in (25, 28, 30)) + '</span>'
            attr = 'required'
            if key == 'labor_margin' and actual:
                label = 'Biên gia công mục tiêu'
                attr = 'placeholder="Giữ giá KHVT"'
            inputs.append(f'<div><label>{label} (%)<input inputmode="decimal" name="{name}" maxlength="10" '
                          f'data-saved="{pct(rates[name])}" value="{value}" {attr}></label>{chips}</div>')
        is_fixed = fixed(snapshot, product)
        rows = []
        for tier in product['tiers']:
            rate = tier.get('standard_rate', tier['rate'])
            qty = Decimal(tier.get('labor_quantity', str(tier['produced'])))
            unit = escape(tier.get('labor_unit', 'đơn vị'))
            if is_fixed:
                amount = (f'{money(rate)} → {money(tier["rate"])} đ/{unit}' if rate != tier['rate']
                          else f'Phí chuẩn {money(rate)} đ/{unit}')
                if 'labor_cost_total' in tier or 'director_fee' in tier:
                    cost = labor_basis(tier)
                    source = 'Vốn thực tế' if 'labor_cost_total' in tier else 'Vốn ước tính'
                    sale = tier.get('labor_sale', rounded(Decimal(tier['rate']) * qty))
                    achieved = format(Decimal(sale-cost)*100/sale,'.2f').replace('.', ',') + '%' if sale else '—'
                    amount += (f'<br>{source} {money(cost)} đ · Lãi gia công {money(sale-cost)} đ'
                               f' · Biên đạt {achieved}')
            else:
                sell = rounded(Decimal(rate) * qty * 100 / (100 - Decimal(product['labor_margin'])))
                amount = f'Giá vốn {money(rate)} đ/{unit} · Phí bán {money(sell)} đ/lô'
            lot = f'{money(tier["quantity"])} {escape(product["unit"])}'
            name = f'target_{tier["quantity"]}_{i}'
            extra = ''
            if name in rates:
                saved = pct(rates[name]) if rates[name] is not None else ''
                value = escape(values.get(name, saved))
                totals = tier_profit(product, tier)
                achieved = '—' if totals['margin'] is None else format(totals['margin'], '.2f').replace('.', ',') + '%'
                extra = (f'<span class="margin-result">Lãi {money(totals["profit"])} đ · {achieved}</span>'
                         f'<label class="margin-target">Biên tổng mục tiêu (%)<input inputmode="decimal" '
                         f'aria-label="Biên tổng sản phẩm {i} · {lot}" name="{name}" data-saved="{saved}" '
                         f'value="{value}" maxlength="8" placeholder="Theo cấu phần"></label>')
            if is_fixed:
                key = f'fee_{tier["quantity"]}_{i}'
                saved = str(rates[key] or '')
                value = escape(values.get(key,saved))
                extra += (f'<label class="margin-target">Chốt phí riêng (đ/{unit})'
                          f'<input inputmode="numeric" name="{key}" data-saved="{saved}" value="{value}" '
                          f'maxlength="14" placeholder="Tự tính"></label>')
            if tier.get('khvt'):
                key = f'omit_{tier["quantity"]}_{i}'
                checked = ' checked' if rates[key] else ''
                extra += (f'<label class="quote-check"><input type="checkbox" name="{key}" value="1" '
                          f'data-saved="{int(rates[key])}"{checked}>KHVT đề xuất · Bỏ mức này khỏi thư</label>')
            rows.append(f'<li><span><b>{lot}</b><br>{amount}</span>'
                        f'<span>Giá trước VAT <b>{money(tier["before_vat"])} đ/'
                        f'{escape(product["unit"])}</b></span>{extra}</li>')
        hint = (f'Biên gốc {BASE_MARGIN}% khi dùng vốn ước tính. Điều chỉnh giá bán giữ nguyên vốn KHVT đã trình. '
                'Nếu có vốn thực tế, xem lãi theo số tiền đã nhập.' if is_fixed else
                'Biên gia công tính trên giá bán từ chi phí gốc đã nhập.')
        if actual:
            hint = ('Để trống để giữ giá KHVT. Khi chọn tỷ lệ, từng lô có vốn thực tế sẽ tính giá từ số vốn đó, '
                    'làm tròn lên đến đồng. Lô chưa có vốn thực tế dùng vốn ước tính. Biên tổng là chỉ tiêu riêng.')
        if is_fixed:
            hint += ' Phí riêng ưu tiên hơn biên gia công của sản phẩm. Xóa giá riêng để tính lại theo biên.'
        sections.append(f'<fieldset><legend>{i}. {escape(product["name"])}</legend><p>{hint}</p>'
                        f'<div class="margin-fields">{"".join(inputs)}</div><ul>{"".join(rows)}</ul></fieldset>')
    target_help = ('<p class="margin-tip">Để trống biên tổng để tính theo từng cấu phần. Nhập 23 cho lô cần lãi 23%. '
                   'Mức này quyết định giá bán của riêng lô đó. Biên thực tế có thể cao hơn do làm tròn lên.</p>'
                   if any(name.startswith('target_') for name in rates) else '')
    adjusted = snapshot.get('director_pricing')
    reset = ('<button class="secondary" name="action" value="reset_margins" formnovalidate>Khôi phục giá chuẩn</button>'
             if adjusted else '')
    opened = ' open' if adjusted or values.get('margin_form') else ''
    return f"""<input type="hidden" name="margin_form" value="1">
<details class="margin-editor" data-margin-editor{opened}><summary>Điều chỉnh lợi nhuận cho báo giá này · Chọn mức gửi khách</summary>
<p>Biên gia công áp dụng cho từng sản phẩm. {group_help}</p>{target_help}
{''.join(sections)}
<div class="margin-buttons"><button name="action" value="adjust_margins">Tính lại và tạo PDF</button>{reset}</div>
<small>Giá mới chỉ chuyển cho Kinh doanh sau khi duyệt PDF.</small></details>
<p hidden role="status" class="alert" data-margin-dirty>Đã sửa giá, tỷ lệ hoặc mức gửi khách. Bấm Tính lại và tạo PDF trước khi duyệt.</p>
<script defer src="/quotation-margins.js"></script>"""


def loss_warning(snapshot, values):
    rows = losses(snapshot)
    if not rows:
        return ''
    lines = ''.join(f'<li>{escape(row)}</li>' for row in rows)
    return (f'<section class="alert"><strong>Phương án có lỗ</strong><ul>{lines}</ul>'
            f'<label>Lý do nội bộ nếu duyệt ngoại lệ<textarea name="loss_reason" maxlength="600">'
            f'{escape(values.get("loss_reason",""))}</textarea></label></section>')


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
