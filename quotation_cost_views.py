import json
import re
from datetime import date
from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from quotation_tariff import BOOK_ID, EXCLUSIONS, SERVICE_TERMS, MODES, TARIFF_FORMS, profile_units, piece_name
import quote_intake
from products import today
from quotation_briefs import material_pending
from quotation_products import preset_sources
from quote_intake_views import display_decimal, quantity_breakdown, summary as intake_summary
from material_catalog import MATERIAL_GROUPS, material_options
from quotation_costing import (
    BASES, COMPONENT_GROUPS, DEFAULT_VALIDITY_DAYS, DONG_INPUT_LENGTH, LABOR_LIBRARY_URL, LIBRARY_URL, MAX_INPUT, MAX_QUANTITY_LEVELS,
    LETTER_LANGUAGES, TARIFF_MARGIN, labor_basis, review_points, tier_profit, separate_charges, validity_date,
    FEE_KINDS, FEE_STATES, MOQ_OPTIONS, SUPPLY_OPTIONS, costing_rows, describe_number, material_choices, money, rate_books,
    draft_token, prior_recipes,
)


PRODUCT_NOTES = (
    ('bao bì', 'Giá gồm bao bì', 'Đơn giá đã gồm bao bì theo quy cách nêu trên.'),
    ('bao bì', 'Khách cung cấp bao bì', 'Quý khách cung cấp bao bì theo quy cách hai bên xác nhận.'),
    ('bao bì', 'Báo riêng phí bao bì', 'Chi phí bao bì được báo riêng sau khi xác nhận quy cách.'),
    ('mẫu', 'Xác nhận mẫu', 'Tiến hành sản xuất sau khi hai bên xác nhận mẫu sản phẩm.'),
    ('phí', 'Báo riêng phí kiểm nghiệm', 'Phí kiểm nghiệm được báo riêng theo chỉ tiêu yêu cầu.'),
)
GENERAL_NOTES = (
    ('quy cách', 'Thay đổi quy cách', 'Hai bên xác nhận lại đơn giá khi thay đổi quy cách hoặc số lượng đặt hàng.'),
    ('thanh toán', 'Điều khoản thanh toán', 'Hai bên thống nhất điều khoản thanh toán trong hợp đồng.'),
    ('bảo mật', 'Bảo mật báo giá', 'Đề nghị Quý khách bảo mật nội dung thư báo giá.'),
)


def range_editor(csrf, profile, index, revision, draft, *, new=False):
    position = 'new' if new else str(index)
    editing = bool(draft and draft.get('position') == position)
    source = draft if editing else {} if new else profile
    unit = source.get('range_type', f'{profile["kind"]}/{profile["unit"]}')
    groups = []
    for kind, name in TARIFF_FORMS.items():
        if not new and kind != profile['kind']:
            continue
        options = ''.join(f'<option value="{kind}/{u}"{" selected" if unit == kind + "/" + u else ""}>'
                          f'{name} · {u}/{piece_name(kind)}</option>' for u in profile_units(kind))
        groups.append(f'<optgroup label="{name}">{options}</optgroup>')
    tiers = source.get('tiers', [])
    rows = []
    for i in range(8):
        cut, rate = (money(v) for v in tiers[i]) if i < len(tiers) else ('', '')
        rows.append(f"""<div class="tariff-prices">
<input name="cut_{i}" inputmode="numeric" aria-label="Sản lượng dòng {i+1}" value="{escape(source.get(f'cut_{i}', cut))}" placeholder="Số lượng">
<input name="price_{i}" inputmode="numeric" aria-label="Đơn giá dòng {i+1}" value="{escape(source.get(f'price_{i}', rate))}" placeholder="đ / đơn vị"></div>""")
    title = 'Thêm khung định lượng' if new else 'Sửa khung và đơn giá'
    def bound(key):
        return escape(str(source.get(key, '')).replace('.', ','))
    return f"""<details class="tariff-editor"{' open' if editing else ''}><summary>{title}</summary>
<form method="post" action="{LIBRARY_URL}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="range">
<input type="hidden" name="range_revision" value="{revision}"><input type="hidden" name="position" value="{position}">
<input type="hidden" name="profile" value="{index}">
<div class="tariff-bounds"><label>Dạng và đơn vị<select name="range_type">{"".join(groups)}</select></label>
<label>Từ<input name="low" required inputmode="decimal" maxlength="20" value="{bound('low')}"></label>
<label>Đến<input name="high" required inputmode="decimal" maxlength="20" value="{bound('high')}"></label></div>
<small>Tính cả hai đầu mốc. Nếu chỉ có một định lượng, nhập cùng một số ở cả hai ô.</small>
<div class="tariff-prices"><strong>Mốc sản lượng</strong><strong>Đơn giá trước VAT (đ)</strong></div>
{rows[0]}<details{' open' if editing or len(tiers)>1 else ''}><summary>Các mốc tiếp theo</summary>{''.join(rows[1:])}</details>
<small>Xếp mốc từ nhỏ đến lớn. Để trống cả hai ô nếu không dùng. Đơn giá đã gồm lãi và áp dụng ngay cho lần tính tiếp theo.</small>
<button>Lưu khung giá</button></form></details>"""


def labor_library(db, csrf, editable, selection, import_fields):
    books = rate_books(db)
    book_id = selection.get('book', BOOK_ID)
    if book_id not in books:
        book_id = BOOK_ID
    book = books[book_id]
    profiles = book['profiles']
    chosen = selection.get('profile', '')
    index = int(chosen) if re.fullmatch(r'[0-9]{1,3}', chosen) and int(chosen) < len(profiles) else 0
    profile = profiles[index]
    groups = {}
    for position, item in enumerate(profiles):
        groups.setdefault(item['form'], []).append(position)

    def profile_link(position, label, active):
        query = urlencode(dict(view='labor', book=book_id, profile=position))
        current = ' aria-current="page"' if active else ''
        return f'<a href="{LIBRARY_URL}?{escape(query)}#labor-rates"{current}>{escape(label)}</a>'

    forms = ''.join(profile_link(indices[0], name, name == profile['form']) for name, indices in groups.items())
    form_options = ''.join(f'<option value="{indices[0]}"{" selected" if name == profile["form"] else ""}>'
                           f'{escape(name)}</option>' for name, indices in groups.items())
    packs = ''.join(profile_link(i, profiles[i]['pack'], i == index) for i in groups[profile['form']])
    options = ''.join(f'<option value="{escape(key)}"{" selected" if key == book_id else ""}>'
                      f'{escape(b["filename"])} · {escape(b["sheet"])}'
                      + (f' · Bảng {key}' if key != BOOK_ID else '') + '</option>' for key, b in books.items())
    source = (f'<p class="subtle">Nạp bởi {escape(book["actor"])} · {escape(book["created_at"])} UTC</p>'
              if book_id != BOOK_ID else '')
    editors = ''
    unit = ''
    if profile.get('published'):
        unit = piece_name(profile['kind'])
        if editable:
            editors = ''.join(range_editor(csrf, profile, index, book['revision'], import_fields, new=new)
                              for new in (False, True))
        if profile.get('actor'):
            editors = (f'<p class="subtle">Cập nhật bởi {escape(profile["actor"])} · '
                       f'{escape(profile["updated_at"])} UTC</p>') + editors
    if import_fields and import_fields.get('action') == 'range':
        import_fields = None
    quantity_header = 'Mốc sản lượng' + (f' ({unit})' if unit else '')
    basis_note = ('Phí bán trước VAT · Giá vốn chuẩn 72%, biên lãi 28%.' if profile.get('labor_kind') != 'cost'
                  else 'Giá vốn nội bộ trước VAT. Chọn biên lãi khi lập báo giá.')
    price_header = 'Đơn giá trước VAT' + (f' (đ/{unit})' if unit else ' (đ)')
    rows = ''.join(f'<tr><th scope="row">{money(count)}</th><td>{money(price)}</td></tr>'
                   for count, price in profile['tiers'])
    upload = ''
    if editable:
        sheet = escape((import_fields or {}).get('sheet', '07.12'))
        upload = f"""<details class="panel labor-upload"{' open' if import_fields is not None else ''}>
<summary>Nạp bảng chi phí gia công từ Excel</summary>
<form method="post" action="{LIBRARY_URL}" enctype="multipart/form-data">
<input name="csrf" type="hidden" value="{csrf}"><input name="action" type="hidden" value="import">
<div class="profile-fields"><label>Tệp bảng phí (.xlsx)<input type="file" name="attachment" accept=".xlsx" required></label>
<label>Tên tab trong Excel<input name="sheet" value="{sheet}" maxlength="31" required></label>
<label>Loại đơn giá<select name="labor_kind"><option value="selling">Phí báo khách · vốn 72%</option>
<option value="cost">Giá vốn nội bộ · cần tính thêm lãi</option></select></label></div>
<button>Nạp bảng giá</button></form></details>"""
    return f"""<details class="panel labor-source"><summary><strong>Bảng giá</strong> · {escape(book["filename"])}</summary>
<form method="get" action="{LIBRARY_URL}">
<input type="hidden" name="view" value="labor"><label>Bảng giá tra cứu<select name="book">{options}</select></label>
<button class="secondary">Mở bảng</button></form>{source}</details>
<div class="labor-browser"><section class="panel labor-forms"><h2>Dạng sản phẩm</h2>
<nav aria-label="Dạng sản phẩm">{forms}</nav>
<form class="labor-mobile-form" method="get" action="{LIBRARY_URL}#labor-rates">
<input type="hidden" name="view" value="labor"><input type="hidden" name="book" value="{escape(book_id)}">
<select aria-label="Dạng sản phẩm" name="profile">{form_options}</select><button class="secondary">Tra giá</button>
</form></section>
<section id="labor-rates" class="panel labor-rates" aria-labelledby="labor-form-heading">
<h2 id="labor-form-heading">{escape(profile['form'])}</h2>
<nav aria-label="Quy cách"><strong>Quy cách</strong>{packs}</nav>
<table aria-label="Đơn giá {escape(profile['form'])} · {escape(profile['pack'])}"><thead><tr>
<th scope="col">{quantity_header}</th><th scope="col">{price_header}</th></tr></thead><tbody>{rows}</tbody></table>
<p class="subtle">{basis_note} Chưa gồm nguyên liệu, tá dược, bao bì và các chi phí phát sinh khác.</p>
{editors}</section></div>{upload}"""


