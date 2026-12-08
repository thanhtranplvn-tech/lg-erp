import json
from datetime import date
from decimal import Decimal
from html import escape

import quote_intake
import quotation_briefs as briefs
import quotation_products as products
from quotation_costing import MAX_COMPONENTS, MAX_PRODUCTS, describe_number, money


def display_decimal(value):
    integer, separator, fractional = value.partition('.')
    return money(int(integer)) + (',' + fractional if separator else '')


def display_date(value):
    if not value:
        return ''
    try:
        return date.fromisoformat(value).strftime('%d/%m/%Y')
    except ValueError:
        return value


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
    details[:0] = [('Loại yêu cầu', ask), ('Ngày khách cần hàng', display_date(values['intake_required_delivery']))]
    facts = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in details if value)
    return f"""<section class="panel quote-intake-summary"><h2>Phiếu đầu vào Kinh doanh</h2>
<p>Lô đầu <strong>{money(intake['lot'])} {unit}</strong> × {money(intake['pack_size'])} {inner}/{unit}
= <strong>{money(intake['direct_quantity'])} {inner}</strong>{net}</p>
<p class="subtle">Quy đổi lý thuyết trước hao hụt. R&amp;D xác nhận định mức dùng để tính giá.</p>{alternate}
<dl class="profile-fields"><div><dt>Nguyên liệu</dt><dd>{source[values['intake_material_source']]}</dd></div>
<div><dt>Bao bì</dt><dd>{source[values['intake_packaging_source']]}</dd></div>{facts}</dl></section>"""


def material_summary(values):
    rows = []
    for row in values.get('material_requests', ()):
        label = f'{row["code"]} · {row["label"]}' if row.get('code') else f'{row["label"]} · Chưa chọn mã danh mục'
        info = [briefs.MATERIAL_KINDS[row['kind']], products.SUPPLY[row['supplier']]]
        if row['amount']:
            info.append(f'Dự kiến {display_decimal(row["amount"])} {row["unit"]}')
        if row['expected_date']:
            info.append(f'Giao vật tư {display_date(row["expected_date"])}')
        if row['evidence']:
            info.append(f'Tài liệu {row["evidence"]}')
        if row['requirement']:
            info.append(row['requirement'])
        rows.append(f'<li><strong>{escape(label)}</strong><span>{escape(" · ".join(info))}</span></li>')
    return '<h4>Vật tư theo yêu cầu của khách</h4><ul class="quote-requested-materials">' + ''.join(rows) + '</ul>' if rows else ''


