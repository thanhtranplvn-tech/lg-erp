import json
from decimal import Decimal
from html import escape

import quote_intake
import quotation_products as products
from quotation_costing import MAX_PRODUCTS, describe_number, money


def display_decimal(value):
    integer, separator, fractional = value.partition('.')
    return money(int(integer)) + (',' + fractional if separator else '')


def summary(intake):
    if not intake:
        return ''
    if 'products' in intake:
        return product_summary(intake)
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


def product_summary(intake):
    cards = []
    for index, item in enumerate(intake['products'], 1):
        values = item['values']
        tiers = []
        for amount in item['quantities']:
            quantities = [f'{money(amount)} {item["unit"]}']
            if item['unit'] == 'hộp':
                quantities.append(f'{money(amount * item["package_size"])} {item["package_unit"]}')
            if item['piece_unit'] == 'viên':
                quantities.append(f'{money(amount * item["pack_size"])} viên')
            if item['net_per_sale']:
                net = display_decimal(describe_number(Decimal(item['net_per_sale']) * amount))
                quantities.append(f'{net} {item["net_unit"]} tịnh')
            tiers.append(f'<li>{escape(" · ".join(quantities))}</li>')
        facts = [('Phạm vi', products.SCOPES[values['scope']]),
                 ('Bên cấp nguyên liệu', products.SUPPLY[values['materials']]),
                 ('Bên cấp bao bì', products.SUPPLY[values['packaging']]),
                 ('Vật tư khách cấp', values['supply_note']), ('Yêu cầu riêng', values['note'])]
        if values['scope'] == 'pack':
            facts += [('Lượng bán thành phẩm khách giao', ' '.join((values['bulk_amount'], values['bulk_unit'])).strip()),
                      ('Ngày giao bán thành phẩm', values['bulk_date'])]
        if item['mold']:
            facts.append(('Khuôn', 'Cần báo phí khuôn ép vỉ' if item['mold'] == 'fee' else 'KHVT xác nhận khuôn tương thích cỡ nang'))
        details = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in facts if value)
        cards.append(f'<article><h3>{index}. {escape(item["name"])}</h3><p>{escape(item["specification"])}</p>'
                     f'<ul>{"".join(tiers)}</ul><dl class="profile-fields">{details}</dl></article>')
    facts = [(label, intake['inputs'].get(key, '')) for key, label, _ in quote_intake.COMMON_INPUTS]
    common = ''.join(f'<div><dt>{label}</dt><dd>{escape(quote_intake.REQUEST_TYPES.get(value, value) if label == "Loại yêu cầu" else value)}</dd></div>'
                     for label, value in facts if value)
    return (f'<section class="panel quote-intake-summary"><h2>Phiếu đầu vào Kinh doanh</h2>'
            f'<dl class="profile-fields">{common}</dl>{"".join(cards)}</section>')