def material_library(db, csrf, editable):
    materials = material_choices(db)
    forms = ''
    if editable:
        rate_options = ''.join(f'<option value="{key}">{escape(row["code"])} · {escape(row["name"])}'
                               f'{escape(" · " + row["pack"]) if row["pack"] else ""} ({escape(row["unit"])})</option>'
                               for key, row in materials.items())
        forms = f"""<section class="panel" id="material-rate-editor"><h2>Đơn giá vốn vật tư</h2><form method="post" action="{LIBRARY_URL}">
<input name="csrf" type="hidden" value="{csrf}"><input name="action" type="hidden" value="rate">
<div class="profile-fields"><label>Nguyên liệu, bao bì<select name="material" required>
<option value="">Chọn mã vật tư</option>{rate_options}</select></label>
<label>Đơn giá vốn trước VAT (đồng theo đơn vị mua)<input name="price" inputmode="numeric" maxlength="{DONG_INPUT_LENGTH}" placeholder="100.000" required></label>
<label>Nguồn giá / mã báo giá NCC<input name="price_reference" maxlength="160" placeholder="Tên nhà cung cấp hoặc số báo giá"></label>
<label>Giá có hiệu lực đến<input name="price_valid_until" type="date"></label>
</div><button>Lưu đơn giá</button></form></section>"""
        sources = []
        for identity, version, data in preset_sources(db):
            for index, item in enumerate(json.loads(data).get('products', []), 1):
                sources.append(f'<option value="{identity}/{version}/{index}">BG-{identity:06d} · '
                               f'{escape(item["name"])} · {escape(item["specification"])}</option>')
        forms += f"""<section class="panel"><h2>Mẫu quy cách dùng cho Kinh doanh</h2>
<form method="post" action="{LIBRARY_URL}">
<input name="csrf" type="hidden" value="{csrf}"><input name="action" type="hidden" value="packaging_preset">
<div class="profile-fields"><label>Quy cách từ phiếu đã duyệt
<select name="source" required><option value="">Chọn dòng sản phẩm</option>{''.join(sources)}</select></label>
<label>Tên mẫu<input name="label" maxlength="100" required></label></div>
<p class="subtle">Dùng lại cùng tên để cập nhật mẫu. Mẫu chỉ lấy cấu hình đóng gói.</p>
<button>Lưu mẫu quy cách</button></form></section>"""
    entries = []
    for row in materials.values():
        if row["price"] is None:
            continue
        source = escape(row["price_reference"])
        expiry = row["price_valid_until"]
        until = f'<time datetime="{escape(expiry)}">{date.fromisoformat(expiry):%d/%m/%Y}</time>' if expiry else '—'
        group = MATERIAL_GROUPS.get(row['group'], ('', ''))[0]
        details = ' · '.join(filter(None, (group, row['pack'])))
        entries.append(f'<tr><th scope="row"><small>{escape(row["code"])}</small>{escape(row["name"])}'
                       f'<small>{escape(details)}</small></th>'
                       f'<td>{money(row["price"])} đ/{escape(row["unit"])}</td><td>{source or "—"}</td><td>{until}</td></tr>')
    rates = ('<div class="rate-table-scroll" role="region" aria-label="Bảng đơn giá vật tư" tabindex="0"><table>'
             '<thead><tr><th>Vật tư</th><th>Đơn giá trước VAT</th><th>Nguồn giá</th><th>Hiệu lực đến</th></tr></thead>'
             f'<tbody>{"".join(entries)}</tbody></table></div>' if entries else '<p>Chưa có đơn giá vật tư.</p>')
    edit_link = '<a href="#material-rate-editor">Cập nhật đơn giá</a>' if editable else ''
    return (f'<section class="panel"><div class="panel-heading"><h2>Đơn giá vật tư đã lưu</h2>{edit_link}</div>'
            f'{rates}</section>{forms}')


def library(db, csrf, editable, *, labor=False, selection=None, import_fields=None):
    title = 'Bảng chi phí gia công' if labor else 'Danh mục giá vật tư'
    active = LABOR_LIBRARY_URL if labor else LIBRARY_URL
    links = ''.join(f'<a href="{href}"{" aria-current=page" if href == active else ""}>{label}</a>' for href, label in
                    ((LIBRARY_URL, 'Danh mục giá vật tư'), (LABOR_LIBRARY_URL, 'Bảng chi phí gia công')))
    content = labor_library(db, csrf, editable, selection or {}, import_fields) if labor else material_library(db, csrf, editable)
    return (f'<div class="rate-library"><header class="page-intro"><a class="back-link" href="/quotations">← Báo giá</a><h1>{title}</h1></header>'
            f'<nav class="cost-switcher" aria-label="Danh mục báo giá">{links}</nav>{content}</div>')


def input_field(key, label, *, options=None, required=False, limit=160, code=False):
    attr = f'data-field="{key}"' + (' required' if required else '')
    if options is not None:
        control = f'<select {attr}>' + ''.join(f'<option value="{escape(value)}">{escape(name)}</option>'
                                              for value, name in options.items()) + '</select>'
    else:
        control = f'<input {attr} maxlength="{limit}"' + (' inputmode="decimal"' if code else '') + '>'
    return f'<label>{label}{control}</label>'


