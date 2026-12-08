import json
import re
from html import escape

from quotation_costing import BASES, LIBRARY_URL, material_choices, money, rate_books


def library(db, csrf, editable):
    books = rate_books(db)
    rate_options = ''.join(f'<option value="{key}">{escape(row["code"])} · {escape(row["name"])} '
                           f'({escape(row["unit"])})</option>' for key, row in material_choices(db).items())
    forms = f"""<section class="panel"><h2>Nạp bảng chi phí gia công</h2>
<form method="post" action="{LIBRARY_URL}" enctype="multipart/form-data">
<input name="csrf" type="hidden" value="{csrf}"><input name="action" type="hidden" value="import">
<div class="profile-fields"><label>Bảng chi phí gia công XLSX<input type="file" name="attachment" accept=".xlsx" required></label>
<label>Tên tab trong Excel<input name="sheet" value="07.12" maxlength="31" required></label></div>
<p class="subtle">Chọn tab ghi chi phí trước VAT, theo dạng sản phẩm, quy cách và mốc số lượng.</p>
<button>Nạp bảng giá</button></form></section>
<section class="panel"><h2>Đơn giá vốn vật tư</h2><form method="post" action="{LIBRARY_URL}">
<input name="csrf" type="hidden" value="{csrf}"><input name="action" type="hidden" value="rate">
<div class="profile-fields"><label>Nguyên liệu, bao bì<select name="material" required>
<option value="">Chọn mã vật tư</option>{rate_options}</select></label>
<label>Đơn giá vốn trước VAT (đồng theo đơn vị mua)<input name="price" type="number" min="0" max="9999999999" required></label>
</div><button>Lưu đơn giá</button></form></section>""" if editable else ''
    histories = []
    for key, book in books.items():
        rows = ''.join(f'<li><strong>{escape(profile["form"])} · {escape(profile["pack"])}</strong> '
                       + ' · '.join(f'Từ {money(count)}: {money(price)} đ' for count, price in profile['tiers']) + '</li>'
                       for profile in book['profiles'])
        histories.append(f'<details class="action-panel"><summary>Bảng {key} · {escape(book["filename"])} · '
                         f'{escape(book["sheet"])} · {book["created_at"]} UTC</summary><ul>{rows}</ul></details>')
    entries = ''.join(f'<li>{escape(row["code"])} · {escape(row["name"])} · {money(row["price"])} đ/{escape(row["unit"])}</li>'
                      for row in material_choices(db).values() if row['price'] is not None)
    return f"""<a class="back-link" href="/quotations">← Báo giá</a><h1>Bảng giá gia công và vật tư</h1>{forms}
<section class="panel"><h2>Bảng gia công đã nạp</h2>{''.join(histories) or '<p>Chưa có bảng gia công.</p>'}</section>
<section class="panel"><details class="action-panel"><summary>Đơn giá vật tư đã lưu</summary><ul>{entries}</ul></details></section>"""


def input_field(key, label, *, options=None, required=False, limit=160, code=False):
    attr = f'data-field="{key}"' + (' required' if required else '')
    if options is not None:
        control = f'<select {attr}>' + ''.join(f'<option value="{escape(value)}">{escape(name)}</option>'
                                              for value, name in options.items()) + '</select>'
    else:
        control = f'<input {attr} maxlength="{limit}"' + (' inputmode="decimal"' if code else '') + '>'
    return f'<label>{label}{control}</label>'


