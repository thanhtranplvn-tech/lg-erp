import json
from datetime import date
from decimal import Decimal
from html import escape

import quote_intake
import quotation_briefs as briefs
import quotation_products as products
from file_views import attachment_links
from records import MAX_ATTACHMENTS
from quotation_costing import FEE_KINDS, FEE_STATES, MAX_COMPONENTS, MAX_PRODUCTS, MAX_QUANTITY_LEVELS, describe_number, money


COMMON_HINTS = {
    'intake_required_delivery': 'Ví dụ 25/01/2027. Ghi ngày khách cần nhận hàng.',
    'intake_contact': 'Không bắt buộc. Ví dụ chị Mai, phụ trách mua hàng.',
    'intake_market': 'Ví dụ Việt Nam hoặc Nhật Bản.',
    'intake_delivery_note': 'Ví dụ giao về kho khách tại Bình Dương.',
    'intake_services': 'Ví dụ cần thiết kế nhãn và hỗ trợ công bố.',
}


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


def summary(intake, *, file_base=''):
    if not intake:
        return ''
    if 'products' in intake:
        return product_summary(intake, file_base)
    values = intake['inputs']
    ask = quote_intake.REQUEST_TYPES.get(values['intake_request_type'], '')
    details = [(label.removeprefix('Đơn vị '), values[key]) for key, label, _ in quote_intake.INPUTS
               if key in ('intake_contact', 'intake_dosage_form', 'intake_formula', 'intake_market',
                          'intake_material_note', 'intake_delivery_note', 'intake_services')]
    details[:0] = [('Loại yêu cầu', ask), ('Ngày khách cần hàng', display_date(values['intake_required_delivery']))]
    facts = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in details if value)
    if 'lot' not in intake:
        return ('<section class="panel quote-intake-summary"><h2>Phiếu đầu vào Kinh doanh</h2>'
                f'<dl class="profile-fields">{facts}</dl></section>')
    unit = escape(values['intake_sale_unit'])
    inner = escape(values['intake_inner_unit'])
    net = f' · <strong>{display_decimal(intake["net_kg"])} kg tịnh</strong>' if intake['net_kg'] else ''
    alternate = ''
    if intake['alternatives']:
        tiers = []
        net_per_sale = Decimal(intake['net_kg']) / intake['lot'] if intake['net_kg'] else None
        for amount in intake['alternatives']:
            net_tier = f' · {display_decimal(describe_number(net_per_sale * amount))} kg tịnh' if net_per_sale else ''
            tiers.append(f'<li><strong>{money(amount)} {unit}</strong>'
                         f'<span>{money(amount * intake["pack_size"])} {inner}{net_tier}</span></li>')
        alternate = f'<ul class="quote-quantity-readout" aria-label="Các mức số lượng báo thêm">{"".join(tiers)}</ul>'
    source = quote_intake.SUPPLY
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
        if pending := briefs.material_pending(row):
            info.append('Kinh doanh xác nhận với khách: ' + ' và '.join(pending))
        rows.append(f'<li><strong>{escape(label)}</strong><span>{escape(" · ".join(info))}</span></li>')
    return '<h4>Vật tư theo yêu cầu của khách</h4><ul class="quote-requested-materials">' + ''.join(rows) + '</ul>' if rows else ''


def quantity_breakdown(item, amount):
    quantities = [f'{money(amount * layer["per_sale"])} {layer["name"]}'
                  for layer in item.get('packaging_layers', ())]
    if item['unit'] == 'hộp':
        quantities.append(f'{money(amount * item["package_size"])} {item["package_unit"]}')
    if item['piece_unit'] == 'viên':
        quantities.append(f'{money(amount * item["pack_size"])} viên')
    if item['net_per_sale']:
        net = display_decimal(describe_number(Decimal(item['net_per_sale']) * amount))
        quantities.append(f'{net} {item["net_unit"]} tịnh')
    values = item['values']
    if outer := values.get('outer_quantity'):
        capacity = products.quantity(outer, 'Sức chứa bao bì ngoài')
        quantities.append(f'{money((amount + capacity - 1) // capacity)} {values["outer_packaging"]}')
    return ' · '.join(quantities)