def note_editor(label, attributes, limit, templates):
    options = ''.join(f'<option value="{escape(text)}" data-note-group="{escape(group)}">{escape(name)}</option>'
                      for group, name, text in templates)
    return f"""<div class="cost-note" data-note-editor>
<label>{label}<textarea {attributes} data-note-text maxlength="{limit}" rows="2"></textarea></label>
<details class="action-panel"><summary>Chọn câu mẫu</summary>
<div class="cost-note-tools"><label>Câu mẫu<select data-note-template>
<option value="">Chọn câu để chèn</option>{options}</select></label>
<button class="secondary" type="button" data-insert-note>Chèn câu</button></div></details>
<p class="subtle" data-note-status role="status" hidden></p></div>"""


def quantity_template():
    options = ''.join(f'<option value="{key}">{text}</option>' for key, text in MOQ_OPTIONS.items())
    return f"""<template id="cost-quantity"><div data-quantity-option><strong data-origin></strong><div class="cost-quantity">
<label>Số lượng<input data-quantity inputmode="numeric" pattern="[1-9][0-9]{{0,9}}" maxlength="10" required></label>
<label>Ghi chú riêng của mức này<textarea data-quantity-note maxlength="240" rows="1"></textarea></label>
<label data-letter-english>Ghi chú mức này bằng tiếng Anh<textarea data-quantity-note-en maxlength="240" rows="1"></textarea></label>
<button class="secondary" type="button" data-remove-quantity>Bỏ mức</button></div>
<p class="subtle" data-quantity-readout hidden></p>
<div class="lot-labor"><label><span data-rate-title>Đơn giá gia công riêng trước VAT</span>
<input data-lot-rate inputmode="numeric" maxlength="13" placeholder="Theo bảng giá hoặc giá chung"></label>
<button class="secondary" type="button" data-reset-rate>Dùng giá chung</button>
<label hidden>Lý do điều chỉnh<input data-lot-reason maxlength="160" placeholder="Ví dụ, ưu đãi lô lớn"></label>
<small>Đơn giá trước VAT theo đơn vị gia công. Chỉ nhập khi cần đổi cho mức này.</small></div>
<label data-labor-cost-field hidden>Giá vốn gia công cả lô trước VAT (đ, nếu có)
<input data-labor-cost-total inputmode="numeric" maxlength="19" placeholder="Chi phí nội bộ của riêng mức này">
<small data-labor-cost-hint aria-live="polite">Để trống để ước tính vốn bằng 72% phí bán gia công của lô. Nếu biết vốn thực tế, nhập tổng tiền cả lô.</small></label>
<details class="action-panel lot-prices" data-lot-prices data-full-only>
<summary>Giá vật tư <span data-lot-title></span><span data-lot-count></span></summary>
<p class="subtle" data-lot-hint>Chỉ điền vật tư có giá khác cho lô này. Để trống dùng giá chung trước VAT. Giá danh mục vẫn giữ nguyên.</p>
<div data-lot-rows></div></details>
<details class="action-panel" data-full-only open><summary>Xử lý phần mua dư</summary>
<small>Chọn lưu kho khi khách trả trước phần dư để dùng cho lần sau. Chọn bán đứt nếu không cấn trừ khi tái đơn.</small><div class="profile-fields">
<label>Nguyên liệu, tá dược<select data-material-moq><option value="">Chọn nếu có phần dư</option>{options}</select></label>
<label>Bao bì<select data-packaging-moq><option value="">Chọn nếu có phần dư</option>{options}</select></label>
</div></details></div></template>
<template id="cost-lot-row"><div class="lot-price-row">
<div class="lot-material"><strong data-lot-name></strong><small data-lot-code></small></div>
<div class="lot-reference"><small data-lot-source></small><strong data-lot-base></strong></div>
<label><span data-lot-unit></span>
<input data-lot-price inputmode="numeric" maxlength="{DONG_INPUT_LENGTH}" autocomplete="off"></label>
<button type="button" class="secondary" data-reset-lot-price>Dùng giá chung</button>
</div></template>"""


def product_template():
    required = dict(required=True)
    metrics = (
        input_field('name', 'Tên sản phẩm', **required) + input_field('specification', 'Quy cách thành phẩm', limit=600, **required)
        + input_field('unit', 'Đơn vị bán', limit=24, **required)
        + input_field('pack_size', 'Số gói / viên trên mỗi thành phẩm', limit=7, code=True, **required)
        + input_field('vat', 'VAT (%)', limit=10, code=True, **required)
    )
    margins = (input_field('material_markup', 'Cộng trên giá vốn nguyên liệu (%)', limit=10, code=True)
               + input_field('packaging_markup', 'Cộng trên giá vốn bao bì (%)', limit=10, code=True)
               + input_field('rounding', 'Làm tròn đơn giá trước VAT', options={
                   '100': 'Lên 100 đồng', '1': 'Đến đồng', '1000': 'Lên 1.000 đồng'}))
    fee_options = ''.join(f'<option value="{key}">{label}</option>' for key, label in FEE_STATES.items())
    fees = ''.join(f'<div data-fee-kind="{kind}"><label><span>{label}</span><select data-fee-state>'
                   f'<option value="">Không áp dụng</option>{fee_options}</select></label>'
                   f'<label hidden>Phí gồm VAT (đ)<input data-fee-amount aria-label="{label} gồm VAT (đ)" placeholder="Nhập tổng phí" inputmode="numeric" maxlength="{DONG_INPUT_LENGTH}"></label>'
                   '<small class="subtle" data-fee-request hidden></small>'
                   '</div>' for kind, label in FEE_KINDS.items())
    return f"""<template id="cost-product"><section class="panel cost-product" data-product>
<div class="panel-heading"><h2 data-product-title>Sản phẩm</h2>
<button type="button" class="secondary" data-delete-product data-cost-panel="commercial" hidden>Bỏ sản phẩm</button></div>
<p class="cost-request-context" data-request-context hidden></p>
<input type="hidden" data-field="intake_line">
<div data-cost-panel="commercial" hidden>
<div class="profile-fields">{metrics}</div>
<details class="action-panel" data-letter-english><summary>Tên, quy cách và ghi chú tiếng Anh</summary>
<div class="profile-fields">{input_field('name_en', 'Tên sản phẩm trên bản tiếng Anh')}
{input_field('specification_en', 'Quy cách tiếng Anh', limit=600)}
{input_field('unit_en', 'Đơn vị bán tiếng Anh (nếu cần)', limit=24)}
<label>Ghi chú sản phẩm bằng tiếng Anh<textarea data-field="customer_note_en" maxlength="320" rows="2"></textarea></label></div></details>
<fieldset class="cost-quantities"><legend>Mức số lượng</legend><div data-quantity-options></div>
<button type="button" class="secondary" data-add-quantity>+ Thêm phương án sản lượng</button>
<small>Tối đa {MAX_QUANTITY_LEVELS} mức. Giữ nguyên các mức Kinh doanh đã yêu cầu.</small></fieldset>
<details class="action-panel" data-full-only><summary>Tỷ lệ cộng giá và làm tròn</summary>
<div class="profile-fields">{margins}</div>
<input type="checkbox" data-field="charge_moq" hidden></details>
{note_editor('Ghi chú cho mọi mức của sản phẩm', 'data-field="customer_note"', 320, PRODUCT_NOTES)}
</div>
<div data-cost-panel="labor" hidden>
<div class="profile-fields"><label>Dạng gia công và quy cách<select data-field="profile" required></select></label>
<label data-density hidden>Tỷ trọng đã xác nhận (g/ml)
<input data-field="density" inputmode="decimal" maxlength="20" placeholder="Ví dụ 1,05">
<small class="cost-input-hint">Chỉ dùng khi đổi ml và g. Để trống nếu chưa xác nhận.</small></label>
<label data-water-weight hidden>Hoặc khối lượng thực tế (g/gói)
<input data-field="water_grams" inputmode="decimal" maxlength="20" placeholder="Ví dụ 8 hoặc 8,5">
<small class="cost-input-hint">Dùng khi đã biết số gam của một gói nước.</small></label>
<label data-published-rule hidden>Sản lượng giữa hai mốc<select data-field="tier_rule"><option value="">Chỉ dùng đúng mốc công bố</option><option value="floor">Xác nhận dùng mốc liền dưới</option></select></label>
<p data-rate-hint class="subtle" role="status"></p>
<label data-labor-unit hidden>Đơn vị tính giá riêng<select data-field="labor_basis"></select></label>
{input_field('manual_labor', 'Đơn giá riêng trước VAT (đ/đơn vị)', limit=DONG_INPUT_LENGTH, code=True)}
{input_field('labor_note', 'Lý do áp dụng giá riêng')}
{input_field('labor_margin', 'Biên lợi nhuận gia công trên giá bán (%)', limit=10, code=True)}</div>
<div class="profile-fields" data-mold-fields hidden>
{input_field('mold_fee', 'Phí khuôn một lần đã gồm VAT (đồng)', limit=DONG_INPUT_LENGTH, code=True)}
{input_field('mold_note', 'Xác nhận khuôn hoặc thời gian chuẩn bị', limit=160)}</div>
</div>
<details class="action-panel" data-additional-fees hidden>
<summary>Dịch vụ và chi phí báo kèm <span data-fee-count></span></summary>
<p class="subtle">Nhập tổng phí đã gồm VAT cho mỗi phương án. Chọn <strong>Báo riêng</strong> để cộng một lần vào thành tiền hoặc <strong>Phân bổ</strong> để chia vào đơn giá.</p>
<div class="cost-services">{fees}</div></details>
<div data-cost-panel="materials">
<div class="panel-heading"><h3>Vật tư theo nhóm</h3><div class="filters">
<button type="button" class="secondary" data-jump-lot-prices>Chỉnh giá theo cỡ lô</button>
<button type="button" class="secondary" data-import-request-materials hidden>Lấy vật tư từ phiếu Kinh doanh</button>
<button type="button" data-pick-material>+ Thêm vật tư</button></div></div>
<p class="subtle" role="status" data-material-status></p>
<details class="cost-restore" data-restore-recipe hidden>
<summary>Lấy lại định mức khi Kinh doanh sửa quy cách</summary>
<label>Dòng sản phẩm cũ<select data-recipe-source></select></label>
<p data-recipe-preview></p>
<p>Chỉ dùng khi cùng công thức. Kiểm tra định mức, đơn vị, giá, nguồn cấp và tồn kho. Nhập lại giá theo cỡ lô và chi phí gia công.</p>
<button type="button" class="secondary" data-copy-recipe>Thêm vật tư từ dòng đã chọn</button></details>
<p class="subtle" data-request-material-status role="status" hidden></p>
<details class="action-panel" data-request-materials hidden><summary>Đối chiếu vật tư từ Kinh doanh</summary>
<p class="subtle">Liên kết từng dòng với vật tư tính giá hoặc ghi lý do bỏ.</p><div data-request-lines></div></details>
<details class="action-panel"><summary>Xác nhận định mức và tồn</summary><div class="profile-fields">
{input_field('rd_confirmation', 'Tham chiếu R&D xác nhận định mức')}
{input_field('warehouse_confirmation', 'Tham chiếu Kho xác nhận tồn')}
{input_field('labor_only_reason', 'Lý do nếu chỉ báo phí gia công')}
</div></details>
<label>Ngày dự kiến dùng vật tư của khách<input type="date" data-field="use_on">
<small>Để trống nếu chưa có lịch. Khi có ngày, ERP kiểm tra hạn lô trước khi cấn trừ.</small></label>
<p class="subtle">Giá chuẩn lấy từ danh mục theo đơn vị mua. Nếu nhà cung cấp báo giá khác theo số lượng, chọn “Chỉnh giá theo cỡ lô”.</p>
<div data-material-lines></div></div>
</section></template>"""


