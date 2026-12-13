from collections import defaultdict
from decimal import Decimal
from datetime import date, timedelta
from html import escape

from crm import search_text
from material_catalog import MATERIAL_GROUPS, material_keywords, material_options
from purchase_budgets import ITEM_TYPES, RECEIVABLE_BUDGET_LINE, material_code, supplier_code
from products import today
from quotation_views import text_area, text_input
from quality import STATES as QUALITY_STATES, URL as QUALITY_URL


BUDGET_URL = '/purchase-budgets'
SUPPLIER_URL = '/suppliers'
MATERIAL_URL = '/purchase-materials'


def money(amount):
    return f'{amount:,}'.replace(',', '.') + ' ₫'


def form(path, csrf, action, contents, button, *, supplier=None, item=None):
    ids = ''.join(f'<input type="hidden" name="{key}" value="{value}">'
                  for key, value in (('supplier', supplier), ('item', item)) if value is not None)
    return f"""<form method="post" action="{path}"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="action" value="{action}">{ids}{contents}<button>{button}</button></form>"""


def header_fields(values):
    return (text_input('product', 'Sản phẩm', values.get('product', ''), limit=200)
            + text_area('note', 'Ghi chú dự chi', values.get('note', ''), required=False))


def budget_form(csrf, values):
    controls = form(f'{BUDGET_URL}/new', csrf, 'details', header_fields(values), 'Tạo hồ sơ dự chi')
    return f'<a class="back-link" href="{BUDGET_URL}">← Dự chi mua hàng</a><h1>Tạo hồ sơ dự chi</h1><section>{controls}</section>'


def budget_index(db, editable, *, show_costs=True):
    new = f'<a class="planning-primary" href="{BUDGET_URL}/new">Tạo hồ sơ dự chi</a>' if editable else ''
    query = """
        SELECT b.id,b.product,
               (SELECT count(*) FROM purchase_budget_suppliers WHERE budget_id=b.id),
               (SELECT min(arrival) FROM purchase_budget_suppliers WHERE budget_id=b.id),
               coalesce((SELECT sum(i.total) FROM purchase_budget_items i
                         JOIN purchase_budget_suppliers s ON s.id=i.supplier_id WHERE s.budget_id=b.id),0)
        FROM purchase_budgets b ORDER BY b.id DESC
    """ if show_costs else f"""
        SELECT b.id,b.product,count(DISTINCT s.id),min(s.arrival),0
        FROM purchase_budgets b JOIN purchase_budget_suppliers s ON s.budget_id=b.id
        JOIN purchase_budget_items i ON i.supplier_id=s.id
        WHERE {RECEIVABLE_BUDGET_LINE}
        GROUP BY b.id ORDER BY b.id DESC
    """
    records = []
    for identity, title, supplier_count, next_arrival, total in db.execute(query):
        date_label = f' · Ngày về sớm nhất {next_arrival}' if next_arrival else ''
        total_label = f'<span class="tag">{money(total)}</span>' if show_costs else ''
        records.append(f'<a class="work-row" href="{BUDGET_URL}/{identity}"><span>DC-{identity:06d}</span>'
                       f'<strong>{escape(title)}<small>{supplier_count} nhà cung cấp{date_label}</small></strong>'
                       f'{total_label}</a>')
    title = 'Dự chi mua hàng' if show_costs else 'Nhận hàng theo dự chi'
    description = ('Theo dõi chi phí dự kiến theo sản phẩm và nhà cung cấp.' if show_costs else
                   'Chọn hồ sơ để nhận lô theo từng dòng vật tư.')
    directories = f'<a class="back-link" href="{SUPPLIER_URL}">Danh mục nhà cung cấp</a>' if show_costs else ''
    return f"""<header class="operations-heading planning-heading"><div><h1>{title}</h1>
<p>{description}</p></div>{new}</header>
<div class="module-tools">{directories}
<a class="back-link" href="{MATERIAL_URL}">Danh mục vật tư</a></div>
<section class="panel">{"".join(records) or "<p>Chưa có hồ sơ dự chi.</p>"}</section>"""


def supplier_fields(choices, values, *, legacy=False):
    selected = str(values.get('supplier_ref') or '')
    options = ''.join(
        f'<option value="{identity}"{" selected" if selected == str(identity) else ""}>'
        f'{supplier_code(identity)} · {escape(name)}</option>' for identity, name in choices
    )
    placeholder = 'Giữ tên đã lưu' if legacy else 'Chọn mã nhà cung cấp'
    return ('<div class="profile-fields">'
            + f'<label>Nhà cung cấp<select name="supplier_ref"{"" if legacy else " required"}>'
              f'<option value="">{placeholder}</option>{options}</select></label>'
            + text_input('arrival', 'Ngày dự kiến hàng về', values.get('arrival', ''), kind='date') + '</div>')