def product_summary(intake):
    cards = []
    for item in intake['products']:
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
            tiers.append(f'<li><strong>{escape(quantities[0])}</strong>'
                         f'<span>{escape(" · ".join(quantities[1:]))}</span></li>')
        facts = [('Phạm vi', products.SCOPES[values['scope']]),
                 ('Bên cấp nguyên liệu', products.SUPPLY[values['materials']]),
                 ('Bên cấp bao bì', products.SUPPLY[values['packaging']]),
                 ('Vật tư khách cấp', values['supply_note']), ('Yêu cầu riêng', values['note'])]
        if values.get('formula_source'):
            facts.append(('Nguồn công thức', briefs.FORMULA_SOURCES[values['formula_source']]))
            facts.extend((label, values.get(key, '')) for key, label, _ in briefs.BRIEF_FIELDS)
        if values['scope'] == 'pack':
            facts += [('Lượng bán thành phẩm khách giao', ' '.join((values['bulk_amount'], values['bulk_unit'])).strip()),
                      ('Ngày giao bán thành phẩm', display_date(values['bulk_date']))]
        if item['mold']:
            facts.append(('Khuôn', 'Cần báo phí khuôn ép vỉ' if item['mold'] == 'fee' else 'KHVT xác nhận khuôn tương thích cỡ nang'))
        details = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in facts if value)
        missing = briefs.items_to_confirm(values, intake['inputs'].get('intake_request_type'))
        readiness = f'<p class="quote-intake-note"><strong>Cần làm rõ</strong> · {escape(", ".join(missing))}</p>' if missing else ''
        material_count = len(values.get('material_requests', ()))
        caption = 'Công thức và quy cách bao bì'
        if material_count:
            caption += f' · {material_count} dòng vật tư'
        cards.append(f'<article class="quote-product-readout"><h3>{escape(item["name"])}</h3>'
                     f'<p class="quote-product-spec">{escape(item["specification"])}</p>'
                     f'<ul class="quote-quantity-readout" aria-label="Các mức số lượng">{"".join(tiers)}</ul>{readiness}'
                     f'<details class="quote-product-details"><summary>{caption}</summary>'
                     f'<dl class="profile-fields">{details}</dl>{material_summary(values)}</details></article>')
    common = []
    for key, label, _ in quote_intake.COMMON_INPUTS:
        value = intake['inputs'].get(key, '')
        if key == 'intake_request_type':
            value = quote_intake.REQUEST_TYPES.get(value, value)
        elif key == 'intake_required_delivery':
            value = display_date(value)
        if value:
            common.append(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>')
    common_fields = f'<dl class="profile-fields quote-intake-facts">{"".join(common)}</dl>' if common else ''
    missing_common = [label for key, label in (('intake_request_type', 'Loại yêu cầu'),
                      ('intake_market', 'Thị trường'), ('intake_required_delivery', 'Ngày khách cần hàng'))
                      if not intake['inputs'].get(key)]
    has_brief = any('formula_source' in item['values'] for item in intake['products'])
    review = (f'<p class="quote-intake-note"><strong>Cần làm rõ thông tin chung</strong> · {", ".join(missing_common)}</p>'
              if has_brief and missing_common else '')
    return (f'<section class="panel quote-intake-summary"><h2>Phiếu đầu vào Kinh doanh</h2>'
            f'{common_fields}{review}{"".join(cards)}</section>')


def product_editor(db, values):
    from quotation_views import text_input

    def entry(key, label, limit=20, *, kind='text', field=False, inputmode=''):
        group = f' data-request-group="{key}"' if field else ''
        keyboard = f' inputmode="{inputmode}"' if inputmode else ''
        return (f'<label{group}><span data-request-label>{label}</span>'
                f'<input type="{kind}"{keyboard} maxlength="{limit}" data-request-field="{key}"></label>')

    def select(key, label, choices, *, field=False):
        group = f' data-request-group="{key}"' if field else ''
        options = ''.join(f'<option value="{escape(value)}">{escape(title)}</option>' for value, title in choices.items())
        return (f'<label{group}><span data-request-label>{label}</span><select data-request-field="{key}">'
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
                  maximum=MAX_PRODUCTS, material_limit=MAX_COMPONENTS, max_input=products.MAX_INPUT,
                  catalog_url=briefs.CATALOG_URL, seed=values.get('product', ''))
    group_labels = {key: form[0] for key, form in products.FORMS.items()} | {'saved': 'Mẫu từ báo giá đã duyệt'}
    groups = {key: [] for key in group_labels}
    for key, preset in available_presets.items():
        group = 'saved' if key.startswith('saved-') else preset['kind']
        groups[group].append(f'<option value="{escape(key)}">{escape(preset["label"])}</option>')
    presets = ''.join(f'<optgroup label="{escape(group_labels[group])}">{"".join(options)}</optgroup>'
                      for group, options in groups.items() if options)
    basics = (entry('name', 'Tên sản phẩm / SKU', 140)
              + entry('variant', 'Tên quy cách hoặc phương án (nếu có)', 100)
              + f'<label>Mẫu quy cách<select data-request-preset><option value="">Chọn mẫu (không bắt buộc)</option>{presets}</select></label>'
              + select('kind', 'Dạng sản phẩm', {key: row[0] for key, row in products.FORMS.items()})
              + select('scope', 'Phạm vi gia công', products.SCOPES)
              + select('package', 'Bao bì trực tiếp', products.PACKAGES)
              + select('sale', 'Đơn vị bán', {'box': 'Hộp', 'pack': 'Bao bì trực tiếp'}))
    capsule = select('capsule', 'Cỡ nang', {value: value for value in products.CAPSULES}, field=True)
    shape = select('shape', 'Hình viên', {value: value for value in products.SHAPES}, field=True)
    coating = select('coating', 'Lớp bao', products.COATINGS, field=True)
    strip = select('strip', 'Quy cách vỉ', products.CAPSULE_BLISTER_OPTIONS, field=True)
    counts = (entry('net', 'Định lượng tịnh', field=True, inputmode='decimal')
              + entry('pill_mg', 'Khối lượng tịnh (mg/viên, nếu có)', field=True, inputmode='decimal')
              + entry('per_pack', 'Số viên mỗi bao bì', field=True, inputmode='numeric')
              + entry('per_box', 'Số bao bì/hộp', field=True, inputmode='numeric')
              + entry('blisters_box', 'Số vỉ/hộp', field=True, inputmode='numeric')
              + entry('lot', 'Số lượng lô đầu', 10, inputmode='numeric')
              + entry('alternatives', 'Mức số lượng khác, cách nhau bằng khoảng trắng', 64))
    extras = ''.join(f'<label class="quote-check"><input type="checkbox" value="{key}" data-request-extra>{label}</label>'
                     for key, label in products.TEA_EXTRAS.items())
    brief_fields = {key: entry(key, label, limit) for key, label, limit in briefs.BRIEF_FIELDS}
    material_kinds = ''.join(f'<option value="{key}">{value}</option>' for key, value in briefs.MATERIAL_KINDS.items())
    material_suppliers = ''.join(f'<option value="{key}">{value}</option>' for key, value in products.SUPPLY.items())
    return f"""<fieldset data-quote-products hidden disabled>
<textarea hidden data-request-config>{escape(json.dumps(config, ensure_ascii=False))}</textarea>
<input type="hidden" name="quotation_products" value="{escape(values.get('quotation_products', ''))}">
<datalist id="quote-request-material-options"></datalist>
<div class="profile-fields">{''.join(common)}</div>
<div class="panel-heading"><h2>Sản phẩm và quy cách</h2><button type="button" data-request-add>Thêm dòng sản phẩm</button></div>
<p class="subtle">Mỗi dòng là một sản phẩm và một quy cách. Nếu cần báo nhiều quy cách cho cùng một sản phẩm, hãy sao chép dòng rồi đặt tên phương án và nhập số lượng tương ứng.</p>
<div data-request-items></div><p class="alert" data-request-error role="alert" hidden></p>
<template data-request-template><section class="panel" data-request-item>
<div class="panel-heading"><h3 data-request-title></h3><div class="filters">
<button type="button" class="secondary" data-request-copy>Sao chép dòng</button>
<button type="button" class="secondary" data-request-remove>Bỏ dòng</button></div></div>
<div class="profile-fields">{basics}{capsule}{shape}{coating}{strip}{counts}</div>
<input type="hidden" data-request-field="tablets_box" disabled>
<p class="subtle">Có thể dùng dấu phẩy hoặc dấu chấm để nhập phần thập phân của định lượng.</p>
<p class="subtle" role="status" data-request-blister-total hidden></p>
<p class="subtle" role="status" data-request-total></p>
<div data-request-group="extras" class="profile-fields">{extras}</div>
<div class="profile-fields" data-request-group="bulk">
{entry('bulk_amount', 'Lượng bán thành phẩm khách giao')}{entry('bulk_unit', 'ĐVT bán thành phẩm', 16)}
{entry('bulk_date', 'Ngày dự kiến giao bán thành phẩm', kind='date')}</div>
<div class="profile-fields">{select('materials', 'Bên cấp nguyên liệu', products.SUPPLY)}
{select('packaging', 'Bên cấp bao bì', products.SUPPLY)}</div>
<details class="action-panel" open><summary>Công thức, mẫu chuẩn và bao bì</summary><div class="profile-fields">
{select('formula_source', 'Nguồn công thức', briefs.FORMULA_SOURCES)}{brief_fields['formula_ref']}
{brief_fields['bb1']}{brief_fields['bb2']}
{entry('outer_packaging', 'Bao bì ngoài như thùng hoặc kiện (nếu có)', 120)}
{entry('outer_quantity', 'Số đơn vị bán mỗi thùng hoặc kiện (nếu có)', 7, inputmode='numeric')}
<label>Công dụng dự kiến, mùi vị, thành phần mong muốn hoặc mẫu chuẩn
<textarea data-request-field="note" maxlength="350"></textarea></label>
{brief_fields['registration']}
</div></details>
<section class="quote-request-material-list">
<div class="panel-heading"><h4>Vật tư theo yêu cầu của khách</h4>
<button type="button" class="secondary" data-request-add-material>Thêm dòng vật tư</button></div>
<p class="subtle">Chọn mã từ danh mục hoặc nhập tên. Ghi rõ bên cấp và lượng dự kiến nếu khách đã xác nhận.</p>
<div data-request-materials></div></section>
<details class="action-panel"><summary>Giá mục tiêu và thông tin bổ sung</summary><div class="profile-fields">
{brief_fields['target_price']}{brief_fields['pending_evidence']}
<label>Ghi chú chung về vật tư khách cấp<textarea data-request-field="supply_note" maxlength="280"></textarea></label>
</div></details></section></template>
<template data-request-material-template><div class="record quote-request-material" data-request-material>
<div class="profile-fields">
<label>Mã hoặc tên vật tư<input data-material-field="label" list="quote-request-material-options" maxlength="{briefs.MATERIAL_LABEL_LIMIT}" required></label>
<label>Nhóm vật tư<select data-material-field="kind">{material_kinds}</select></label>
<label>Bên cấp vật tư<select data-material-field="supplier">{material_suppliers}</select></label>
<label>Số lượng dự kiến<input data-material-field="amount" inputmode="decimal" maxlength="20"></label>
<label>Đơn vị vật tư<input data-material-field="unit" maxlength="24"></label>
<label>Ngày giao vật tư dự kiến<input data-material-field="expected_date" type="date"></label>
<label>Tài liệu chất lượng / tham chiếu<input data-material-field="evidence" maxlength="180"></label>
<label>Yêu cầu hoặc quy cách vật tư<input data-material-field="requirement" maxlength="260"></label>
</div><button type="button" class="secondary" data-request-remove-material>Bỏ vật tư</button></div></template></fieldset>"""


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