def line_template():
    fields = (input_field('basis', 'Định mức tính theo', options=BASES, required=True)
              + input_field('quantity', 'Lượng vật tư', required=True, limit=16, code=True)
              + input_field('unit', 'Đơn vị định mức', limit=40)
              + input_field('per', 'Cho bao nhiêu đơn vị?', limit=13, code=True)
              + input_field('loss', 'Hao hụt (%)', limit=10, code=True)
              + input_field('available', 'Tồn Life Gift phân bổ', limit=16, code=True)
              + input_field('moq', 'Mua tối thiểu', limit=16, code=True)
              + input_field('order_multiple', 'Bội số đặt mua', limit=16, code=True))
    overrides = (input_field('override_price', 'Đơn giá vốn riêng theo đơn vị mua (đồng)', limit=DONG_INPUT_LENGTH, code=True)
                 + input_field('price_note', 'Lý do điều chỉnh', limit=160)
                 + input_field('price_reference', 'Nguồn giá / mã báo giá NCC', limit=160)
                 + '<label>Hạn đơn giá vốn<input type="date" data-field="price_valid_until"></label>')
    supply = (input_field('supply', 'Bên cấp đã xác nhận', options={'': 'Chọn bên cấp'} | SUPPLY_OPTIONS)
              + input_field('customer_quantity', 'Lượng khách cấp được Kho xác nhận (ĐVT mua)', limit=16, code=True))
    return f"""<template id="cost-line"><details class="action-panel" data-material-line>
<summary><span data-material-label></span><span data-film-label></span></summary><input type="hidden" data-field="material">
<section class="paid-stock" data-paid-stock hidden></section>
<label class="quote-check" data-estimate-choice><input type="checkbox" data-field="supplier_estimate"> Dùng giá tạm từ NCC</label>
<div class="profile-fields" data-estimate-fields hidden>
{input_field('estimate_price', 'Đơn giá tạm trước VAT (đồng/đơn vị mua)', limit=DONG_INPUT_LENGTH, code=True)}
{input_field('estimate_supplier', 'Nhà cung cấp hoặc mã báo giá', limit=160)}
<label>Giá tạm có hiệu lực đến (nếu có)<input type="date" data-field="estimate_until"></label>
</div>
<div class="profile-fields" data-link-request hidden>
<label>Liên kết dòng Kinh doanh<select data-field="request_line"></select></label>
{input_field('supply_reason', 'Lý do thay đổi bên cấp', limit=160)}</div>
<div class="profile-fields material-inputs"><label>Nhóm vật tư<select data-field="group"></select></label>{fields}</div>
<div class="film-guide" data-film-guide hidden><strong>Định mức màng ép vỉ</strong>
<p data-film-help></p><button type="button" class="secondary" data-film-piece hidden>Chuyển sang tính theo viên</button><div class="profile-fields" data-film-lots></div>
<p data-film-preview aria-live="polite"></p></div>
<div class="profile-fields">{supply}{input_field('markup_override', 'Cộng trên giá vốn riêng (%)', limit=10, code=True)}</div>
<label class="quote-check" data-legacy-supply hidden><input type="checkbox" data-field="supplied"> Khách cấp toàn bộ theo báo giá cũ</label>
<details class="action-panel" data-tier-editor><summary>Đơn giá riêng theo cỡ lô</summary>
<p class="subtle">Để trống để dùng giá chung và tự tính lượng mua. Nếu mua nhiều để được giá tốt, nhập giá trước VAT và tổng lượng đặt mua cho từng cỡ lô. Lượng mua gồm cả phần dư.</p>
<div class="profile-fields" data-tier-inputs></div></details>
<details class="action-panel" data-standard-price><summary>Nguồn giá vốn</summary><p class="subtle" data-price-source></p>
<div class="profile-fields">{overrides}</div>
</details>
<div class="cost-line-actions">
<button type="button" data-pick-material>+ Thêm vật tư</button>
<button type="button" class="secondary" data-delete-material>Bỏ vật tư</button></div></details></template>"""