def supplier_directory(db, editable, query):
    query = query.strip()[:120]
    records = []
    for identity, name, tax, phone in db.execute('SELECT id,name,tax_code,phone FROM suppliers ORDER BY name,id'):
        code = supplier_code(identity)
        if query.casefold() not in ' '.join(filter(None, (code, name, tax, phone))).casefold():
            continue
        records.append(f'<a class="work-row" href="{SUPPLIER_URL}/{identity}"><span>{code}</span>'
                       f'<strong>{escape(name)}</strong><span>{escape(tax or phone or "")}</span></a>')
    create = f'<a class="planning-primary" href="{SUPPLIER_URL}/new">Thêm nhà cung cấp</a>' if editable else ''
    access_note = '' if editable else '<p class="subtle">Tài khoản có quyền Kế hoạch và mua hàng có thể sửa thông tin nhà cung cấp.</p>'
    return f"""<header class="operations-heading planning-heading"><div><h1>Danh mục nhà cung cấp</h1></div>{create}</header>
<section class="panel">{access_note}<form class="directory-filter" action="{SUPPLIER_URL}" method="get">
<label>Tìm theo mã, tên, mã số thuế hoặc số điện thoại<input name="q" value="{escape(query)}" maxlength="120"></label>
<button>Tìm</button></form>{''.join(records) or '<p>Không có nhà cung cấp phù hợp.</p>'}</section>"""


def supplier_profile_fields(values):
    return ''.join(text_input(key, label, values.get(key, '') or '', kind=kind, limit=limit, required=key == 'name')
                   for key, label, kind, limit in (
                       ('name', 'Tên nhà cung cấp', 'text', 180), ('tax_code', 'Mã số thuế', 'text', 40),
                       ('phone', 'Điện thoại', 'tel', 40), ('email', 'Email', 'email', 200), ('address', 'Địa chỉ', 'text', 240),
                   ))


def directory_form(csrf, values):
    budget = values.get('budget', '')
    origin = f'<input type="hidden" name="budget" value="{escape(budget)}">' if budget else ''
    contents = form(f'{SUPPLIER_URL}/new', csrf, 'save', origin + supplier_profile_fields(values), 'Lưu nhà cung cấp')
    return f"""<a class="back-link" href="{SUPPLIER_URL}">← Danh mục nhà cung cấp</a>
<h1>Thêm nhà cung cấp</h1><section><p>ERP tự cấp mã nhà cung cấp khi lưu.</p>{contents}</section>"""


def directory_detail(db, supplier, editable, csrf, draft=None):
    identity, name, tax, phone, email, address = supplier
    values = dict(name=name, tax_code=tax, phone=phone, email=email, address=address)
    contact = ''.join(f'<li><strong>{label}</strong> {escape(values[key])}</li>' for key, label in
                      (('tax_code', 'Mã số thuế'), ('phone', 'Điện thoại'), ('email', 'Email'), ('address', 'Địa chỉ'))
                      if values[key])
    action = ''
    if editable:
        editor = form(f'{SUPPLIER_URL}/{identity}', csrf, 'save',
                      supplier_profile_fields(draft or values), 'Lưu thông tin')
        action = f'<details class="action-panel"{" open" if draft else ""}><summary>Sửa thông tin nhà cung cấp</summary>{editor}</details>'
    history = ''.join(
        f'<a class="work-row" href="{BUDGET_URL}/{budget}"><span>DC-{budget:06d}</span>'
        f'<strong>{escape(product)}<small>Dự kiến về {arrival}</small></strong><span>{money(total)}</span></a>'
        for budget, product, arrival, total in db.execute("""
            SELECT b.id,b.product,s.arrival,coalesce(sum(i.total),0)
            FROM purchase_budget_suppliers s JOIN purchase_budgets b ON b.id=s.budget_id
            LEFT JOIN purchase_budget_items i ON i.supplier_id=s.id
            WHERE s.supplier_ref=? GROUP BY s.id ORDER BY s.arrival DESC,s.id DESC
        """, (identity,))
    )
    materials = ''.join(
        f'<li><a href="{MATERIAL_URL}/{material}">{material_code(material, kind)} · {escape(label)}</a>'
        f'<small>{escape(unit)}</small></li>'
        for material, kind, label, unit in db.execute("""
            SELECT DISTINCT m.id,m.kind,m.name,m.unit
            FROM purchase_materials m JOIN purchase_budget_items i ON i.material_ref=m.id
            JOIN purchase_budget_suppliers bs ON bs.id=i.supplier_id WHERE bs.supplier_ref=? ORDER BY m.name,m.id
        """, (identity,))
    )
    return f"""<a class="back-link" href="{SUPPLIER_URL}">← Danh mục nhà cung cấp</a>
<h1>{supplier_code(identity)} · {escape(name)}</h1><section><ul>{contact}</ul>{action}</section>
<section class="panel"><h2>Vật tư đã lập dự chi</h2><ul>{materials or '<li>Chưa có mã vật tư liên kết.</li>'}</ul></section>
<section class="panel"><h2>Lịch sử dự chi</h2>{history or '<p>Chưa có hồ sơ dự chi liên kết.</p>'}</section>"""


