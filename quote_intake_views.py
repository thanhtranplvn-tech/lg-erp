from html import escape

import quote_intake
from quotation_costing import money


def display_decimal(value):
    integer, separator, fractional = value.partition('.')
    return money(int(integer)) + (',' + fractional if separator else '')


def summary(intake):
    if not intake:
        return ''
    values = intake['inputs']
    unit = escape(values['intake_sale_unit'])
    inner = escape(values['intake_inner_unit'])
    net = f' · <strong>{display_decimal(intake["net_kg"])} kg tịnh</strong>' if intake['net_kg'] else ''
    alternate = ''
    if intake['alternatives']:
        quantities = ', '.join(money(amount) for amount in intake['alternatives'])
        alternate = f'<p>Mức số lượng báo riêng {quantities} {unit}</p>'
    source = quote_intake.SUPPLY
    ask = quote_intake.REQUEST_TYPES.get(values['intake_request_type'], '')
    details = [(label.removeprefix('Đơn vị '), values[key]) for key, label, _ in quote_intake.INPUTS
               if key in ('intake_contact', 'intake_dosage_form', 'intake_formula', 'intake_market',
                          'intake_material_note', 'intake_delivery_note', 'intake_services')]
    details[:0] = [('Loại yêu cầu', ask), ('Ngày khách cần hàng', values['intake_required_delivery'])]
    facts = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in details if value)
    return f"""<section class="panel quote-intake-summary"><h2>Phiếu đầu vào Kinh doanh</h2>
<p>Lô đầu <strong>{money(intake['lot'])} {unit}</strong> × {money(intake['pack_size'])} {inner}/{unit}
= <strong>{money(intake['direct_quantity'])} {inner}</strong>{net}</p>
<p class="subtle">Quy đổi lý thuyết trước hao hụt. R&amp;D xác nhận định mức dùng để tính giá.</p>{alternate}
<dl class="profile-fields"><div><dt>Nguyên liệu</dt><dd>{source[values['intake_material_source']]}</dd></div>
<div><dt>Bao bì</dt><dd>{source[values['intake_packaging_source']]}</dd></div>{facts}</dl></section>"""


def editor(values):
    from quotation_views import text_input

    select_options = {'intake_material_source': quote_intake.SUPPLY, 'intake_packaging_source': quote_intake.SUPPLY,
                      'intake_request_type': quote_intake.REQUEST_TYPES}
    parts = {}
    for key, label, limit in quote_intake.INPUTS:
        current = values.get(key, '')
        if key in select_options:
            options = ''.join(f'<option value="{choice}"{" selected" if choice == current else ""}>{title}</option>'
                              for choice, title in select_options[key].items())
            parts[key] = f'<label>{label}<select name="{key}"><option value="">Chọn</option>{options}</select></label>'
        else:
            parts[key] = text_input(key, label, current, kind='date' if key == 'intake_required_delivery' else 'text',
                                    limit=limit, required=False)
    quantity_fields = ''.join(parts[key] for key, _, _ in quote_intake.INPUTS[:6])
    other_fields = ''.join(parts[key] for key, _, _ in quote_intake.INPUTS[9:])
    opened = ' open' if any(values.get(key) for key, _, _ in quote_intake.INPUTS) else ''
    return f"""<details class="action-panel" data-quote-intake{opened}><summary>Phiếu đầu vào và quy đổi cho KHVT – Kho</summary>
<div class="profile-fields">{quantity_fields}{parts['intake_material_source']}{parts['intake_packaging_source']}
{parts['intake_required_delivery']}</div>
<p class="subtle">Nhập các mức báo riêng dưới dạng số, cách nhau bằng khoảng trắng.</p>
<p data-intake-conversion role="status" hidden></p>
<details class="action-panel"><summary>Thông tin sản phẩm, công thức và giao hàng</summary>
<div class="profile-fields">{other_fields}</div></details></details><script src="/quotation-intake.js" defer></script>"""