def material_summary(line, original=None):
    title = f'<strong>{escape(line["code"])} · {escape(line["name"])}</strong>'
    group = COMPONENT_GROUPS.get(line.get('group', ''))
    details = [group[0]] if group else []
    unit = escape(line['unit'])
    if original and not line.get('film') and original.get('quantity'):
        basis = BASES.get(original.get('basis'), 'đơn vị')
        norm = f'{original["quantity"]} {original.get("unit") or line["unit"]} / {original.get("per") or 1} {basis.lower()}'
        details.append(f'Định mức {escape(norm)} · Hao hụt {display_decimal(line.get("loss", "0"))}%')
    if film := line.get('film'):
        detail = (f'{money(film["blisters"])} vỉ ({money(film["per_sale"])} vỉ/đơn vị bán)')
        if film['by_lot']:
            detail += ' · Đã nhập cả lô gồm hao hụt'
        else:
            detail += (f' · {display_decimal(film["amount"])} {escape(film["unit"])} / {money(film["per"])} '
                       f'{escape(film["basis"])} × {display_decimal(film["count"])} {escape(film["basis"])} '
                       f'· Hao hụt {display_decimal(line["loss"])}%')
        details.append(detail)
    details.append(f'Dùng {display_decimal(line["used"])} {unit}')
    if line.get('paid_draws'):
        details.append(f'Tồn khách đã trả {display_decimal(line["paid_used"])} {unit} '
                       f'({money(line["paid_value"])} đ theo giá gốc) · Chỉ tính tiền {display_decimal(line["company_used"])} {unit}')
    if line.get('paid_skip'):
        details.append('Không dùng tồn khách · ' + escape(line['paid_skip']))
    if line.get('customer_used', '0') != '0':
        details.append(f'Khách cấp {display_decimal(line["customer_used"])} · Life Gift dùng {display_decimal(line["company_used"])}')
    elif line['supplied'] and not line.get('paid_draws'):
        details.append('Khách cung cấp')
    details.extend([f'Đơn giá vốn {money(line["rate"])} đ/{unit}', f'Giá vốn {money(line["cost"])} đ'])
    if 'base_rate' in line:
        details.append(f'Giá riêng theo cỡ lô · Giá chung {money(line["base_rate"])} đ/{unit}')
    if 'markup_override' in line:
        details.append(f'Cộng giá riêng {display_decimal(line["markup_override"])}%')
    if 'purchase' in line:
        details.extend([f'Tồn phân bổ {display_decimal(line["available"])}', f'Thiếu {display_decimal(line["shortage"])}',
                        f'Cần mua {display_decimal(line["purchase"])}'])
    details.append(f'Mua dư {display_decimal(line["balance"])} {unit} ({money(line["balance_cost"])} đ)')
    if 'company_used' in line and 'purchase' in line:
        remaining = (Decimal(line['closing_stock']) if 'closing_stock' in line else
                     Decimal(line['available']) + Decimal(line['purchase']) - Decimal(line['company_used']))
        details.append(f'Tồn dự kiến sau sản xuất {display_decimal(describe_number(remaining))} {unit}')
    details.extend(escape(line[key]) for key in ('reason', 'price_reference') if line.get(key))
    if line.get('price_source') == 'catalog' and line.get('price_updated_at'):
        details.append('Giá danh mục cập nhật ' + escape(line['price_updated_at'][:10]))
    elif line.get('price_source') == 'supplier_estimate':
        details.append('Giá tạm từ NCC')
    elif line.get('price_source') == 'override':
        details.append('Đơn giá nhập riêng')
    if line.get('price_valid_until'):
        details.append(f'Giá vốn có hiệu lực đến {date.fromisoformat(line["price_valid_until"]):%d/%m/%Y}')
    return '<li>' + ' · '.join([title, *details]) + '</li>'


def checking_panel(product, expiry):
    points = review_points(product, expiry)
    if not points:
        return '<p class="cost-check-clear">Đã đối chiếu số liệu · Chưa có cảnh báo tự động.</p>'
    items = []
    for message, quantities in points.items():
        levels = ', '.join(money(quantity) for quantity in quantities)
        items.append(f'<li><strong>{levels} {escape(product["unit"])}</strong><span>{escape(message)}</span></li>')
    return (f'<details class="cost-check-list" open><summary>Cần đối chiếu ({len(points)})</summary>'
            f'<ul>{"".join(items)}</ul></details>')


def cost_groups(tier, provisional):
    labor_cost = labor_basis(tier) if provisional else tier.get('labor_cost_total', tier['labor_cost'])
    amounts = {'Vốn gia công ước tính' if provisional else 'Gia công': labor_cost}
    for line in tier['lines']:
        fallback = 'Nguyên liệu' if line['kind'] == 'material' else 'Bao bì'
        label = COMPONENT_GROUPS.get(line.get('group'), (fallback,))[0]
        amounts[label] = amounts.get(label, 0) + line['cost']
    entries = ''.join(f'<div><dt>{label}</dt><dd>{money(amount)} đ</dd></div>' for label, amount in amounts.items())
    return f'<dl class="cost-group-totals" aria-label="Cấu thành giá vốn của lô">{entries}</dl>'