def item_fields(materials, values, *, editing=False, legacy=False):
    options = []
    for identity, kind, name, unit, pack in materials:
        label = ' · '.join(value for value in (material_code(identity, kind), name, pack, unit) if value)
        selected = ' selected' if str(identity) == str(values.get('material_ref') or '') else ''
        options.append(f'<option value="{identity}"{selected}>{escape(label)}</option>')
    placeholder = 'Giữ vật tư nhập tay' if legacy else 'Chọn mã nguyên liệu hoặc bao bì'
    inputs = (('quantity', 'Số lượng'), ('unit_price', 'Đơn giá trước VAT (₫)'), ('vat', 'VAT (%)'))
    controls = (f'<label>Mã vật tư<select name="material_ref"{"" if legacy else " required"}>'
                f'<option value="">{placeholder}</option>{"".join(options)}</select></label>'
                '<p class="subtle">Dùng đơn vị tính chuẩn hiển thị trong mã vật tư.</p>')
    if editing:
        controls += ('<label class="quote-check"><input type="checkbox" name="confirm_unit" value="1">'
                     'Đã nhập lại số lượng và đơn giá theo đơn vị mới (nếu đổi đơn vị)</label>')
    return controls + '<div class="profile-fields">' + ''.join(
        text_input(key, label, values.get(key, ''), limit=40) for key, label in inputs
    ) + '</div>'


def material_index(db, editable, query):
    query = query.strip()[:120]
    term = search_text(query)
    entries = []
    for identity, kind, name, unit, pack, group in db.execute(
        'SELECT id,kind,name,unit,pack,catalog_group FROM purchase_materials ORDER BY name,id'
    ):
        label = MATERIAL_GROUPS[group][0] if group else ITEM_TYPES[kind]
        code = material_code(identity, kind)
        if term not in search_text(f'{code} {name} {pack} {label} {material_keywords(name, group)}'):
            continue
        entries.append(f'<a class="work-row" href="{MATERIAL_URL}/{identity}"><span>{code}</span>'
                       f'<strong>{escape(name)}<small>{escape(pack)}</small></strong><span>{label} · {escape(unit)}</span></a>')
    new = f'<a class="planning-primary" href="{MATERIAL_URL}/new">Thêm vật tư</a>' if editable else ''
    access_note = '' if editable else '<p class="subtle">Kế toán xem danh mục. Tài khoản có quyền Kế hoạch &amp; mua hàng nhập và sửa thông tin.</p>'
    return f"""<header class="operations-heading planning-heading"><h1>Danh mục vật tư</h1>{new}</header>
<p><a class="back-link" href="/purchase-materials/customer-stock">Vật tư khách lưu kho →</a></p>
<section class="panel">{access_note}<form class="directory-filter" method="get" action="{MATERIAL_URL}">
<label>Mã, tên, nhóm hoặc quy cách<input name="q" value="{escape(query)}"></label><button>Tìm</button></form>
{''.join(entries) or '<p>Không có vật tư phù hợp.</p>'}</section>"""


def material_profile(values, *, kind=None, has_price=False):
    controls = text_input('name', 'Tên vật tư', values.get('name', ''), limit=180)
    controls += text_input('pack', 'Quy cách hoặc cấp chất lượng', values.get('pack', ''), limit=200, required=False)
    selected = values.get('catalog_group', '')
    choices = material_options(kind, selected)
    prompt = 'Chọn nhóm vật tư' if not kind else ITEM_TYPES[kind] + ' · Chưa phân nhóm'
    placeholder = '' if selected else f'<option value="">{prompt}</option>'
    required = '' if kind else ' required'
    controls += f'<label>Loại vật tư<select name="catalog_group"{required}>{placeholder}{choices}</select></label>'
    if kind != 'material':
        controls += '<small>Gói hút ẩm thuộc nhóm Túi hút ẩm. Chọn Bao bì cấp 1 hoặc 2 khi chưa có nhóm cụ thể.</small>'
    if kind != 'packaging':
        controls += '<small>Với vỏ nang rỗng, chọn Vỏ nang và ghi cỡ 00, 0 hoặc 1 ở ô quy cách.</small>'
    if not kind:
        controls += text_input('unit', 'Đơn vị tính chuẩn', values.get('unit', ''), limit=40)
    if not has_price:
        controls += (f'<label>Đơn giá vốn trước VAT (đồng/đơn vị chuẩn)<input name="price" inputmode="numeric" '
                     f'maxlength="13" placeholder="125.000" value="{escape(values.get("price", ""))}">'
                     '<small>Để trống nếu chưa có giá.</small></label>')
    return controls