def product_summary(intake, file_base=''):
    cards = []
    for item in intake['products']:
        values = item['values']
        tiers = []
        for amount in item['quantities']:
            tiers.append(f'<li><strong>{money(amount)} {escape(item["unit"])}</strong>'
                         f'<span>{escape(quantity_breakdown(item, amount))}</span></li>')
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
        if file_base:
            for key, ordinal in item.get('document_ordinals', {}).items():
                path = file_base if ordinal == 1 else f'{file_base}/{ordinal}'
                details += f'<div><dt>{briefs.DOCUMENT_FIELDS[key]}</dt><dd>{attachment_links(path, values[key])}</dd></div>'
        for service in values.get('services', ()):
            details += f'<div><dt>{FEE_KINDS[service["kind"]]}</dt><dd>{FEE_STATES[service["state"]]}</dd></div>'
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
        if key == 'intake_letter_language':
            value = quote_intake.LETTER_LANGUAGES.get(value, '')
        if key == 'intake_quote_mode':
            value = quote_intake.MODES.get(value, '')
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


def product_editor(db, values, *, external_contact=False):
    def guided(label, control, hint='', group='', hint_id=''):
        group_attr = f' data-request-group="{group}"' if group else ''
        hint_attr = f' id="{hint_id}"' if hint_id else ' data-request-hint'
        note = f'<small class="quote-request-hint"{hint_attr}>{escape(hint)}</small>' if hint else ''
        return (f'<div class="quote-request-field"{group_attr}><label><span data-request-label>{escape(label)}</span>'
                f'{control}</label>{note}</div>')

    def entry(key, label, limit=20, *, kind='text', field=False, inputmode='', hint=''):
        keyboard = f' inputmode="{inputmode}"' if inputmode else ''
        control = f'<input type="{kind}"{keyboard} maxlength="{limit}" data-request-field="{key}">'
        return guided(label, control, hint, key if field else '')

    def select(key, label, choices, *, field=False, hint=''):
        options = ''.join(f'<option value="{escape(value)}">{escape(title)}</option>' for value, title in choices.items())
        control = f'<select data-request-field="{key}"><option value="">Chọn</option>{options}</select>'
        return guided(label, control, hint, key if field else '')

    def note_field(key, label, limit, hint):
        return guided(label, f'<textarea data-request-field="{key}" maxlength="{limit}"></textarea>', hint)

    def document_field(key):
        title = briefs.DOCUMENT_FIELDS[key]
        return (f'<div class="quote-request-field quote-document"><span data-request-label>{title}</span>'
                f'<button type="button" data-document-add aria-label="{title} · Chọn từ máy">Chọn từ máy</button>'
                f'<select data-request-field="{key}" data-request-document aria-label="{title} · Tệp đã chọn" hidden></select>'
                '<small role="status" class="quote-request-field-error" hidden></small></div>')

    def material_entry(key, label, attributes, hint):
        return guided(label, f'<input data-material-field="{key}" {attributes}>', hint)

    common = {}
    for key, label, limit in quote_intake.COMMON_INPUTS:
        if external_contact and key == 'intake_contact':
            continue
        value = values.get(key, '')
        if key == 'intake_letter_language':
            options = ''.join(f'<option value="{code}"{" selected" if value == code else ""}>{title}</option>'
                              for code, title in quote_intake.LETTER_LANGUAGES.items())
            common[key] = guided(label, f'<select name="{key}">{options}</select>')
            continue
        if key == 'intake_quote_mode':
            options = ''.join(f'<option value="{code}"{" selected" if value == code else ""}>{title}</option>'
                              for code, title in quote_intake.MODES.items())
            common[key] = guided('Khách muốn nhận báo giá nào?', f'<select name="{key}">{options}</select>')
            continue
        if key == 'intake_request_type':
            options = ''.join(f'<option value="{code}"{" selected" if code == value else ""}>{name}</option>'
                              for code, name in quote_intake.REQUEST_TYPES.items())
            hint_id = f'quote-intake-structured-{key}'
            control = f'<select name="{key}" aria-describedby="{hint_id}"><option value="">Chọn</option>{options}</select>'
            common[key] = guided(label, control, 'Ví dụ khách đặt lại sản phẩm đang gia công thì chọn Đặt lại.', hint_id=hint_id)
        else:
            kind = 'date' if key == 'intake_required_delivery' else 'text'
            hint_id = f'quote-intake-structured-{key}'
            control = (f'<input name="{key}" type="{kind}" maxlength="{limit}" value="{escape(value)}"'
                       f' aria-describedby="{hint_id}">')
            common[key] = guided(label, control, COMMON_HINTS[key], hint_id=hint_id)
    mode_picker = common.pop('intake_quote_mode')
    primary_keys = ('intake_request_type', 'intake_required_delivery', 'intake_letter_language')
    primary = ''.join(common.pop(key) for key in primary_keys)
    common_opened = ' open' if any(values.get(key) for key in common) else ''
    available_presets = products.presets(db)
    config = dict(forms=products.FORMS, measures=products.MEASURES, packages=products.PACKAGES, presets=available_presets,
                  maximum=MAX_PRODUCTS,
                  quantity_levels=MAX_QUANTITY_LEVELS,
                  quantity_separator=products.QUANTITY_SEPARATOR.pattern,
                  layer_limit=products.MAX_PACKAGING_LAYERS,
                  material_limit=MAX_COMPONENTS, max_input=products.MAX_INPUT,
                  catalog_url=briefs.CATALOG_URL, seed=values.get('product', ''))
    group_labels = {key: form[0] for key, form in products.FORMS.items()} | {'saved': 'Mẫu từ báo giá đã duyệt'}
    groups = {key: [] for key in group_labels}
    for key, preset in available_presets.items():
        group = 'saved' if key.startswith('saved-') else preset['kind']
        groups[group].append(f'<option value="{escape(key)}">{escape(preset["label"])}</option>')
    presets = ''.join(f'<optgroup label="{escape(group_labels[group])}">{"".join(options)}</optgroup>'
                      for group, options in groups.items() if options)
    preset_selector = ('<select data-request-preset><option value="">Chọn mẫu (không bắt buộc)</option>'
                       f'{presets}</select>')
    basics = (entry('name', 'Tên sản phẩm / SKU', 140, hint='Ví dụ Thạch lựu collagen.')
              + entry('variant', 'Tên quy cách hoặc phương án (nếu có)', 100, hint='Ví dụ Hộp 15 gói hoặc phương án 2.')
              + guided('Mẫu quy cách', preset_selector, 'Chọn mẫu để đi nhanh, rồi kiểm tra và sửa theo yêu cầu thực tế.')
              + select('kind', 'Dạng sản phẩm', {key: row[0] for key, row in products.FORMS.items()},
                       hint='Ví dụ Thạch đóng gói, bột hoặc viên nang cứng.')
              + select('scope', 'Phạm vi gia công', products.SCOPES,
                       hint='Nếu khách giao bán thành phẩm để đóng gói, chọn Chỉ đóng gói.'))
    capsule = select('capsule', 'Cỡ nang', {value: value for value in products.CAPSULES}, field=True,
                     hint='Ví dụ nang số 0. Chọn theo yêu cầu khách đã xác nhận.')
    shape = select('shape', 'Hình viên', {value: value for value in products.SHAPES}, field=True,
                   hint='Ví dụ viên tròn hoặc viên oval theo mẫu khách chọn.')
    coating = select('coating', 'Lớp bao', products.COATINGS, field=True,
                     hint='Ví dụ chọn Bao phim nếu khách yêu cầu viên có lớp bao.')
    strip = select('strip', 'Quy cách vỉ', products.CAPSULE_BLISTER_OPTIONS, field=True,
                   hint='Ví dụ vỉ PVC/Alu 5 viên. Nếu khác quy cách khuôn sẵn, chọn loại cần báo phí khuôn.')
    counts = ('<div class="quote-measure-pair">'
              + entry('net', 'Định lượng tịnh', field=True, inputmode='decimal', hint='Ví dụ nhập 3 hoặc 3 g.')
              + entry('pill_mg', 'Khối lượng tịnh (mg/viên, nếu có)', field=True, inputmode='decimal',
                      hint='Ví dụ nhập 500 cho viên 500 mg.')
              + select('measure_unit', 'Đơn vị', {}, field=True) + '</div>'
              + entry('per_pack', 'Số viên mỗi bao bì', field=True, inputmode='numeric', hint='Ví dụ 60 viên mỗi lọ.')
              + entry('per_box', 'Số bao bì/hộp', field=True, inputmode='numeric', hint='Ví dụ 15 gói mỗi hộp.')
              + entry('blisters_box', 'Số vỉ/hộp', field=True, inputmode='numeric', hint='Ví dụ 3 vỉ mỗi hộp.')
              + entry('direct_per_layer', 'Số bao bì trực tiếp mỗi lớp cuối', limit=7, field=True, inputmode='numeric',
                      hint='Ví dụ 10 gói trong mỗi túi trung gian.')
              + entry('lot', 'Số lượng lô đầu', products.LOT_INPUT_LENGTH, inputmode='numeric',
                      hint='Ví dụ nhập 1000 hoặc 1.000 đơn vị bán.')
              + guided('Mức số lượng báo thêm', '<textarea data-request-field="alternatives" rows="2" '
                       f'maxlength="{products.ALTERNATIVES_INPUT_LENGTH}"></textarea>',
                       f'{products.QUANTITY_LIST_HINT} Tối đa {MAX_QUANTITY_LEVELS - 1} mức ngoài lô đầu.'))
    extras = ''.join(f'<label class="quote-check"><input type="checkbox" value="{key}" data-request-extra>{label}</label>'
                     for key, label in products.TEA_EXTRAS.items())
    brief_hints = {
        'formula_ref': 'Ví dụ công thức phiên bản 2, xem tệp đính kèm.',
        'registration': 'Ví dụ đã có hồ sơ công bố, cần kiểm tra lại nhãn.',
        'bb1': 'Ví dụ màng nhôm 3 lớp tiếp xúc trực tiếp với sản phẩm.',
        'bb2': 'Ví dụ hộp giấy đựng 15 gói.',
        'target_price': 'Ví dụ 85.000 đ/hộp, đã gồm VAT.',
        'pending_evidence': 'Ví dụ đã có mẫu nhãn, đang chờ bản thiết kế in.',
    }
    brief_fields = {key: entry(key, label, limit, hint=brief_hints[key]) for key, label, limit in briefs.BRIEF_FIELDS}
    material_kinds = ''.join(f'<option value="{key}">{value}</option>' for key, value in briefs.MATERIAL_KINDS.items())
    material_suppliers = ''.join(f'<option value="{key}">{value}</option>' for key, value in products.SUPPLY.items())
    service_options = ''.join(f'<option value="{key}">{label}</option>' for key, label in FEE_STATES.items())
    services = ''.join(guided(label, f'<select data-request-service="{key}"><option value="">Không áp dụng</option>'
                                      f'{service_options}</select>') for key, label in FEE_KINDS.items())
    return f"""<fieldset data-quote-products hidden disabled>
<textarea hidden data-request-config>{escape(json.dumps(config, ensure_ascii=False))}</textarea>
<input type="hidden" name="quotation_products" value="{escape(values.get('quotation_products', ''))}">
<datalist id="quote-request-material-options"></datalist>
{mode_picker}
<div class="panel-heading"><h2>Sản phẩm và quy cách</h2><button type="button" data-request-add>Thêm dòng sản phẩm</button></div>
<p class="subtle">Mỗi dòng là một sản phẩm với một quy cách. Dùng Sao chép dòng để báo thêm quy cách cho cùng sản phẩm.</p>
<div data-request-items></div><p class="alert" data-request-error role="alert" hidden></p>
<section class="quote-request-common"><h3>Thông tin chung của yêu cầu</h3>
<div class="profile-fields">{primary}</div>
<details class="action-panel quote-request-product-options"{common_opened}><summary>Liên hệ và thị trường</summary>
<div class="profile-fields">{''.join(common.values())}</div></details></section>
<template data-request-template><details class="panel" data-request-item>
<summary class="quote-request-item-summary"><span class="quote-request-item-title" data-request-title></span>
<span class="quote-request-item-meta" data-request-meta></span></summary>
<div class="quote-request-item-body"><div class="quote-request-item-actions">
<button type="button" class="secondary" data-request-copy>Sao chép dòng</button>
<button type="button" class="secondary" data-request-remove>Bỏ dòng</button></div>
<section class="quote-request-product-section"><h4>Thông tin sản phẩm</h4>
<div class="profile-fields">{basics}{capsule}{shape}{coating}</div></section>
<section class="quote-request-product-section"><h4>Đóng gói và số lượng</h4>
<div class="profile-fields">{select('package', 'Bao bì trực tiếp', products.PACKAGES,
                                    hint='Chọn bao bì tiếp xúc với sản phẩm, ví dụ gói, lọ hoặc vỉ.')}
{select('sale', 'Đơn vị bán', {'box': 'Hộp', 'pack': 'Bao bì trực tiếp'},
         hint='Ví dụ chọn Hộp nếu báo giá theo hộp hoặc chọn Gói nếu báo giá lẻ từng gói.')}
{strip}{counts}</div>
<div data-request-layer-section hidden>
<div class="panel-heading"><h5>Lớp bao bì trung gian</h5><button type="button" class="secondary" data-request-layer-add>Thêm lớp</button></div>
<div data-request-layers></div></div>
<input type="hidden" data-request-field="tablets_box" disabled>
<div class="quote-request-conversion"><p class="subtle" role="status" data-request-blister-total hidden></p>
<p class="subtle" role="status" data-request-total></p>
<ul class="quote-quantity-readout" data-request-tier-preview aria-label="Quy đổi các mức báo thêm" hidden></ul></div>
<div data-request-group="extras" class="profile-fields">{extras}</div>
</section>
<section class="quote-request-product-section"><h4>Nguồn nguyên liệu và bao bì</h4>
<div class="profile-fields">{select('materials', 'Bên cấp nguyên liệu', products.SUPPLY,
                                    hint='Ví dụ khách cấp nguyên liệu chính, Life Gift cấp tá dược thì chọn Hai bên phối hợp.')}
{select('packaging', 'Bên cấp bao bì', products.SUPPLY,
         hint='Ví dụ Life Gift lo toàn bộ bao bì thì chọn Life Gift cấp.')}</div>
<div class="profile-fields" data-request-group="bulk">
{entry('bulk_amount', 'Lượng bán thành phẩm khách giao', inputmode='decimal', hint='Ví dụ nhập 25,5 cho 25,5 kg.')}
{entry('bulk_unit', 'Đơn vị tính bán thành phẩm', 16, hint='Ví dụ kg hoặc lít.')}
{entry('bulk_date', 'Ngày dự kiến giao bán thành phẩm', kind='date', hint='Ví dụ 18/01/2027.')}</div>
</section>
<details class="action-panel quote-request-product-options" data-request-details="formula"><summary>Công thức, mẫu chuẩn và bao bì</summary>
<p class="quote-request-hint">Chọn tệp từ máy tại từng mục hoặc dùng lại tệp đã chọn. Tối đa {MAX_ATTACHMENTS} tệp mỗi phiếu, {quote_intake.REQUEST_FILE_MB} MB/tệp và {quote_intake.REQUEST_BATCH_LIMIT // (1024 * 1024)} MB mỗi lượt tải. Tệp được tải lên khi lưu nháp hoặc gửi.</p>
<div class="profile-fields">
{select('formula_source', 'Nguồn công thức', briefs.FORMULA_SOURCES,
        hint='Ví dụ chọn nguồn của khách nếu khách đã gửi công thức.')}{brief_fields['formula_ref']}
{document_field('formula_file')}{brief_fields['bb1']}{document_field('bb1_file')}
{brief_fields['bb2']}{document_field('bb2_file')}
{entry('outer_packaging', 'Bao bì ngoài như thùng hoặc kiện (nếu có)', 120, hint='Ví dụ thùng carton 5 lớp.')}
{entry('outer_quantity', 'Số đơn vị bán mỗi thùng hoặc kiện (nếu có)', 7, inputmode='numeric',
       hint='Ví dụ nhập 24 nếu mỗi thùng có 24 đơn vị bán.')}
{note_field('note', 'Công dụng dự kiến, mùi vị, thành phần mong muốn hoặc mẫu chuẩn', 350,
            'Ví dụ vị lựu, ít ngọt, màu tương tự mẫu khách gửi.')}
{brief_fields['registration']}{document_field('registration_file')}
</div></details>
<section class="quote-request-material-list">
<div class="panel-heading"><h4>Vật tư theo yêu cầu của khách</h4>
<button type="button" class="secondary" data-request-add-material>Thêm dòng vật tư</button></div>
<p class="subtle">Thêm từng nguyên liệu, tá dược hoặc bao bì khách yêu cầu. Có thể chọn từ danh mục hoặc nhập tên.</p>
<div data-request-materials></div></section>
<details class="action-panel quote-request-product-options" data-request-details="commercial"><summary>Giá mục tiêu và thông tin bổ sung</summary><div class="profile-fields">
{brief_fields['target_price']}{brief_fields['pending_evidence']}
{note_field('supply_note', 'Ghi chú chung về vật tư khách cấp', 280,
            'Ví dụ khách sẽ gửi mẫu lọ trước để kiểm tra kích thước.')}
</div><h4>Dịch vụ cần báo kèm</h4><div class="profile-fields">{services}</div></details></div></details></template>
<template data-request-material-template><div class="record quote-request-material" data-request-material>
<div class="profile-fields">
{material_entry('label', 'Mã hoặc tên vật tư',
                 f'list="quote-request-material-options" maxlength="{briefs.MATERIAL_LABEL_LIMIT}" required',
                 'Ví dụ collagen hoặc hộp giấy 15 gói. Có thể tìm theo mã hoặc tên.')}
{guided('Nhóm vật tư', f'<select data-material-field="kind">{material_kinds}</select>',
        'Ví dụ collagen thuộc nhóm Nguyên liệu, hộp giấy thuộc nhóm Bao bì.')}
{guided('Bên cấp vật tư', f'<select data-material-field="supplier">{material_suppliers}</select>',
        'Nếu chưa rõ bên nào cung cấp, chọn Chờ xác nhận.')}
{material_entry('amount', 'Số lượng dự kiến', 'inputmode="decimal" maxlength="20"', 'Ví dụ nhập 12,5 cho 12,5 kg.')}
{material_entry('unit', 'Đơn vị vật tư', 'maxlength="24"', 'Ví dụ kg, g, cuộn hoặc cái.')}
{material_entry('expected_date', 'Ngày giao vật tư dự kiến', 'type="date"', 'Ví dụ 18/01/2027 nếu khách đã báo ngày giao.')}
{material_entry('evidence', 'Tài liệu chất lượng / tham chiếu', 'maxlength="180"', 'Ví dụ Phiếu kiểm nghiệm hoặc tên tệp COA.')}
{material_entry('requirement', 'Yêu cầu hoặc quy cách vật tư', 'maxlength="260"', 'Ví dụ lọ màu hổ phách dung tích 100 ml.')}
</div><button type="button" class="secondary" data-request-remove-material>Bỏ vật tư</button></div></template>
<template data-request-layer-template><div class="quote-request-layer" data-request-layer>
{guided('Tên lớp bao bì', f'<input data-layer-field="name" maxlength="{products.PACKAGING_LAYER_NAME_LIMIT}" required>',
         'Ví dụ túi trung gian hoặc khay.')}
{guided('Số lượng mỗi lớp bên ngoài', '<input data-layer-field="per_parent" inputmode="numeric" maxlength="7" required>')}
<button type="button" class="secondary" data-request-layer-remove>Bỏ lớp</button></div></template></fieldset>"""