def cost_summary(snapshot, *, internal=True, valid_until='', lead_time=''):
    if not snapshot:
        return ''
    products = []
    fee_only = snapshot.get('quote_mode') == 'fee'
    inputs = snapshot.get('inputs', {}).get('products', ())
    for i, product in enumerate(snapshot['products']):
        original = inputs[i].get('components', ()) if i < len(inputs) else ()
        rows = []
        headings = ('Số lượng', 'Đơn giá trước VAT', 'Đơn giá gồm VAT', 'Phí thu riêng', 'Thành tiền')
        if internal:
            headings += ('Doanh thu tính lãi (đ)', 'Lợi nhuận dự tính (đ)', 'Biên lãi (%)')
        fixed = product.get('fixed_labor', fee_only or snapshot.get('inputs', {}).get('book') == BOOK_ID)
        if fixed and not product.get('fixed_labor'):
            product = product | {'fixed_labor': True}
        checks = checking_panel(product, valid_until or validity_date(date.fromisoformat(today()))) if internal else ''
        for tier in product['tiers']:
            if not internal and tier.get('omit'):
                continue
            lines = ''
            if internal:
                used = ''.join(material_summary(line, original[j] if j < len(original) else None)
                               for j, line in enumerate(tier['lines']))
                method = f'Mốc từ {money(tier["breakpoint"])}' if tier['breakpoint'] else escape(tier['labor_note'])
                amount = display_decimal(str(tier.get('labor_quantity', tier['produced'])))
                labor_unit = tier.get('labor_unit', 'đơn vị')
                mold_note = product.get('mold_note', '')
                estimate = tier_profit(product, tier)
                provisional = fixed and 'labor_cost_total' not in tier
                labor_note = ('Giá bán gia công đã chốt, không cộng thêm lãi' if fixed else
                              f'Biên gia công {display_decimal(product["labor_margin"])}%')
                if 'director_fee' in tier:
                    labor_note = 'TGĐ chốt đơn giá gia công riêng cho lô này'
                elif 'director_margin' in product:
                    labor_note = f'Biên gia công TGĐ chọn {display_decimal(product["director_margin"])}%'
                if 'reference_rate' in tier:
                    labor_note += f' · Giá chung tham khảo {money(tier["reference_rate"])} đ/{escape(labor_unit)}'
                if provisional:
                    basis = tier.get('tariff_rate', tier.get('standard_rate', tier['rate']))
                    labor_note += (f' · Vốn ước tính {100 - TARIFF_MARGIN}% × {money(basis)} đ/{escape(labor_unit)}'
                                   f' × {escape(amount)} {escape(labor_unit)} = {money(labor_basis(tier))} đ')
                elif fixed:
                    labor_note += f' · Vốn thực tế cả lô {money(labor_basis(tier))} đ'
                if fixed:
                    sale = tier.get("labor_sale", tier["labor_cost"])
                    gain = sale - labor_basis(tier)
                    labor_note += f' · Lãi gia công {money(gain)} đ'
                    if sale:
                        labor_note += f' · Biên đạt {Decimal(gain)*100/sale:.2f}%'.replace('.', ',')
                if 'target_margin' in tier:
                    labor_note += f' · Biên tổng TGĐ chọn {display_decimal(tier["target_margin"])}% trước làm tròn'
                if product.get('density'):
                    labor_note += f' · Tỷ trọng {escape(display_decimal(product["density"]))} g/ml'
                if product.get('water_grams'):
                    labor_note += f' · Khối lượng xác nhận {escape(product["water_grams"])} g/gói'
                lines = (cost_groups(tier, provisional)
                         + f'<p>Gia công {escape(amount)} {escape(labor_unit)} × {money(tier["rate"])} đ '
                         f'= {money(tier.get("labor_sale", tier["labor_cost"]) if fixed else tier["labor_cost"])} đ · {method}</p>'
                         + ('' if fee_only else f'<p>Cộng giá theo nhóm · Nguyên liệu {product["material_markup"]}% · '
                                                f'Bao bì {product["packaging_markup"]}%</p>')
                         + f'<p>{labor_note} · Bước làm tròn {money(product["rounding"])} đ</p>'
                         + f'<p>Doanh thu tính lãi trước VAT {money(estimate["revenue"])} đ · '
                         f'Giá vốn mua dư tính vào lãi {money(estimate["surplus_cost"])} đ</p>'
                         + (f'<p>Xác nhận khuôn · {escape(mold_note)}</p>' if mold_note else '')
                         + ''.join(f'<p>{label} · {escape(product[key])}</p>'
                                   for key, label in (('rd_confirmation', 'R&D xác nhận định mức'),
                                                      ('warehouse_confirmation', 'Kho xác nhận tồn'),
                                                      ('labor_only_reason', 'Lý do chỉ báo phí gia công'))
                                   if product.get(key))
                         + (f'<ul>{used}</ul>' if used else ''))
                if tier.get('use_on'):
                    lines += f'<p>Dự kiến dùng vật tư · {date.fromisoformat(tier["use_on"]):%d/%m/%Y}</p>'
                elif any(line.get('paid_draws') for line in tier.get('lines', [])):
                    lines += '<p class="alert">Chưa có ngày dự kiến sử dụng. Kiểm tra lại hạn vật tư trước khi chốt lịch.</p>'
            balance = f'<p>Tổng thu riêng MOQ {money(tier["balance_fee"])} đ</p>' if tier['balance_fee'] else ''
            if any(tier.get(key,{}).get('state')=='stored' for key in ('material_moq','packaging_moq')):
                balance += '<p>Khoản lưu kho đã nằm trong tổng thanh toán. Khi tái đơn, khách không trả lại tiền cho phần này.</p>'
            moq_notes = ''.join(f'<p>{label} · {MOQ_OPTIONS[decision["state"]]}'
                                + (f' · {money(decision["amount"])} đ gồm VAT' if decision['amount'] else '')
                                + '</p>' for key, label in (('material_moq', 'Phần mua dư nguyên liệu'),
                                                            ('packaging_moq', 'Phần mua dư bao bì'))
                                if (decision := tier.get(key)))
            fee_notes = ''.join(f'<p>{fee["label"]} · {FEE_STATES[fee["state"]]}'
                                + (f' · {money(fee["amount"])} đ gồm VAT' if fee['amount'] is not None else '')
                                + '</p>' for fee in tier.get('additional_fees', ()))
            mold_fee = tier.get('mold_fee', 0)
            mold = f'<p>Phí khuôn một lần {money(mold_fee)} đ gồm VAT</p>' if mold_fee else ''
            product_note = product.get('customer_note', '')
            tier_note = tier.get('customer_note', '')
            notes = ''.join(f'<p class="record-text"><strong>{label}</strong> {escape(note)}</p>'
                            for label, note in (('Ghi chú sản phẩm', product_note), ('Riêng mức này', tier_note)) if note)
            extras = separate_charges(tier)
            cells = (f'{money(tier["quantity"])} {escape(product["unit"])}', money(tier['before_vat']),
                     money(tier['after_vat']), money(extras), money(tier['total']))
            if internal:
                if tier.get('khvt'):
                    source = 'KHVT · Không gửi khách' if tier.get('omit') else 'KHVT đề xuất'
                    cells = (cells[0] + f'<small class="cost-new-size">{source}</small>', *cells[1:])
                amount = money(estimate['profit']) + (' *' if provisional else '')
                ratio = ('—' if estimate['margin'] is None else
                         format(estimate['margin'], '.2f').replace('.', ',') + '%')
                tone = 'cost-loss' if estimate['profit'] < 0 else 'cost-gain'
                cells += (money(estimate['revenue']), f'<strong class="{tone}">{amount}</strong>', f'<strong class="{tone}">{ratio}</strong>')
            amounts = ''.join(f'<td data-label="{label}">{value}</td>' for label, value in zip(headings, cells, strict=True))
            details = balance + mold + moq_notes + fee_notes + notes + lines
            if details:
                caption = f'Giá vốn phương án {money(estimate["cost"])} đ' if internal else 'Chi tiết phương án'
                if internal and provisional:
                    caption += ' · vốn chuẩn'
                details = (f'<details class="action-panel"><summary aria-label="{caption} · {money(tier["quantity"])} '
                           f'{escape(product["unit"])}">{caption}</summary>{details}</details>')
            rows.append(f'<tr class="cost-tier-values">{amounts}</tr>')
            if details:
                rows.append(f'<tr class="cost-tier-evidence"><td colspan="{len(cells)}">{details}</td></tr>')
        headers = ''.join(f'<th scope="col">{label}</th>' for label in headings)
        explanation = ''
        if internal:
            explanation = ('<p class="cost-profit-note">Biên lãi = lợi nhuận / doanh thu trước VAT. '
                           'Loại trừ vật tư khách trả trước để lưu kho, phí khuôn và dịch vụ thu riêng hoặc phân bổ. '
                           'Phần mua dư bán đứt vẫn tính vào lãi.</p>')
            if fixed and any('labor_cost_total' not in tier for tier in product['tiers']):
                notice = 'Vốn gia công ước tính theo đơn giá khi KHVT lập phương án. Khi Giám đốc điều chỉnh giá bán, vốn giữ nguyên.'
                explanation += f'<p class="cost-profit-note">* {notice} Có thể nhập giá vốn cả lô trong Số lượng và điều kiện.</p>'
        products.append(f'<article class="cost-compare-product"><h3>{escape(product["name"])}</h3>'
                        f'<p>{escape(product["specification"])} · VAT {escape(str(product["vat"]))}% · Đơn vị tiền: đồng</p>{checks}'
                        f'<table class="cost-compare" aria-label="So sánh các mức số lượng"><thead><tr>{headers}</tr></thead>'
                        f'<tbody>{"".join(rows)}</tbody></table>{explanation}</article>')
    source = f'<p class="subtle">Bảng gia công {escape(snapshot["labor_source"])}</p>' if internal and snapshot['labor_source'] else ''
    expiry = (f'đến {date.fromisoformat(valid_until):%d/%m/%Y}' if valid_until else
              f'{DEFAULT_VALIDITY_DAYS} ngày từ ngày ghi trên thư')
    delivery = f' · Giao dự kiến {escape(lead_time)}' if lead_time else ''
    letter_label = LETTER_LANGUAGES.get(snapshot.get('letter_language', 'vi'), 'Tiếng Việt')
    terms = f'<p class="record-text">{escape(snapshot["terms"])}</p>' if snapshot['terms'] else ''
    has_services = any(tier.get('additional_fees') for p in snapshot['products'] for tier in p['tiers'])
    scope_note = f'<p>{SERVICE_TERMS if has_services else EXCLUSIONS}</p>' if fee_only else ''
    return (f'<section class="panel cost-review"><div class="cost-review-heading"><h2>Bảng giá ERP</h2><span>{MODES.get(snapshot.get("quote_mode"), "Báo giá")}</span></div>{source}{scope_note}{"".join(products)}'
            f'<h3>Điều kiện gửi khách</h3><p>{letter_label} · Hiệu lực {expiry}{delivery}</p>{terms}</section>')