def material_new(csrf, values):
    controls = material_profile(values)
    return (f'<a class="back-link" href="{MATERIAL_URL}">← Danh mục vật tư</a><h1>Thêm vật tư</h1>'
            f'<section>{form(MATERIAL_URL + "/new", csrf, "save", controls, "Lưu vật tư")}</section>')


def stock_fields(db, draft, kind):
    options = ''.join(f'<option value="{key}"{" selected" if draft.get("owner_id") == str(key) else ""}>'
                      f'KH-{key:06d} · {escape(name)}</option>'
                      for key, name in db.execute('SELECT id,name FROM customers ORDER BY name,id'))
    owner = f'<label>Chủ hàng<select name="owner_id"><option value="">Life Gift</option>{options}</select></label>'
    if kind == 'packaging':
        owner += text_input('artwork', 'Phiên bản bao bì (ví dụ V2 hoặc Không in)', draft.get('artwork', ''), limit=80)
    return owner


def material_receipt_fields(draft, unit):
    return ''.join(text_input(key, label, draft.get(key, ''), kind=kind, limit=limit)
                   for key, label, kind, limit in (
                       ('lot', 'Mã lô', 'text', 80), ('manufactured', 'Ngày sản xuất', 'date', 10),
                       ('expiry', 'Hạn sử dụng', 'date', 10), ('quantity', f'Số lượng nhập ({escape(unit)})', 'text', 20),
                   ))


def material_lots_panel(db, identity, kind, unit, csrf, draft, warehouse, quality_visible, supplier_visible):
    current = today()
    upcoming = (date.fromisoformat(current) + timedelta(days=60)).isoformat()
    rows = []
    for lot_id, lot, manufactured, expiry, quantity, actor, case, quality_state, owner, label_id in db.execute("""
        SELECT r.id,r.lot,r.manufactured,r.expiry,r.quantity,r.received_by,q.id,q.status,c.name,t.artwork
        FROM material_lots r LEFT JOIN quality_lots q ON q.material_lot_id=r.id
        LEFT JOIN quality_stock_tags t ON t.material_lot_id=r.id LEFT JOIN customers c ON c.id=t.owner_id
        WHERE r.material_id=? ORDER BY r.expiry,r.id
    """, (identity,)):
        status = 'Hết hạn' if expiry < current else 'Sắp hết hạn' if expiry <= upcoming else 'Còn hạn'
        label = 'Chưa có xác nhận chất lượng' if not case else (
            'Được xuất dùng' if quality_state == 'released' and expiry >= current
            else 'Hết hạn sử dụng' if quality_state == 'released' else QUALITY_STATES[quality_state][0]
        )
        link = f'<a href="{QUALITY_URL}/{case}">{escape(lot)}</a>' if case and quality_visible else escape(lot)
        enroll = ''
        if warehouse and not case and expiry >= current:
            draft_lot = draft if draft.get('material_lot_id') == str(lot_id) else {}
            fields = (f'<input type="hidden" name="material_lot_id" value="{lot_id}">'
                      + stock_fields(db, draft_lot, kind)
                      + text_input('available_quantity', f'Số lượng thực tế còn ({escape(unit)})',
                                   draft_lot.get('available_quantity', ''), limit=20)
                      + text_input('receipt_ref', 'Số chứng từ nhập hoặc CoA', draft_lot.get('receipt_ref', ''),
                                   limit=120, required=False))
            action = form(f'{MATERIAL_URL}/{identity}', csrf, 'enroll_existing_lot', fields, 'Xác nhận và chuyển QC')
            enroll = (f'<details{" open" if draft_lot else ""}><summary>Chuyển lô cũ sang QC</summary>'
                      f'<p>Lô được cách ly đến khi có kết quả kiểm và xác nhận xuất dùng.</p>{action}</details>')
        if label_id is not None:
            label += ' · ' + escape(owner or 'Life Gift') + (' · ' + escape(label_id) if label_id else '')
        rows.append(f'<li><strong>{link} · {label}</strong><p>{status} · Ngày sản xuất {escape(manufactured)} · '
                    f'Hạn sử dụng {escape(expiry)} · {escape(quantity.replace(".", ","))} {escape(unit)} · '
                    f'Nhập bởi {escape(actor)}</p>{enroll}</li>')
    receive = ''
    if warehouse:
        draft = draft if draft.get('action') == 'receive' else {}
        controls = material_receipt_fields(draft, unit) + stock_fields(db, draft, kind)
        if supplier_visible:
            suppliers = ''.join(
                f'<option value="{key}"{" selected" if draft.get("supplier_id") == str(key) else ""}>'
                f'{supplier_code(key)} · {escape(name)}</option>'
                for key, name in db.execute('SELECT id,name FROM suppliers ORDER BY name,id')
            )
            controls += f'<label>Nhà cung cấp<select name="supplier_id"><option value="">Chọn nếu có</option>{suppliers}</select></label>'
        controls += text_input('receipt_ref', 'Số chứng từ nhập hoặc CoA', draft.get('receipt_ref', ''),
                               limit=120, required=False)
        receiving_form = form(f'{MATERIAL_URL}/{identity}', csrf, 'receive',
                              f'<div class="profile-fields">{controls}</div>', 'Ghi nhận lô và chuyển QC')
        receive = f'<details{" open" if draft else ""}><summary>Nhập lô {ITEM_TYPES[kind].lower()}</summary>{receiving_form}</details>'
    listing = f'<ul>{"".join(rows)}</ul>' if rows else '<p>Chưa có lô.</p>'
    return f'<section class="panel"><h2>Lô {ITEM_TYPES[kind].lower()}</h2>{receive}{listing}</section>'