def editor(values, *, external_contact=False):
    from quotation_views import text_area, text_input

    select_options = {'intake_material_source': quote_intake.SUPPLY, 'intake_packaging_source': quote_intake.SUPPLY,
                      'intake_request_type': quote_intake.REQUEST_TYPES, 'intake_quote_mode': quote_intake.MODES,
                      'intake_letter_language': quote_intake.LETTER_LANGUAGES}
    hints = COMMON_HINTS | {
        'intake_sale_unit': 'Ví dụ hộp.',
        'intake_lot_quantity': 'Ví dụ nhập 1000 cho lô đầu 1.000 hộp.',
        'intake_pack_size': 'Ví dụ nhập 15 cho 15 gói mỗi hộp.',
        'intake_inner_unit': 'Ví dụ gói.',
        'intake_grams': 'Ví dụ nhập 2,5 cho 2,5 g mỗi gói.',
        'intake_alternative_quantities': products.QUANTITY_LIST_HINT,
        'intake_dosage_form': 'Ví dụ thạch đóng gói.',
        'intake_formula': 'Ví dụ công thức khách gửi, phiên bản 2.',
        'intake_material_note': 'Ví dụ khách cấp hộp giấy theo mẫu đính kèm.',
    }
    parts = {}
    for key, label, limit in quote_intake.INPUTS:
        if external_contact and key == 'intake_contact':
            continue
        current = values.get(key, '')
        if key in select_options:
            options = ''.join(f'<option value="{choice}"{" selected" if choice == current else ""}>{title}</option>'
                              for choice, title in select_options[key].items())
            parts[key] = f'<label>{label}<select name="{key}"><option value="">Chọn</option>{options}</select></label>'
        elif key == 'intake_alternative_quantities':
            parts[key] = text_area(key, label, current, limit=limit, required=False, hint=hints[key])
        else:
            parts[key] = text_input(key, label, current, kind='date' if key == 'intake_required_delivery' else 'text',
                                    limit=limit, required=False, hint=hints.get(key, ''))
    quantity_fields = ''.join(parts[key] for key, _, _ in quote_intake.INPUTS[:6])
    other_fields = ''.join(parts.get(key, '') for key, _, _ in quote_intake.INPUTS[9:])
    opened = ' open' if any(values.get(key) for key in parts) else ''
    return f"""<details class="action-panel" data-quote-intake{opened}><summary>Phiếu đầu vào và quy đổi cho KHVT – Kho</summary>
<div class="profile-fields">{quantity_fields}{parts['intake_material_source']}{parts['intake_packaging_source']}
{parts['intake_required_delivery']}</div>
<p data-intake-conversion role="status" hidden></p>
<details class="action-panel"><summary>Thông tin sản phẩm, công thức và giao hàng</summary>
<div class="profile-fields">{other_fields}</div></details></details><script src="/quotation-intake.js" defer></script>"""