def revision_comparison(prior, current):
    from quotation_costing import document_changes, product_key

    old = (prior or {}).get('products', [])
    new = (current or {}).get('products', [])
    if not old or not new:
        return ''
    lines = []
    for index, row in enumerate(new, 1):
        matches = [p for p in old if p['name'] == row['name']]
        notes = []
        if len(matches) != 1 or sum(p['name'] == row['name'] for p in new) != 1:
            notes.append('Dòng mới hoặc trùng tên, cần đối chiếu thủ công')
        else:
            before = matches[0]
            notes = document_changes(before, row)
            if not notes and product_key(before) != product_key(row):
                notes.append('Kiểm tra quy cách và thông tin sản phẩm đã đổi')
            if before['values'].get('services') != row['values'].get('services'):
                notes.append('Dịch vụ đã đổi')
            for label, a, b in [('Thêm', row, before), ('Bỏ', before, row)]:
                sizes = sorted(set(a['quantities']) - set(b['quantities']))
                if sizes:
                    notes.append(label + ' ' + ', '.join(f'{n:,}'.replace(',', '.') for n in sizes) + ' ' + row['unit'])
        if notes:
            lines.append(f'<li><strong>{index}. {escape(row["name"])}</strong> · {escape(" · ".join(notes))}</li>')
    for p in old:
        if not any(r['name'] == p['name'] for r in new):
            lines.append(f'<li>Đã bỏ hoặc đổi tên · {escape(p["name"])}</li>')
    if not lines:
        return ''
    return ('<section class="panel cost-recovery"><h3>Thay đổi từ Kinh doanh</h3><ul>' + ''.join(lines) +
            '</ul><small>Nếu tệp thay đổi, đối chiếu bản mới trước khi dùng lại định mức.</small></section>')


def recovery_panel(quote, version, previous, draft, reused, fresh, source_fields):
    path = f'/quotations/{quote["id"]}/costing'
    partial = previous.get('partial')
    source = ('Bản nháp' if partial else 'Bản tính thử' if draft else 'Bảng đã trình') + f' · Phiên bản {version}'
    if fresh:
        return f'<p class="panel">Đang nhập mới. <a href="{path}">Quay lại bảng đã lưu</a></p>'
    if version == quote['version']:
        heading = 'Đã mở lại bản tính thử của anh/chị' if draft else 'Đã mở lại bảng tính đã trình'
        if partial:
            heading = 'Đã mở lại bản nháp riêng của anh/chị'
        note = 'Kiểm tra đơn giá, tồn kho và tính thử lại trước khi gửi.'
    elif reused:
        heading = f'Đã lấy lại bảng tính phiên bản {version} cho dòng {", ".join(reused)}'
        note = ('Đã giữ định mức và giá nhập riêng của các mức cũ. Mức mới dùng giá chung nếu chưa chỉnh. '
                'Kiểm tra giá danh mục hiện tại, tài liệu và xác nhận lại tồn kho trước khi gửi.')
    else:
        heading = 'Đối chiếu phiên bản trước'
        note = ('Chưa thể tự lấy lại định mức. Trong Giá vật tư, '
                'chọn “Lấy lại định mức” nếu sản phẩm vẫn dùng cùng công thức.')
    if draft and previous.get('saved_local'):
        source += ' · Đã lưu ' + escape(previous['saved_local'])
    if partial:
        summary = ''.join(f'<p>{escape(str(p.get("name") or "Sản phẩm"))} · {len(p["components"])} dòng vật tư</p>'
                          for p in previous['inputs']['products'])
    else:
        summary = cost_summary(previous, valid_until=source_fields.get('valid_until'), lead_time=source_fields.get('lead_time'))
    return f"""<section class="panel cost-recovery"><div class="panel-heading"><h2>{heading}</h2>
<a href="{path}?fresh=1">Nhập mới từ đầu</a></div><p>{note}</p>
<details><summary>{source} · Xem chi tiết để đối chiếu</summary>{summary}</details></section>"""