def material_detail(db, material, editable, csrf, draft, *, warehouse, show_purchases, quality_visible=False):
    identity, kind, name, unit, pack, group = material
    rows = ''.join(
        f'<a class="work-row" href="{BUDGET_URL}/{budget}"><span>DC-{budget:06d}</span>'
        f'<strong>{escape(product)}<small>{escape(supplier)} · {arrival}</small></strong>'
        f'<span>{quantity.replace(".", ",")} {escape(unit)} · {money(total)}</span></a>'
        for budget, product, supplier, arrival, quantity, total in db.execute("""
            SELECT b.id,b.product,coalesce(s.name,bs.name),bs.arrival,i.quantity,i.total
            FROM purchase_budget_items i JOIN purchase_budget_suppliers bs ON bs.id=i.supplier_id
            JOIN purchase_budgets b ON b.id=bs.budget_id LEFT JOIN suppliers s ON s.id=bs.supplier_ref
            WHERE i.material_ref=? ORDER BY b.id DESC, i.id DESC
        """, (identity,))
    ) if show_purchases else ''
    draft = draft or {}
    lot_draft = draft if draft.get('action') in ('receive', 'enroll_existing_lot') else {}
    lots_panel = material_lots_panel(db, identity, kind, unit, csrf, lot_draft, warehouse, quality_visible, editable)
    purchases = (f'<section class="panel"><h2>Dự chi và nhà cung cấp theo mã vật tư</h2>'
                 f'{rows or "<p>Chưa có dòng dự chi liên kết.</p>"}</section>') if show_purchases else ''
    edit = ''
    label = MATERIAL_GROUPS[group][0] if group else ITEM_TYPES[kind]
    price_row = db.execute('SELECT price FROM quotation_component_prices WHERE material_id=?', (identity,)).fetchone() if show_purchases else None
    rate = ''
    if show_purchases:
        value = money(price_row[0]) + '/' + escape(unit) if price_row else 'Chưa có giá'
        rate = f'<p>Đơn giá vốn trước VAT · <strong>{value}</strong></p>'
    if editable:
        edit_draft = draft if not lot_draft else {}
        controls = material_profile(edit_draft or dict(name=name, pack=pack, catalog_group=group), kind=kind, has_price=bool(price_row))
        edit = f'<details{" open" if edit_draft else ""}><summary>Sửa thông tin vật tư</summary>{form(f"{MATERIAL_URL}/{identity}", csrf, "save", controls, "Lưu vật tư")}</details>'
    return f"""<a class="back-link" href="{MATERIAL_URL}">← Danh mục vật tư</a>
<h1>{material_code(identity,kind)} · {escape(name)}</h1><section>
<p>{label} · Đơn vị chuẩn {escape(unit)} · {escape(pack or 'Chưa ghi quy cách')}</p>{rate}{edit}</section>
{lots_panel}{purchases}"""