def product_template():
    required = dict(required=True)
    metrics = (
        input_field('name', 'Tên sản phẩm', **required) + input_field('specification', 'Quy cách thành phẩm', limit=220, **required)
        + input_field('unit', 'Đơn vị bán', limit=24, **required)
        + input_field('pack_size', 'Số gói / viên trên mỗi thành phẩm', limit=7, code=True, **required)
        + input_field('quantities', 'Số lượng từng mức, cách nhau bằng khoảng trắng', limit=85, **required)
        + input_field('vat', 'VAT (%)', limit=10, code=True, **required)
    )
    margins = (input_field('material_markup', 'Cộng trên giá vốn nguyên liệu (%)', limit=10, code=True)
               + input_field('packaging_markup', 'Cộng trên giá vốn bao bì (%)', limit=10, code=True)
               + input_field('labor_margin', 'Biên lợi nhuận gia công trên giá bán (%)', limit=10, code=True)
               + input_field('rounding', 'Làm tròn đơn giá trước VAT', options={
                   '1': 'Đến đồng', '100': 'Lên 100 đồng', '1000': 'Lên 1.000 đồng'}))
    return f"""<template id="cost-product"><section class="panel cost-product" data-product>
<div class="panel-heading"><h2 data-product-title>Sản phẩm</h2><button type="button" class="secondary" data-delete-product>Bỏ sản phẩm</button></div>
<div class="profile-fields">{metrics}</div>
<div class="profile-fields"><label>Dạng gia công và quy cách<select data-field="profile" required></select></label>
{input_field('manual_labor', 'Chi phí riêng khi dưới mốc hoặc chưa có quy cách (đ/đơn vị gia công)', limit=10, code=True)}
{input_field('labor_note', 'Lý do áp dụng chi phí gia công riêng')}</div>
<details class="action-panel"><summary>Tỷ lệ giá bán, làm tròn và phí MOQ</summary>
<p class="subtle">ERP điền tỷ lệ tham khảo 40% nguyên liệu, 20% bao bì và biên gia công 28%. Kiểm tra theo từng đơn.</p>
<div class="profile-fields">{margins}</div>
<label class="quote-check"><input type="checkbox" data-field="charge_moq"> Tính tiền phần mua dư theo MOQ vào phương án gửi khách</label></details>
<div class="panel-heading"><h3>Nguyên liệu, bao bì và vật tư</h3><button type="button" data-pick-material>Chọn vật tư</button></div>
<div data-material-lines></div>
<label>Ghi chú cho sản phẩm trên thư gửi khách<textarea data-field="customer_note" maxlength="320" rows="2"></textarea></label>
</section></template>"""


def line_template():
    fields = (input_field('quantity', 'Định mức', required=True, limit=16, code=True)
              + input_field('unit', 'ĐVT của định mức', limit=40)
              + input_field('per', 'Trên số đơn vị', limit=10, code=True)
              + input_field('basis', 'Cơ sở tính', options=BASES)
              + input_field('loss', 'Hao hụt (%)', limit=10, code=True)
              + input_field('moq', 'Mua tối thiểu theo ĐVT mua', limit=16, code=True))
    overrides = (input_field('override_price', 'Đơn giá vốn riêng theo đơn vị mua (đồng)', limit=10, code=True)
                 + input_field('price_note', 'Lý do điều chỉnh', limit=160))
    return f"""<template id="cost-line"><details class="action-panel" data-material-line>
<summary data-material-label></summary><input type="hidden" data-field="material">
<div class="profile-fields">{fields}</div><div class="profile-fields">{overrides}</div>
<label class="quote-check"><input type="checkbox" data-field="supplied"> Khách cung cấp vật tư</label>
<button type="button" class="secondary" data-delete-material>Bỏ vật tư</button></details></template>"""


def cost_summary(snapshot, *, internal=True):
    if not snapshot:
        return ''
    products = []
    for product in snapshot['products']:
        for tier in product['tiers']:
            lines = ''
            if internal:
                used = ''.join(f'<li><strong>{escape(line["code"])} · {escape(line["name"])}</strong> · '
                               f'Dùng {escape(line["used"])} {escape(line["unit"])} · '
                               f'Đơn giá vốn {money(line["rate"])} đ · '
                               f'Giá vốn {money(line["cost"])} đ · Mua dư {escape(line["balance"])} '
                               f'{escape(line["unit"])} ({money(line["balance_cost"])} đ)'
                               f'{" · " + escape(line["reason"]) if line["reason"] else ""}'
                               f'{" · Khách cung cấp" if line["supplied"] else ""}</li>' for line in tier['lines'])
                method = f'Mốc từ {money(tier["breakpoint"])}' if tier['breakpoint'] else escape(tier['labor_note'])
                lines = (f'<details class="action-panel"><summary>Giá vốn phương án {money(tier["cost"])} đ</summary>'
                         f'<p>Gia công {money(tier["produced"])} đơn vị × {money(tier["rate"])} đ '
                         f'= {money(tier["labor_cost"])} đ · {method}</p>'
                         f'<p>Cộng nguyên liệu {product["material_markup"]}% · Bao bì {product["packaging_markup"]}% · '
                         f'Biên gia công {product["labor_margin"]}% · Bước làm tròn {money(product["rounding"])} đ</p>'
                         f'<ul>{used}</ul></details>')
            balance = f' · Phí MOQ {money(tier["balance_fee"])} đ' if tier['balance_fee'] else ''
            products.append(f'<article><h3>{escape(product["name"])} · {money(tier["quantity"])} {escape(product["unit"])}</h3>'
                            f'<p>Đơn giá {money(tier["before_vat"])} đ trước thuế · <strong>{money(tier["after_vat"])} đ gồm VAT '
                            f'{product["vat"]}%</strong>{balance} · Thành tiền <strong>{money(tier["total"])} đ</strong></p>{lines}</article>')
    source = f'<p class="subtle">Bảng gia công {escape(snapshot["labor_source"])}</p>' if internal and snapshot['labor_source'] else ''
    return f'<section class="panel"><h2>Bảng giá ERP</h2>{source}{"".join(products)}</section>'