def page(db, quote, user, csrf, fields, initial, *, recovery='', snapshot=None, digest='', can_create_material=False):
    from quotation_views import finance_picker, text_input
    from quotations import sales_recipients

    identity = quote['id']
    books = rate_books(db)
    options = ''.join(f'<option value="{key}">{escape(book["sheet"])} · {escape(book["filename"])} · Bảng {key}</option>'
                      for key, book in books.items())
    recipients = ''.join(f'<option value="{escape(key)}"{" selected" if fields.get("result_recipient") == key else ""}>'
                         f'{escape(full or key)}</option>' for key, full in sales_recipients(db))
    actions = ('<div class="filters"><button name="action" value="submit" form="cost-quotation" formnovalidate>Gửi Kế toán xác nhận</button>'
               '<a class="back-link" href="#cost-quotation">Chỉnh bảng tính</a></div>'
               '<p class="alert" id="cost-preview-stale" role="status" hidden>Đã chỉnh báo giá. Tính thử lại trước khi gửi.</p>') if digest else ''
    current = quote['quantity'] if re.fullmatch(r'[0-9 ]{1,70}', quote['quantity']) else ''
    intake = quote_intake.load(db, identity, quote['version'])
    requested = (intake or {}).get('products')
    product = dict(name=quote['product'], specification=quote['specification'][:220], unit='', pack_size='',
                   quantities=current, components=[])
    if intake and 'lot' in intake:
        product.update(unit=intake['inputs']['intake_sale_unit'], pack_size=str(intake['pack_size']),
                       quantity_options=[{'quantity': str(amount)} for amount in [intake['lot'], *intake['alternatives']]])
    values = initial or dict(book=BOOK_ID, terms='', products=[product])
    if 'letter_language' not in values:
        values = values | {'letter_language': (intake or {}).get('inputs', {}).get('intake_letter_language') or 'vi'}
    scope = values.get('quote_mode') or (intake or {}).get('inputs', {}).get('intake_quote_mode') or 'full'
    language_options = ''.join(f'<option value="{key}">{label}</option>' for key, label in LETTER_LANGUAGES.items())
    scope_notes = {'full': 'Gia công, vật tư và bao bì theo quy cách.', 'fee': 'Báo công theo cỡ lô, có thể thêm dịch vụ.'}
    mode_options = ''.join(
        f'<label class="cost-scope-choice"><input type="radio" name="cost_scope" value="{key}"'
        f'{" checked" if key == scope else ""}><span><strong>{name}</strong><small>{scope_notes[key]}</small></span></label>'
        for key, name in MODES.items()
    )
    if requested:
        values = values | {'products': costing_rows(requested, initial['products'] if initial else [])}
    if recovery and initial and requested:
        by_line = {item.get('intake_line'): item for item in initial['products']}
        for product in values['products']:
            prior = by_line.get(product['intake_line'])
            if prior and prior.get('quantity_options'):
                old_sizes = {option['quantity'] for option in prior['quantity_options']}
                for option in product['quantity_options']:
                    if option['quantity'] not in old_sizes:
                        option['new_size'] = True
    request_details = [item | {
        'material_pending': [material_pending(row) for row in item['values'].get('material_requests', ())],
        'tier_readouts': {str(amount): quantity_breakdown(item, amount) for amount in item['quantities']},
    } for item in requested or ()]
    materials = material_choices(db,quote['customer_id'])
    new_material = ('<a href="/purchase-materials/new" target="_blank" rel="noopener">Tạo mã vật tư ở tab mới</a>'
                    if can_create_material else '')
    token = fields.get('draft_token')
    if token is None:
        token = draft_token(db, quote, user[0])
    recipes = prior_recipes(db, quote, user[0], intake)
    data = escape(json.dumps(dict(initial=values, materials=materials, books=books, requested=request_details, recipes=recipes,
                                 groups=COMPONENT_GROUPS), ensure_ascii=False))
    preview = cost_summary(snapshot, valid_until=fields.get('valid_until', ''), lead_time=fields.get('lead_time', ''))
    fields_html = (text_input('valid_until', 'Ngày hết hiệu lực', fields.get('valid_until', ''), kind='date', required=False)
                   + text_input('lead_time', 'Thời gian giao dự kiến (nếu đã xác nhận)', fields.get('lead_time', ''), required=False)
                   + finance_picker(db, fields.get('finance_reviewer', ''), user[0]))
    views = {'materials': 'Giá vật tư', 'labor': 'Chi phí gia công', 'commercial': 'Số lượng và điều kiện'}
    view = fields.get('cost_view', 'labor' if scope == 'fee' else 'materials')
    if view not in views:
        view = 'materials'
    tabs = ''.join(f'<button type="button" class="secondary" data-cost-view="{key}" '
                   f'aria-pressed="{str(key == view).lower()}">{label}</button>' for key, label in views.items())
    request_files = f'/quotations/{identity}/files/{quote["version"]}'
    brief = ('<details class="panel action-panel"><summary>Phiếu đầu vào Kinh doanh</summary>'
             f'{intake_summary(intake, file_base=request_files)}</details>') if intake else ''
    return f"""<header class="page-intro costing-header">
<a class="back-link" href="/quotations/{identity}">← BG-{identity:06d}</a>
<h1>Bảng tính báo giá</h1><p>{escape(quote['customer'])} · Phiên bản {quote['version']} · {len(values['products'])} sản phẩm</p></header>
{recovery}{preview}{actions}{brief}
<form id="cost-quotation" method="post" enctype="multipart/form-data" action="/quotations/{identity}/costing"
data-costing-form data-max-quantity-levels="{MAX_QUANTITY_LEVELS}" data-max-input="{MAX_INPUT}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{escape(str(fields.get('revision', quote['revision'])))}">
<input type="hidden" name="draft_token" value="{escape(token)}">
<input type="hidden" name="estimate_digest" value="{digest}"><input type="hidden" name="calculation">
<input type="hidden" name="cost_view" value="{view}">
<textarea hidden id="cost-data">{data}</textarea>
<button type="submit" name="action" value="preview" formnovalidate hidden>Tính thử</button>
<div class="cost-draft-tools">
<span id="cost-save-status" role="status">Tự lưu đang bật</span>
<button class="secondary" type="button" id="cost-save-draft">Lưu nháp</button>
<button type="button" id="cost-clarify-link" aria-controls="cost-clarify" hidden>Trả Kinh doanh sửa</button></div>
<details class="panel cost-clarify" id="cost-clarify"{' open' if fields.get('action') == 'clarify' else ''}>
<summary>Yêu cầu Kinh doanh chỉnh sửa</summary>
<p>Kinh doanh chỉ nhận nội dung yêu cầu bên dưới. Khi nhận lại phiếu, mở bảng tính bằng tài khoản đang lập để tiếp tục.</p>
<label>Thông tin cần sửa<textarea name="clarify_note" maxlength="1500" rows="2" placeholder="Ví dụ, xác nhận số gói mỗi hộp và khối lượng mỗi gói.">{escape(fields.get('clarify_note', ''))}</textarea></label>
<button type="submit" formnovalidate name="action" value="clarify">Lưu nháp và trả Kinh doanh</button></details>
<fieldset class="cost-scope"><legend>Phạm vi báo giá</legend><div>{mode_options}</div></fieldset>
<p data-fee-exclusions class="subtle" hidden>Không tính nguyên liệu, tá dược và bao bì. Nếu chỉ báo công, giữ các dịch vụ ở mức “Không áp dụng”.</p>
<nav class="cost-switcher" aria-label="Các phần của bảng tính báo giá">{tabs}</nav>
<div class="filters" data-cost-panel="materials"{' hidden' if view != 'materials' else ''}>
<a href="{LIBRARY_URL}" target="_blank" rel="noopener">Danh mục giá vật tư</a>
<a href="/purchase-materials/customer-stock?customer={quote['customer_id']}" target="_blank" rel="noopener">Vật tư khách lưu kho</a></div>
<section class="panel" data-cost-panel="labor"{' hidden' if view != 'labor' else ''}>
<label>Bảng chi phí gia công<select id="cost-book"><option value="">Dùng chi phí gia công riêng</option>{options}</select></label>
<p class="subtle">ERP chọn mốc giá theo sản lượng gia công của từng sản phẩm.</p>
<a href="{LABOR_LIBRARY_URL}" target="_blank" rel="noopener">Mở bảng chi phí gia công đã nạp</a></section>
<div id="cost-products"></div><div class="filters" data-cost-panel="commercial"{' hidden' if view != 'commercial' else ''}>
<button type="button" id="cost-add-product"{' hidden' if requested else ''}>Thêm sản phẩm</button></div>
<section class="panel" data-cost-panel="commercial"{' hidden' if view != 'commercial' else ''}><h2>Điều kiện gửi khách</h2><div class="profile-fields">
<label>Ngôn ngữ thư báo giá<select id="cost-language">
{language_options}</select></label>{fields_html}
<label>Nhân viên Kinh doanh nhận PDF<select name="result_recipient"><option value="">Theo người gửi yêu cầu</option>{recipients}</select></label></div>
<p class="subtle">Để trống ngày hết hiệu lực để áp dụng {DEFAULT_VALIDITY_DAYS} ngày từ ngày ghi trên thư.</p>
{note_editor('Ghi chú chung trên thư báo giá', 'id="cost-terms"', 1200, GENERAL_NOTES)}
<div data-letter-english><p class="subtle">Điền bản tiếng Anh cho quy cách và ghi chú tại từng sản phẩm. Ô dịch để trống sẽ dùng nguyên văn nội dung đã nhập.</p>
<div class="profile-fields"><label>Ghi chú chung bằng tiếng Anh<textarea id="cost-terms-en" maxlength="1200" rows="2"></textarea></label>
<label>Thời gian giao dự kiến bằng tiếng Anh<input id="cost-delivery-en" maxlength="160"></label></div></div></section>
<p class="alert" role="alert" id="cost-error" hidden></p>
<p class="subtle">ERP tự lưu nháp riêng khi nhập, kể cả khi chưa đủ giá. Tính thử và kiểm tra trước khi gửi Kế toán.</p>
<div class="filters cost-calculate-actions"><button name="action" value="preview" formnovalidate>Tính thử</button>
<button class="secondary" name="action" value="preview_pdf" formtarget="_blank" formnovalidate>Xem trước thư PDF</button></div></form>
{product_template()}{quantity_template()}{line_template()}
<dialog id="cost-picker" aria-labelledby="cost-picker-title"><div class="panel-heading"><h2 id="cost-picker-title">Chọn vật tư</h2><button type="button" id="cost-close-picker">Đóng</button></div>
<div class="profile-fields"><label>Tìm mã, tên hoặc nhóm<input id="cost-search" type="search" placeholder="Gói hút ẩm, vỏ nang, PVC…"></label>
<label>Nhóm vật tư<select id="cost-kind"><option value="">Tất cả</option><option value="material">Nguyên liệu, tá dược và vỏ nang</option>
<option value="packaging">Bao bì và vật tư đóng gói</option>{material_options()}</select></label></div>
<p class="subtle" role="status" id="cost-results"></p>
<p class="subtle">Vật tư chưa nhập kho vẫn dùng được để báo giá. Nếu mới có giá tạm, để trống đơn giá khi tạo mã.</p>
<div class="filters">{new_material}<button type="button" class="secondary" id="cost-refresh-materials">Nạp mã vật tư mới</button></div>
<div id="cost-options" tabindex="0" aria-label="Danh sách vật tư"></div>
<button type="button" id="cost-confirm-materials" disabled>Thêm vật tư đã chọn</button></dialog>
<script src="/quotation-costing.js" defer></script>"""