def delete_purchase_form(path, csrf, action, label):
    return f'''<details class="action-panel"><summary>{label}</summary>
{form(path, csrf, action, '<label><input type="checkbox" name="confirm_delete" value="1" required> Tôi xác nhận xóa hồ sơ và các dòng dữ liệu bên trong.</label>', 'Xác nhận xóa')}</details>'''


def planning_record_controls(module, record, csrf, editable, deletable):
    identity, _, title, description, *_, project, _ = record
    path = f'/records/{module}/{identity}'
    controls = ''
    if editable:
        fields = f'''<label>Tiêu đề<input name="title" value="{escape(title)}" required maxlength="180"></label>
<label>Dự án / khách hàng<input name="project" value="{escape(project or '')}" maxlength="120"></label>
<label>Mô tả<textarea name="description" maxlength="2000">{escape(description)}</textarea></label>'''
        controls = f'<details class="action-panel"><summary>Chỉnh sửa hồ sơ</summary>{form(path, csrf, "edit_purchase", fields, "Lưu chỉnh sửa")}</details>'
    if deletable:
        controls += delete_purchase_form(path, csrf, 'delete_purchase', 'Xóa hồ sơ')
    return controls


def receipt_progress(db, kind, path, csrf, received_lots, *, item, material, unit, planned, supplier, arrival, receive, draft):
    unit_label = escape(unit)
    received = sum((Decimal(quantity) for _, quantity, _, _, _ in received_lots), Decimal(0))
    remaining = Decimal(planned) - received
    received_label = format(received.normalize(), 'f').replace('.', ',')
    remaining_label = format(remaining.normalize(), 'f').replace('.', ',')
    label = f'Đã nhận {received_label} {unit_label} · Còn {remaining_label} {unit_label}'
    late = ' · Quá ngày dự kiến' if remaining > 0 and arrival < today() else ''
    results = []
    for lot, quantity, expected, case, status in received_lots:
        name = f'<a href="{QUALITY_URL}/{case}">{escape(lot)}</a>' if receive and case else escape(lot)
        stage = f' · {QUALITY_STATES[status][0]}' if status else ''
        results.append(f'<li>{name} · {quantity.replace(".", ",")} {unit_label}{stage}'
                       f'<small>Ngày dự kiến khi nhập {escape(expected)}</small></li>')
    history = f'<details><summary>Lô đã nhận</summary><ul>{"".join(results)}</ul></details>' if results else ''
    action = ''
    if receive and remaining > 0 and supplier:
        invalid = draft if draft.get('action') == 'receive_item' and draft.get('item') == str(item) else {}
        fields = (f'<input type="hidden" name="material_ref" value="{material}">'
                  f'<input type="hidden" name="supplier_ref" value="{supplier}">'
                  + material_receipt_fields(invalid, unit) + stock_fields(db, invalid, kind)
                  + text_input('receipt_ref', 'Số chứng từ nhập hoặc CoA', invalid.get('receipt_ref', ''),
                               limit=120, required=False))
        receive_form = form(path, csrf, 'receive_item', fields, 'Ghi nhận lô và chuyển QC', item=item)
        action = f'<details{" open" if invalid else ""}><summary>Nhập lô từ dòng mua</summary>{receive_form}</details>'
    return f'<p><small>{label}{late}</small></p>{history}{action}'