def product_editor(db, values):
    from quotation_views import text_input

    def entry(key, label, limit=20, *, kind='text', field=False):
        group = f' data-request-group="{key}"' if field else ''
        return (f'<label{group}><span data-request-label>{label}</span>'
                f'<input type="{kind}" maxlength="{limit}" data-request-field="{key}"></label>')

    def select(key, label, choices, *, field=False):
        group = f' data-request-group="{key}"' if field else ''
        options = ''.join(f'<option value="{escape(value)}">{escape(title)}</option>' for value, title in choices.items())
        return (f'<label{group}>{label}<select data-request-field="{key}">'
                f'<option value="">Chọn</option>{options}</select></label>')

    common = []
    for key, label, limit in quote_intake.COMMON_INPUTS:
        value = values.get(key, '')
        if key == 'intake_request_type':
            options = ''.join(f'<option value="{code}"{" selected" if code == value else ""}>{name}</option>'
                              for code, name in quote_intake.REQUEST_TYPES.items())
            common.append(f'<label>{label}<select name="{key}"><option value="">Chọn</option>{options}</select></label>')
        else:
            common.append(text_input(key, label, value, kind='date' if key == 'intake_required_delivery' else 'text',
                                     limit=limit, required=False))
    available_presets = products.presets(db)
    config = dict(forms=products.FORMS, packages=products.PACKAGES, presets=available_presets,
                  maximum=MAX_PRODUCTS, seed=values.get('product', ''))
    presets = ''.join(f'<option value="{key}">{escape(preset["label"])}</option>' for key, preset in available_presets.items())
    basics = (entry('name', 'Tên sản phẩm / SKU', 140)
              + select('kind', 'Dạng sản phẩm', {key: row[0] for key, row in products.FORMS.items()})
              + select('scope', 'Phạm vi gia công', products.SCOPES)
              + select('package', 'Kiểu đóng gói', products.PACKAGES)
              + select('sale', 'Đơn vị bán', {'box': 'Hộp', 'pack': 'Bao bì trực tiếp'}))
    capsule = select('capsule', 'Cỡ nang', {value: value for value in products.CAPSULES}, field=True)
    shape = select('shape', 'Hình viên', {value: value for value in products.SHAPES}, field=True)
    coating = select('coating', 'Lớp bao', products.COATINGS, field=True)
    strip = select('strip', 'Khuôn vỉ PVC/Alu', {value: f'{value} viên/vỉ' for value in products.STRIPS}, field=True)
    counts = (entry('net', 'Định lượng tịnh', field=True) + entry('per_pack', 'Số viên mỗi bao bì', field=True)
              + entry('per_box', 'Số bao bì/hộp', field=True) + entry('tablets_box', 'Số viên/hộp', field=True)
              + entry('lot', 'Số lượng lô đầu', 10) + entry('alternatives', 'Mức báo riêng (ví dụ 3000 5000)', 64))
    extras = ''.join(f'<label class="quote-check"><input type="checkbox" value="{key}" data-request-extra>{label}</label>'
                     for key, label in products.TEA_EXTRAS.items())
    return f"""<fieldset data-quote-products hidden disabled>
<textarea hidden data-request-config>{escape(json.dumps(config, ensure_ascii=False))}</textarea>
<input type="hidden" name="quotation_products" value="{escape(values.get('quotation_products', ''))}">
<div class="profile-fields">{''.join(common)}</div>
<div class="panel-heading"><h2>Sản phẩm và quy cách</h2><button type="button" data-request-add>Thêm sản phẩm</button></div>
<div data-request-items></div><p class="alert" data-request-error role="alert" hidden></p>
<template data-request-template><section class="panel" data-request-item>
<div class="panel-heading"><h3 data-request-title></h3><div class="filters">
<button type="button" class="secondary" data-request-copy>Sao chép quy cách</button>
<button type="button" class="secondary" data-request-remove>Bỏ dòng</button></div></div>
<div class="profile-fields">{basics}{capsule}{shape}{coating}{strip}{counts}</div>
<p class="subtle" role="status" data-request-total></p>
<div data-request-group="extras" class="profile-fields">{extras}</div>
<div class="profile-fields" data-request-group="bulk">
{entry('bulk_amount', 'Lượng bán thành phẩm khách giao')}{entry('bulk_unit', 'ĐVT bán thành phẩm', 16)}
{entry('bulk_date', 'Ngày dự kiến giao bán thành phẩm', kind='date')}</div>
<div class="profile-fields">{select('materials', 'Bên cấp nguyên liệu', products.SUPPLY)}
{select('packaging', 'Bên cấp bao bì', products.SUPPLY)}</div>
<details class="action-panel"><summary>Mẫu quy cách và yêu cầu riêng</summary><div class="profile-fields">
<label>Mẫu quy cách<select data-request-preset><option value="">Chọn mẫu</option>{presets}</select></label>
<label>Chi tiết vật tư khách cấp<textarea data-request-field="supply_note" maxlength="280"></textarea></label>
<label>Công thức, mẫu hoặc yêu cầu riêng<textarea data-request-field="note" maxlength="350"></textarea></label>
</div></details></section></template></fieldset>"""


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