def page(db, quote, user, csrf, fields, initial, *, snapshot=None, digest=''):
    from quotation_views import finance_picker, text_input
    from quotations import sales_recipients

    identity = quote['id']
    books = rate_books(db)
    options = ''.join(f'<option value="{key}">{escape(book["sheet"])} · {escape(book["filename"])} · Bảng {key}</option>'
                      for key, book in books.items())
    recipients = ''.join(f'<option value="{escape(key)}"{" selected" if fields.get("result_recipient") == key else ""}>'
                         f'{escape(full or key)}</option>' for key, full in sales_recipients(db))
    actions = ('<div class="filters"><button name="action" value="submit" form="cost-quotation">Gửi Kế toán xác nhận</button>'
               '<a class="back-link" href="#cost-quotation">Chỉnh bảng tính</a></div>') if digest else ''
    current = quote['quantity'] if re.fullmatch(r'[0-9 ]{1,70}', quote['quantity']) else ''
    values = initial or dict(book=next(iter(books), ''), terms='', products=[dict(name=quote['product'],
        specification=quote['specification'][:220], unit='', pack_size='', quantities=current, components=[])])
    data = escape(json.dumps(dict(initial=values, materials=material_choices(db), books=books), ensure_ascii=False))
    preview = cost_summary(snapshot)
    fields_html = (text_input('valid_until', 'Hiệu lực đến', fields.get('valid_until', ''), kind='date')
                   + text_input('lead_time', 'Thời gian giao dự kiến', fields.get('lead_time', ''))
                   + finance_picker(db, fields.get('finance_reviewer', ''), user[0]))
    return f"""<a class="back-link" href="/quotations/{identity}">← BG-{identity:06d}</a>
<header class="page-intro"><h1>Bảng tính giá gia công</h1><p>BG-{identity:06d} · {escape(quote['customer'])}</p>
<a href="{LIBRARY_URL}">Bảng giá gia công và vật tư</a></header>
{preview}{actions}
<form id="cost-quotation" method="post" enctype="multipart/form-data" action="/quotations/{identity}/costing" data-costing-form>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
<input type="hidden" name="estimate_digest" value="{digest}"><input type="hidden" name="calculation">
<textarea hidden id="cost-data">{data}</textarea>
<section class="panel"><label>Bảng chi phí gia công<select id="cost-book"><option value="">Dùng chi phí gia công riêng</option>{options}</select></label>
<p class="subtle">Chọn dạng và quy cách cho từng sản phẩm. ERP lấy mốc sản lượng đủ điều kiện theo số gói hoặc viên thực tế.</p></section>
<div id="cost-products"></div><div class="filters"><button type="button" id="cost-add-product">Thêm sản phẩm</button></div>
<section class="panel"><h2>Điều kiện gửi khách</h2><div class="profile-fields">{fields_html}
<label>Nhân viên Kinh doanh nhận PDF<select name="result_recipient"><option value="">Theo người gửi yêu cầu</option>{recipients}</select></label></div>
<label>Phạm vi giá và điều khoản trên thư báo giá<textarea id="cost-terms" maxlength="1200" rows="3"
placeholder="Bao gồm hoặc tính riêng bao bì, công bố, kiểm nghiệm và điều kiện thương mại nếu có"></textarea></label>
<p class="alert" role="alert" id="cost-error" hidden></p>
<div class="filters"><button name="action" value="preview" formnovalidate>Tính thử</button></div></section></form>
{product_template()}{line_template()}
<dialog id="cost-picker"><div class="panel-heading"><h2>Chọn vật tư</h2><button type="button" id="cost-close-picker">Đóng</button></div>
<label>Tìm mã hoặc tên<input id="cost-search" type="search"></label><p class="subtle" id="cost-results"></p>
<div id="cost-options" tabindex="0" aria-label="Danh sách vật tư"></div>
<button type="button" id="cost-confirm-materials">Thêm vật tư đã chọn</button></dialog>
<script src="/quotation-costing.js" defer></script>"""