def budget_detail(db, budget, csrf, writable, draft, *, editable=False, deletable=False, receive=False, show_costs=True):
    identity, product, note, author, created = budget
    path = f'{BUDGET_URL}/{identity}'
    choices = db.execute('SELECT id,name FROM suppliers ORDER BY name,id').fetchall() if writable else ()
    materials = db.execute('SELECT id,kind,name,unit,pack FROM purchase_materials ORDER BY name,id').fetchall() if writable else ()
    suppliers = defaultdict(list)
    for row in db.execute("""
        SELECT i.supplier_id,i.id,i.kind,i.name,i.unit,i.quantity,i.unit_price,i.vat,i.subtotal,i.tax,i.total,i.material_ref
        FROM purchase_budget_items i JOIN purchase_budget_suppliers s ON s.id=i.supplier_id
        WHERE s.budget_id=? ORDER BY i.id
    """, (identity,)):
        suppliers[row[0]].append(row[1:])
    receipts = defaultdict(list)
    for item, *receipt in db.execute("""
        SELECT r.item_id,l.lot,l.quantity,r.expected_arrival,q.id,q.status
        FROM purchase_budget_receipts r JOIN material_lots l ON l.id=r.material_lot_id
        JOIN purchase_budget_items i ON i.id=r.item_id JOIN purchase_budget_suppliers s ON s.id=i.supplier_id
        LEFT JOIN quality_lots q ON q.material_lot_id=l.id
        WHERE s.budget_id=? ORDER BY l.id
    """, (identity,)):
        receipts[item].append(receipt)
    totals = [0, 0, 0]
    material_totals = {}
    panels = []
    for supplier, name, arrival, reference, master_name in db.execute("""
        SELECT b.id,b.name,b.arrival,b.supplier_ref,s.name FROM purchase_budget_suppliers b
        LEFT JOIN suppliers s ON s.id=b.supplier_ref WHERE b.budget_id=? ORDER BY b.arrival,b.id
    """, (identity,)):
        items = suppliers[supplier]
        if not show_costs:
            items = [row for row in items if row[1] in ITEM_TYPES and row[10] and reference]
            if not items:
                continue
        subtotal, tax, total = (sum(row[index] for row in items) for index in (7, 8, 9))
        totals = [left + right for left, right in zip(totals, (subtotal, tax, total))]
        lines = []
        for item, kind, label, unit, quantity, price, vat, before, item_tax, after, material in items:
            if material:
                amount, cost, sources, name_snapshot, unit_snapshot, kind_snapshot = material_totals.get(
                    material, (Decimal(0), 0, set(), label, unit, kind)
                )
                material_totals[material] = (amount + Decimal(quantity), cost + after, sources | {supplier},
                                             name_snapshot, unit_snapshot, kind_snapshot)
            edit = ''
            if editable:
                values = dict(material_ref=material, quantity=quantity, unit_price=price, vat=vat)
                invalid = draft.get('action') == 'item' and draft.get('item') == str(item)
                controls = form(path, csrf, 'item', item_fields(materials, draft if invalid else values,
                                editing=True, legacy=material is None),
                                'Lưu dòng hàng', supplier=supplier, item=item)
                edit = f'<details{" open" if invalid else ""}><summary>Sửa</summary>{controls}</details>'
            code = (f'<a href="{MATERIAL_URL}/{material}">{material_code(material,kind)}</a>' if material
                    else 'Tên nhập tay · Chưa gắn mã')
            progress = (receipt_progress(db, kind, path, csrf, receipts[item], item=item, material=material, unit=unit,
                                         planned=quantity, supplier=reference, arrival=arrival, receive=receive, draft=draft)
                        if kind in ITEM_TYPES and material and reference else '')
            planned = f'{quantity.replace(".", ",")} {escape(unit)}'
            if show_costs:
                prices = (f'<td>{price.replace(".", ",")} ₫</td><td>{vat.replace(".", ",")}%</td>'
                          f'<td>{money(before)}</td><td>{money(item_tax)}</td><td><strong>{money(after)}</strong></td>')
                lines.append(f'<tr><th scope="row">{escape(label)}<small>{code} · {ITEM_TYPES[kind]}</small>{edit}</th>'
                             f'<td>{planned}{progress}</td>{prices}</tr>')
            else:
                lines.append(f'<li><strong>{escape(label)}</strong><span>{code} · Dự kiến {planned}</span>{progress}</li>')
        if not lines:
            table = '<p>Chưa có dòng nguyên liệu hoặc bao bì.</p>'
        elif show_costs:
            table = f"""<div class="directory-scroll" tabindex="0" role="region" aria-label="Dòng hàng của {escape(name)}">
<table class="directory-table purchase-lines"><thead><tr><th scope="col">Nguyên liệu / Bao bì</th>
<th scope="col">Số lượng dự kiến và thực nhận</th><th scope="col">Đơn giá trước VAT</th><th scope="col">VAT</th>
<th scope="col">Tiền trước VAT</th><th scope="col">Tiền VAT</th><th scope="col">Thành tiền sau VAT</th>
</tr></thead><tbody>{''.join(lines)}</tbody></table></div>"""
        else:
            table = f'<ul class="research-product-list">{"".join(lines)}</ul>'
        actions = ''
        if writable:
            scope = draft.get('supplier') == str(supplier)
            invalid_supplier = scope and draft.get('action') == 'supplier'
            invalid_item = scope and draft.get('action') == 'item' and not draft.get('item')
            edit_supplier = form(path, csrf, 'supplier', supplier_fields(choices, draft if invalid_supplier else
                                 {'supplier_ref': reference, 'arrival': arrival}, legacy=reference is None),
                                 'Lưu nhà cung cấp', supplier=supplier)
            add_item = (form(path, csrf, 'item', item_fields(materials, draft if invalid_item else {}),
                             'Thêm dòng hàng', supplier=supplier) if materials else '<p>Chưa có mã vật tư để chọn.</p>')
            add_item += f'<p><a href="{MATERIAL_URL}/new">Thêm vật tư vào danh mục</a></p>'
            actions = (f'<details class="action-panel"{" open" if invalid_item or not items else ""}>'
                       f'<summary>Thêm nguyên liệu hoặc bao bì</summary>{add_item}</details>')
            if editable:
                actions = f'<details{" open" if invalid_supplier else ""}><summary>Chỉnh sửa nhà cung cấp hoặc ngày về</summary>{edit_supplier}</details>' + actions
        if reference:
            heading = f'{supplier_code(reference)} · {escape(master_name)}'
            if show_costs:
                heading = f'<a href="{SUPPLIER_URL}/{reference}">{heading}</a>'
        else:
            heading = f'{escape(name)} <small>Chưa liên kết mã NCC</small>'
        amount_badge = f'<span class="tag">{money(total)} sau VAT</span>' if show_costs else ''
        subtotal_info = f'<p>Trước VAT {money(subtotal)} · VAT {money(tax)}</p>' if show_costs else ''
        panels.append(f"""<section class="panel"><div class="panel-heading"><div><h2>{heading}</h2>
<p>Ngày dự kiến hàng về {arrival}</p></div>{amount_badge}</div>
{table}{subtotal_info}{actions}</section>""")
    if not show_costs:
        cards = ''.join(panels) or '<p>Chưa có dòng nguyên liệu đã liên kết mã vật tư và nhà cung cấp.</p>'
        return f"""<a class="back-link" href="{BUDGET_URL}">← Nhận hàng theo dự chi</a>
<header class="operations-heading planning-heading"><div><h1>{escape(product)}</h1>
<p>DC-{identity:06d} · Nhận hàng theo dự chi</p></div></header>{cards}"""
    actions = ''
    if writable:
        invalid_supplier = draft.get('action') == 'supplier' and not draft.get('supplier')
        edit = form(path, csrf, 'details', header_fields(draft if draft.get('action') == 'details' else
                    {'product': product, 'note': note}), 'Lưu thông tin')
        add = (form(path, csrf, 'supplier', supplier_fields(choices, draft if invalid_supplier else {}), 'Thêm nhà cung cấp')
               if choices else '<p>Chưa có nhà cung cấp để chọn.</p>')
        add += f'<p><a href="{SUPPLIER_URL}/new?budget={identity}">Thêm nhà cung cấp vào danh mục</a></p>'
        actions = (f'<details class="action-panel"{" open" if invalid_supplier or not panels else ""}>'
                   f'<summary>Thêm nhà cung cấp</summary>{add}</details>')
        if editable:
            actions += f'<details{" open" if draft.get("action") == "details" else ""}><summary>Chỉnh sửa thông tin hồ sơ</summary>{edit}</details>'
    if deletable:
        actions += delete_purchase_form(path, csrf, 'delete', 'Xóa hồ sơ dự chi')
    history = ''.join(f'<li><strong>{escape(event)} · {escape(actor)}</strong><small> · {stamp} UTC</small>'
                      f'<p class="record-text">{escape(note)}</p></li>' for actor, event, note, stamp in db.execute(
                          'SELECT actor,event,note,created_at FROM purchase_budget_history WHERE budget_id=? ORDER BY id DESC', (identity,)))
    summary = ''.join(
        f'<a class="work-row" href="{MATERIAL_URL}/{material}"><span>{material_code(material,kind)}</span>'
        f'<strong>{escape(label)}<small>{len(sources)} nhà cung cấp</small></strong>'
        f'<span>{format(amount.normalize(),"f").replace(".",",")} {escape(unit)} · {money(cost)}</span></a>'
        for material, (amount, cost, sources, label, unit, kind) in material_totals.items()
    )
    return f"""<a class="back-link" href="{BUDGET_URL}">← Dự chi mua hàng</a>
<header class="operations-heading planning-heading"><div><h1>{escape(product)}</h1>
<p>DC-{identity:06d} · Người lập {escape(author)} · {created[:10]}</p></div></header>
<section class="panel"><h2>Tổng dự chi sau VAT {money(totals[2])}</h2>
<p>Trước VAT {money(totals[0])} · VAT {money(totals[1])}</p>
<p class="record-text">{escape(note)}</p>{actions}</section>
{f'<section class="panel"><h2>Tổng hợp theo mã vật tư</h2>{summary}</section>' if summary else ''}
{''.join(panels) or '<section class="panel"><p>Chưa có nhà cung cấp.</p></section>'}
<section class="panel"><h2>Lịch sử thay đổi</h2>{f'<ul>{history}</ul>' if history else '<p>Chưa ghi nhận thay đổi.</p>'}</section>"""
