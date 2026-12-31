import json
import re
from datetime import datetime
from html import escape
import quality
import so_tracking
import so_tracking_views as tracking_ui
import so_plan_links
import so_plan_views
import sales_care_views

from auth import DEPARTMENTS
from file_views import attachment_links
from manufacturing_orders import (
    ACTIONS, CHECKLIST, DISTRIBUTION, LIMIT, LOT_STATES, ORDER_URL, PO_URL, RETURNS, SALES_ORDER_TITLE, STATES,
    ack_choices, can_read_order, can_read_po, can_track_po, customer_owner, eligible_qa, form_rows,
    order_actions, order_lots, order_rows, order_source, po_lines, po_rights, po_rows, product_sources, read_id, sales_order_code,
    quote_order_products, quote_sent_day,
)
from production_plans import get_plan
from quotation_costing import money
from quotation_views import text_input
from quotations import get_quote, quote_expired


PO_FIELDS = ('source', 'product', 'dosage', 'packaging', 'unit', 'quantity')
LOT_FIELDS = ('lot', 'quantity')


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(str(value or ""))}">'


def option(value, label, selected=''):
    mark = ' selected' if str(value) == str(selected) else ''
    return f'<option value="{escape(str(value))}"{mark}>{escape(label)}</option>'


def upload(label, types):
    return f'<label>{label} · tối đa 10 MB<input type="file" name="attachment" accept="{types}"></label>'


def quantity_input(name, value='', *, label='Số lượng', required=True):
    required_field = ' required' if required else ''
    return (f'<label>{escape(label)}<input type="number" inputmode="numeric" min="1" max="1000000000" '
            f'name="{name}"{required_field} value="{escape(str(value))}"></label>')


def submit_form(path, csrf, action, fields, button=None, *, revision=None, multipart=False):
    encoding = ' enctype="multipart/form-data"' if multipart else ''
    version = hidden('revision', str(revision)) if revision is not None else ''
    return (f'<form method="post" action="{path}"{encoding}>{hidden("csrf", csrf)}{hidden("action", action)}'
            f'{version}{fields}<button>{button or ACTIONS[action]}</button></form>')


def stamped(value, *, seconds=False):
    pattern = '%d/%m/%Y %H:%M:%S' if seconds else '%d/%m/%Y %H:%M'
    return datetime.fromisoformat(value).strftime(pattern) if value else 'Chưa có hạn'


def format_change(value):
    if isinstance(value, list):
        return ', '.join(f'{code} ({quantity:,})' for code, quantity in value)
    return str(value) or '—'


def history(db, path, identity, *, is_po=False):
    column = 'po_id' if is_po else 'order_id'
    edits, entries, files = [], [], []
    for event, actor, full_name, action, timestamp, note, changes, filename in db.execute(f"""
        SELECT e.id,e.actor,u.full_name,e.action,e.happened,e.note,e.changes,d.name FROM manufacturing_events e
        JOIN users u ON u.username=e.actor LEFT JOIN manufacturing_documents d ON d.event_id=e.id
        WHERE e.{column}=? ORDER BY e.id DESC""", (identity,)):
        who = escape(f'{full_name} · {actor}' if full_name and full_name != actor else actor)
        date = f'<time datetime="{escape(timestamp)}">{stamped(timestamp, seconds=True)}</time>'
        items = ''.join(f'<li>{escape(label)} · {escape(format_change(before))} → {escape(format_change(after))}</li>'
                        for label, (before, after) in json.loads(changes).items())
        title = f'<strong>{ACTIONS[action]}</strong> · {who} · {date}'
        label = f'<p class="record-text">{escape(note)}</p>' if note else ''
        entries.append(f'<li>{title}{label}</li>')
        if action in ('edit', 'lot_status'):
            edits.append(f'<li>{title}<ul>{items}</ul></li>')
        if filename:
            files.append(f'<li>{attachment_links(f"{path}/{identity}/files/{event}", filename)} · {date}</li>')
    documents = (f'<h3>Tài liệu hiện hành</h3><ul>{files[0]}</ul>' if files else '<p>Chưa có tệp đính kèm.</p>')
    if len(files) > 1:
        documents += f'<details><summary>Tài liệu phiên bản trước ({len(files) - 1})</summary><ul>{"".join(files[1:])}</ul></details>'
    return (f'<section class="panel">{documents}</section><section class="panel">'
            f'<details class="action-panel"><summary>Lịch sử chỉnh sửa ({len(edits)} lần)</summary><ol>{"".join(edits)}</ol></details>'
            f'<details class="action-panel"><summary>Lịch sử xử lý</summary><ol>{"".join(entries)}</ol></details></section>')


def repeatable(lines, render, label):
    return (f'<div data-manufacturing-rows="{LIMIT}"><div data-row-list>'
            + ''.join(render(index, line) for index, line in enumerate(lines, 1))
            + f'</div><template>{render(2, {})}</template><button type="button" data-row-add hidden>{label}</button></div>'
            '<script defer src="/manufacturing-forms.js"></script>')


def line_controls(number, title, fields):
    return (f'<fieldset class="research-product-line" data-row><legend>{title} {number}</legend>'
            f'<div class="profile-fields">{fields}</div><button type="button" data-row-remove hidden>Xóa dòng</button></fieldset>')


def po_defaults(db, scope, query):
    if 'quote' in query:
        return {'quote_id': query['quote'][0], 'quote_version': query.get('version', [''])[0]}
    customer = read_id(query.get('customer', [''])[0])
    opportunity = read_id(query.get('opportunity', [''])[0])
    previous = read_id(query.get('repeat', [''])[0])
    item = read_id(query.get('item', [''])[0])
    values = {}
    if previous:
        original = po_rows(db, previous).fetchone()
        if not original or not po_rights(scope, original['owner']):
            raise PermissionError
        customer = original['customer_id']
        lines = [line for line in po_lines(db, previous) if item in (None, line['id'])]
        if not lines:
            raise ValueError('Chọn sản phẩm thuộc đơn bán hàng gốc.')
        for index, line in enumerate(lines, 1):
            suffix = f'_{index}' if index > 1 else ''
            values.update({key + suffix: line[key] for key in ('product','dosage','packaging','unit')})
            values['source' + suffix] = f'po:{line["id"]}'
        values['previous_id'] = previous
    elif opportunity:
        crm = db.execute("SELECT customer_id FROM opportunities WHERE id=? AND stage='contracted'", (opportunity,)).fetchone()
        if not crm:
            raise ValueError('Chọn cơ hội CRM đã ký hợp đồng sản xuất.')
        customer = crm[0]
        customer_owner(db, scope, customer)
        source = f'op:{opportunity}'
        values.update(zip(('product','dosage','packaging','unit'), product_sources(db, customer)[source]))
        values['source'] = source
    values['customer_id'] = customer
    return values


def po_form(db, scope, csrf, values):
    if not (scope['sales'] or scope['admin']):
        raise PermissionError
    customer_id = read_id(str(values.get('customer_id') or ''))
    start = f'<header class="page-intro"><a href="{PO_URL}">← {SALES_ORDER_TITLE}</a><h1>Tạo đơn bán hàng</h1></header>'
    if 'quote_id' in values:
        return start + quoted_po_form(db, scope, csrf, values)
    if not customer_id:
        choices = ''.join(option(identity, f'KH-{identity:06d} · {name}')
                          for identity, name, owner in db.execute('SELECT id,name,owner FROM customers ORDER BY name')
                          if po_rights(scope, owner))
        return (start + f'<section class="panel"><form method="get" action="{PO_URL}/new">'
                f'<label>Khách hàng CRM<select name="customer" required>{option("", "Chọn khách hàng")}{choices}</select></label>'
                '<button>Tiếp tục</button></form></section>')
    customer, _ = customer_owner(db, scope, customer_id)
    sources = product_sources(db, customer_id)

    def line(number, values):
        suffix = f'_{number}' if number > 1 else ''
        choices = [option('', 'Nhập thông tin sản phẩm')]
        labels = {'op': 'CRM', 'rnd': 'R&D đã hoàn tất', 'po': 'Đã từng đặt'}
        for key, spec in sources.items():
            label = f'{labels[key.partition(":")[0]]} · ' + ' · '.join(filter(None, spec[:3]))
            choices.append(option(key, label, values.get('source')).replace(
                '>', f' data-product="{escape(json.dumps(spec, ensure_ascii=False))}">', 1))
        fields = f'<label>Nguồn sản phẩm<select name="source{suffix}" data-po-source>{"".join(choices)}</select></label>'
        fields += ''.join(text_input(key + suffix, label, str(values.get(key, '')), limit=limit, required=required)
                          for key, label, limit, required in (('product','Tên sản phẩm',160,True), ('dosage','Dạng bào chế',120,False),
                                                             ('packaging','Quy cách',400,False), ('unit','Đơn vị tính',40,True)))
        return line_controls(number, 'Sản phẩm', fields + quantity_input('quantity' + suffix, values.get('quantity', '')))

    products = repeatable(form_rows(values, PO_FIELDS), line, '+ Thêm sản phẩm')
    fields = (hidden('customer_id', customer_id) + hidden('previous_id', values.get('previous_id'))
              + f'<p><strong>KH-{customer_id:06d} · {escape(customer)}</strong> · <a href="{PO_URL}/new">Đổi khách hàng</a></p>'
              + '<p class="subtle">ERP cấp mã SO khi lưu.</p><div class="profile-fields">'
              + text_input('customer_po_ref', 'Số PO khách gửi (nếu có)', values.get('customer_po_ref', values.get('number', '')),
                           limit=100, required=False)
              + text_input('requested_delivery', 'Ngày khách cần (nếu có)', values.get('requested_delivery', ''), kind='date', required=False)
              + text_input('delivery', 'Ngày giao cam kết', values.get('delivery', ''), kind='date') + '</div>' + products
              + upload('Tài liệu đơn bán hàng hoặc PO khách gửi', '.pdf,.docx,.xlsx,.png,.jpg'))
    return start + '<section class="panel">' + submit_form(f'{PO_URL}/new', csrf, 'create', fields, 'Lưu đơn bán hàng', multipart=True) + '</section>'


def quoted_po_form(db, scope, csrf, values):
    identity = read_id(values.get('quote_id', ''))
    version = read_id(values.get('quote_version', ''))
    quote = get_quote(db, identity) if identity else None
    products = quote_order_products(db, scope, quote, version)
    customer = quote['customer_id']
    quote_path = f'/quotations/{identity}#quote-version-{version}'
    fields = hidden('customer_id', customer) + hidden('quote_id', identity) + hidden('quote_version', version)
    fields += (f'<p><strong>KH-{customer:06d} · {escape(quote["customer"])}</strong></p>'
               f'<p><a href="{quote_path}">BG-{identity:06d} · Phiên bản {version}</a></p>')
    expiry = quote['valid_until']
    if quote_expired(expiry):
        start = quote_sent_day(db, quote)
        renew = f'<a href="/quotations/{identity}">Mở báo giá để trình duyệt phiên bản mới</a>'
        fields += f'<p class="alert"><strong>Báo giá đã hết hiệu lực ngày {tracking_ui.date_label(expiry)}.</strong> {renew}</p>'
        if not start or start > expiry:
            return '<section class="panel">' + fields + '<p>Không xác định được ngày gửi trong thời hạn báo giá.</p></section>'
        fields += (f'<fieldset><legend>Khách đã chốt đơn đúng hạn</legend>'
                   f'<p>Chỉ nhập đơn nếu khách đã đồng ý từ {tracking_ui.date_label(start)} đến hết '
                   f'{tracking_ui.date_label(expiry)}. ERP lưu căn cứ vào lịch sử đơn.</p>'
                   f'<label>Ngày khách chấp nhận báo giá<input type="date" name="accepted_on" required '
                   f'min="{escape(start)}" max="{escape(expiry)}" value="{escape(values.get("accepted_on", ""))}"></label>'
                   + text_input('acceptance_reference', 'Căn cứ xác nhận (số PO, email hoặc tin nhắn của khách)',
                                values.get('acceptance_reference', ''), limit=400) + '</fieldset>')
    elif expiry:
        fields += f'<p>Báo giá có hiệu lực đến hết ngày {tracking_ui.date_label(expiry)}.</p>'
    else:
        fields += '<p class="subtle">ERP chưa ghi ngày hết hiệu lực. Kiểm tra tệp báo giá trước khi lập đơn.</p>'
    fields += ('<div class="profile-fields">'
               + text_input('customer_po_ref', 'Số PO khách gửi (nếu có)', values.get('customer_po_ref', ''), limit=100, required=False)
               + text_input('requested_delivery', 'Ngày khách cần (nếu có)', values.get('requested_delivery', ''), kind='date', required=False)
              + text_input('delivery', 'Ngày giao đã thỏa thuận', values.get('delivery', ''), kind='date') + '</div>')
    accepted = ' checked' if values.get('customer_accepted') == '1' else ''
    fields += ('<p>Chọn mức số lượng đã chốt hoặc điền số lượng nếu báo giá không có bảng giá trên ERP.</p>'
               + f'<label><input type="checkbox" name="customer_accepted" value="1" required{accepted}> '
                 f'Khách hàng đã chấp nhận báo giá phiên bản {version}</label>')
    for ordinal, (_, name, _, pack, unit, prices) in enumerate(products, 1):
        key = 'quantity' if ordinal == 1 else f'quantity_{ordinal}'
        value = values.get(key, '')
        if prices:
            choices = option('', 'Chưa chọn sản phẩm này', value)
            for quantity, price in prices.items():
                label = (f'{money(quantity)} {unit} · {money(price["after_vat"])} đ/{unit} gồm VAT {price["vat"]}%'
                         f' · Thành tiền {money(price["total"])} đ')
                choices += option(quantity, label, value)
            control = f'<label>Mức số lượng và giá đã chốt<select name="{key}">{choices}</select></label>'
        else:
            control = quantity_input(key, value, label=f'Số lượng đã chốt ({unit})', required=False)
        fields += (f'<fieldset><legend>{ordinal}. {escape(name)}</legend><p class="record-text">{escape(pack)}</p>'
                   f'{control}</fieldset>')
    fields += upload('Tài liệu đơn bán hàng hoặc PO khách gửi', '.pdf,.docx,.xlsx,.png,.jpg')
    return '<section class="panel">' + submit_form(f'{PO_URL}/new', csrf, 'create', fields, 'Lưu đơn bán hàng', multipart=True) + '</section>'


def po_index(db, scope, customer=None):
    if not can_track_po(scope, None):
        raise PermissionError
    items = []
    counts = dict(ontime=0, late=0, overdue=0, today=0, open=0, missing=0)
    deliveries = so_tracking.delivery_summary(db)
    current = quality.today()
    for row in po_rows(db, customer=customer):
        if not can_track_po(scope, row['owner']):
            continue
        reference = f' · PO {escape(row["customer_po_ref"])}' if row['customer_po_ref'] else ''
        key, status = so_tracking.delivery_status(deliveries.get(row['id']), row['delivery'], current)
        counts[key] += 1
        entry = (f'<li><a href="{PO_URL}/{row["id"]}"><strong>{sales_order_code(row["id"])}</strong></a> · '
                 f'{escape(row["customer"])} · Giao {tracking_ui.date_label(row["delivery"])}{reference}'
                 f'<p>{status}</p></li>')
        items.append((('overdue', 'today', 'missing', 'open', 'late', 'ontime').index(key), entry))
    metrics = ''.join(tracking_ui.stat(label, counts[key]) for key, label in (
        ('overdue', 'Quá hạn chưa đủ'), ('today', 'Đến hạn hôm nay'), ('open', 'Chưa tới hạn'),
        ('ontime', 'Giao đủ đúng hạn'), ('late', 'Giao đủ trễ hạn'), ('missing', 'Thiếu dữ liệu')))
    listing = ''.join(entry for _, entry in sorted(items, key=lambda item: item[0]))
    create = f'<a class="button" href="{PO_URL}/new">Tạo đơn bán hàng</a>' if scope['sales'] or scope['admin'] else ''
    return (f'<header class="page-intro"><h1>{SALES_ORDER_TITLE}</h1>{create}</header><section class="panel">'
            + (f'<h2>Tiến độ giao hàng</h2><dl class="so-metrics">{metrics}</dl>'
               f'<p class="subtle">So ngày khách nhận đủ từng dòng với ngày cam kết. Phiếu mới xuất kho hoặc thiếu ngày thực nhận chưa tính giao đủ.</p>'
               f'<ul>{listing}</ul>' if items else '<p>Chưa có đơn bán hàng phù hợp.</p>') + '</section>')


def po_detail(db, scope, row, csrf, values, *, care_role=''):
    identity = row['id']
    controls = ''
    editable = po_rights(scope, row['owner'])
    lineage = f'<p><a href="{PO_URL}/{row["previous_id"]}">Xem đơn bán hàng gốc</a></p>' if row['previous_id'] else ''
    reference = f'<p>Số PO khách gửi · {escape(row["customer_po_ref"])}</p>' if row['customer_po_ref'] else ''
    lines = po_lines(db, identity)
    if lines and (source := re.fullmatch(r'quote:([0-9]+):([0-9]+):[0-9]+', lines[0]['source'])):
        validity = db.execute('SELECT valid_until FROM quotation_versions WHERE quotation_id=? AND version=?',
                              source.groups()).fetchone()
        if validity and validity[0]:
            reference += f'<p>Báo giá gốc có hiệu lực đến hết ngày {tracking_ui.date_label(validity[0])}.</p>'
    progress = so_tracking.line_progress(db, identity, quality.today())
    full_view = can_read_po(scope, row['owner'])
    if editable:
        edit_values = values if values.get('action') == 'edit' else {}
        edit = hidden('edit_customer_po_ref', '1') + text_input('delivery', 'Ngày giao', edit_values.get('delivery', row['delivery']), kind='date')
        edit += text_input('requested_delivery', 'Ngày khách cần', edit_values.get('requested_delivery', row['requested_delivery']), kind='date', required=False)
        edit += text_input('customer_po_ref', 'Số PO khách gửi (nếu có)',
                           edit_values.get('customer_po_ref', '' if edit_values else row['customer_po_ref']), limit=100, required=False)
        edit += ''.join(text_input(f'quantity_{line["id"]}', f'Số lượng · {line["product"]}',
                                   str(edit_values.get(f'quantity_{line["id"]}', line['quantity'])), kind='number')
                        for line in lines if not line['accepted_pricing'])
        if any(line['accepted_pricing'] for line in lines):
            edit += '<p class="form-hint">Số lượng đi cùng giá đã chốt. Nếu khách đổi số lượng, lập đơn theo mức giá đã duyệt mới.</p>'
        edit += upload('Tài liệu đơn bán hàng hoặc phụ lục', '.pdf,.docx,.xlsx,.png,.jpg')
        controls = (f'<section class="panel"><details class="action-panel"{" open" if edit_values else ""}><summary>Cập nhật đơn bán hàng</summary>'
                    + submit_form(f'{PO_URL}/{identity}', csrf, 'edit', edit, revision=row['revision'], multipart=True)
                    + '</details></section>')
    items = []
    plans = so_plan_views.load(db, scope, row)
    for line in lines:
        links = ''
        if scope['planning'] and line['quantity'] > line['allocated']:
            links += f'<a href="{ORDER_URL}/new?line={line["id"]}">Lập lệnh sản xuất</a>'
        if editable:
            links += f'<a href="{PO_URL}/new?repeat={identity}&amp;item={line["id"]}">Tạo đơn bán hàng lặp lại</a>'
        orders = order_index_items(db, scope, line=line['id']) if full_view else ''
        origin = ''
        if quote := re.fullmatch(r'quote:([1-9][0-9]{0,17}):([1-9][0-9]{0,17}):([1-9][0-9]{0,17})', line['source']):
            label = f'BG-{int(quote[1]):06d} · Phiên bản {quote[2]} · Dòng {quote[3]}'
            origin = (f'<p><a href="/quotations/{quote[1]}#quote-version-{quote[2]}">{label}</a></p>'
                      if scope['quote_role'] in ('sales', 'admin', 'planning', 'management') else f'<p>{label}</p>')
        commercial_terms = ''
        if line['accepted_pricing'] and (editable or scope['finance'] or scope['quote_role'] == 'management'):
            price = json.loads(line['accepted_pricing'])
            unit = escape(line['unit'])
            commercial_terms = (
                f'<p><strong>Đơn giá đã chốt</strong> · {money(price["before_vat"])} đ/{unit} trước VAT · '
                f'{money(price["after_vat"])} đ/{unit} gồm VAT {escape(str(price["vat"]))}%</p>'
                f'<p>Thành tiền đã chốt <strong>{money(price["total"])} đ</strong></p>'
            )
        detail = (origin + commercial_terms + f'<p>Đã lên lệnh {line["allocated"]:,} {escape(line["unit"])}</p>'
                  + f'<div class="filters">{links}</div>{orders}')
        care = sales_care_views.schedule_form(db, care_role, scope['actor'], csrf, 'reorder', line['id'], 0, line['product'])
        planning = so_plan_views.line_panel(plans, scope, row, line, csrf, values)
        items.append(tracking_ui.product(row, line, progress[line['id']], scope, csrf, values, detail, care, planning))
    finance = ''
    if editable or scope['finance'] or scope['admin'] or scope['director'] or scope['quote_role'] == 'management':
        finance = tracking_ui.cash_panel(db, row, lines, scope, csrf, values)
    archive = ''
    if full_view:
        archive = ('<details class="panel" id="so-records"><summary>Chứng từ và lịch sử đơn hàng</summary>'
                   + history(db, PO_URL, identity, is_po=True) + '</details>')
    nav = [f'<a href="#so-lines">Sản phẩm ({len(lines)})</a>']
    if finance:
        nav.append('<a href="#so-finance">Thanh toán</a>')
    if archive:
        nav.append('<a href="#so-records">Chứng từ</a>')
    return (f'<div class="so-tracker"><header class="page-intro"><a href="{PO_URL}">← {SALES_ORDER_TITLE}</a>'
            f'<h1>Theo dõi đơn hàng · {sales_order_code(identity)}</h1><p><strong>{escape(row["customer"])}</strong>'
            f' · KH-{row["customer_id"]:06d} · Kinh doanh phụ trách {escape(row["sales_contact"] or "Chưa phân công")}</p>'
            f'<p>Ngày khách cần {tracking_ui.date_label(row["requested_delivery"])} · Ngày giao cam kết {tracking_ui.date_label(row["delivery"])}</p>{reference}{lineage}</header>'
            + '<nav class="desk-periods" aria-label="Nội dung đơn hàng">' + ''.join(nav) + '</nav>'
            + '<div id="so-lines">' + ''.join(items) + '</div>' + finance + controls + archive + '</div>')



def order_defaults(db, scope, query):
    line_id, plan_id, parent_id = (read_id(query.get(key, [''])[0]) for key in ('line','plan','parent'))
    if parent_id:
        original = order_rows(db, parent_id).fetchone()
        if not can_read_order(scope, original) or original['state'] != 'published':
            raise PermissionError
        line_id, plan_id = original['line_id'], original['plan_id']
    return dict(line_id=line_id, plan_id=plan_id, parent_id=parent_id)


def detail_fields(values, lots):
    def lot_row(number, values):
        suffix = f'_{number}' if number > 1 else ''
        return line_controls(number, 'Lô', text_input('lot' + suffix, 'Số lô', values.get('lot',''), limit=100)
                             + quantity_input('quantity' + suffix, values.get('quantity','')))

    return (text_input('code','Mã lệnh do người lập nhập', values.get('code','MO-'), limit=53)
            + repeatable(lots, lot_row, '+ Thêm lô')
            + f'<label>Ghi chú<textarea name="note" rows="3" maxlength="1500">{escape(values.get("note", ""))}</textarea></label>'
            + upload('Bản lệnh sản xuất', '.doc,.docx,.pdf'))


def order_form(db, scope, csrf, values):
    if not scope['planning']:
        raise PermissionError
    line_id, plan_id, parent_id = (read_id(str(values.get(key) or '')) for key in ('line_id','plan_id','parent_id'))
    start = (f'<header class="page-intro"><a href="{ORDER_URL}">← Lệnh sản xuất</a>'
             f'<h1>{"Lập lệnh bổ sung" if parent_id else "Lập lệnh sản xuất"}</h1></header>')
    if not (line_id or plan_id):
        return start + f'<section class="panel"><p>Chọn sản phẩm trong <a href="{PO_URL}">đơn bán hàng</a> hoặc mở <a href="/production-plans">Kế hoạch sản xuất liên phòng</a> để lập lệnh.</p></section>'
    assigned = next((x for entries in so_plan_links.statuses(db).values()
                     for x in entries if x['plan_id']==plan_id),None) if plan_id else None
    if assigned:
        if (line_id and line_id != assigned['line_id']) or assigned['issue']:
            raise ValueError('Đối chiếu lại liên kết kế hoạch trên đơn bán hàng.')
        line_id = assigned['line_id']
    product, dosage, packaging, unit, _, _ = order_source(db, line_id, plan_id, editor=scope['plan_editor'])
    choices = ''
    if plan_id and not line_id:
        plan = get_plan(db, plan_id, published=not scope['plan_editor'])
        candidates = ''.join(option(identity, f'{sales_order_code(sale)} · {customer}') for identity, sale, customer in db.execute("""
            SELECT l.id,p.id,c.name FROM customer_po_lines l JOIN customer_pos p ON p.id=l.po_id
            JOIN customers c ON c.id=p.customer_id WHERE l.product=? COLLATE NOCASE AND p.customer_id=? ORDER BY p.id DESC
        """, (plan['product'], plan['customer_id'])))
        if candidates:
            choices = f'<label>Đơn bán hàng<select name="line_id">{option("", "Chọn đơn nếu có")}{candidates}</select></label>'
    if line_id and not plan_id and not parent_id:
        candidates = ''.join(option(identity, f'KHSX-{identity:06d} · {product}') for identity, in db.execute("""
            SELECT p.id FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
               AND v.number=CASE WHEN ? THEN p.version ELSE p.published_version END
            JOIN customer_po_lines l ON l.id=? JOIN customer_pos c ON c.id=l.po_id
            WHERE v.product=l.product COLLATE NOCASE AND v.customer_id=c.customer_id ORDER BY p.id DESC
        """, (scope['plan_editor'],line_id)))
        if candidates:
            choices = f'<label>Kế hoạch liên phòng<select name="plan_id">{option("", "Chọn kế hoạch nếu có")}{candidates}</select></label>'
    fields = (hidden('line_id', line_id) if 'name="line_id"' not in choices else '') + (hidden('plan_id', plan_id) if 'name="plan_id"' not in choices else '')
    if assigned:
        fields += hidden('so_plan_event',assigned['id'])
        fields += f'<p>Dòng SO #{line_id} · KHSX-{plan_id:06d} · V{assigned["version"]} · {tracking_ui.number(assigned["quantity"])} {escape(assigned["unit"])}</p>'
    fields += (hidden('parent_id', parent_id) + f'<p><strong>{escape(product)}</strong> · '
               f'{escape(" · ".join(filter(None, (dosage, packaging, unit))))}</p>{choices}'
               + detail_fields(values, form_rows(values, LOT_FIELDS)))
    return start + '<section class="panel">' + submit_form(f'{ORDER_URL}/new', csrf, 'create', fields, 'Lưu bản nháp', multipart=True) + '</section>'


def order_index_items(db, scope, *, plan=None, line=None):
    items = ''.join(f'<li><a href="{ORDER_URL}/{row["id"]}">{escape(row["code"])} · {escape(row["product"])}</a>'
                    f' · {STATES[row["state"]]}</li>' for row in order_rows(db, plan=plan, line=line) if can_read_order(scope, row))
    return f'<ul>{items}</ul>' if items else ''


def order_index(db, scope, plan=None):
    create = (f'<a class="button" href="{ORDER_URL}/new?plan={plan}">Lập lệnh từ kế hoạch</a>' if plan else
              f'<a class="button" href="{ORDER_URL}/new">Lập lệnh sản xuất</a>') if scope['planning'] else ''
    calendar = (f'<a href="{ORDER_URL}/calendar">Ngày nghỉ công ty</a>' if scope['admin'] or scope['director'] else '')
    plan_link = f'<a href="/production-plans/{plan}">← Về kế hoạch liên phòng</a>' if plan else ''
    content = order_index_items(db, scope, plan=plan)
    return (f'<header class="page-intro">{plan_link}<h1>Lệnh sản xuất</h1><div class="filters">{create}{calendar}</div></header>'
            f'<section class="panel">{content or "<p>Chưa có lệnh sản xuất phù hợp.</p>"}</section>')


def quality_sku_field(db, row, selected=''):
    if row['customer_id']:
        return ''
    expected = quality.expected_sku(db, row)
    if expected:
        product = db.execute('SELECT sku,name FROM own_skus WHERE id=?', (expected,)).fetchone()
        if not product:
            return '<p class="alert">SKU liên kết không còn trong danh mục. Kiểm tra hồ sơ nguồn.</p>'
        code, name = product
        return f'<p>SKU nội bộ · <strong>{escape(code)} · {escape(name)}</strong></p>{hidden("own_sku_id", expected)}'
    choices = ''.join(option(sku, f'{code} · {name}', selected)
                      for sku, code, name in db.execute('SELECT id,sku,name FROM own_skus ORDER BY name,sku'))
    return f'<label>SKU nội bộ<select name="own_sku_id" required>{option("", "Chọn SKU")}{choices}</select></label>'


def order_controls(db, scope, row, csrf, values, lots):
    actions = []
    for action in order_actions(scope, row):
        draft = values if values.get('action') == action else {}
        if action == 'edit':
            detail = draft or dict(code=row['code'], note=row['note'])
            fields = detail_fields(detail, form_rows(draft, LOT_FIELDS) if draft else
                                   ({'lot': lot, 'quantity': quantity} for lot, quantity, _ in lots))
        elif action == 'assign':
            people = ''.join(option(name, f'{label} · {name}', draft.get('assignee')) for name, label in eligible_qa(db).items())
            fields = f'<label>Nhân viên kiểm tra<select name="assignee" required>{option("", "Chọn nhân viên QA")}{people}</select></label>'
        elif action == 'check':
            fields = '<fieldset class="permissions"><legend>Checklist QA</legend>' + ''.join(
                f'<label><input type="checkbox" required name="{key}" value="1"{" checked" if draft.get(key) else ""}> {label}</label>'
                for key, label in CHECKLIST.items()) + '</fieldset>'
        else:
            required = ' required' if action in RETURNS else ''
            label = 'Lý do hoàn trả' if required else 'Ghi chú'
            fields = f'<label>{label}<textarea name="note" rows="2" maxlength="1500"{required}>{escape(draft.get("note", ""))}</textarea></label>'
            if action == 'publish':
                fields = ('<p>ERP mở hồ sơ chất lượng cho từng lô khi phát hành. Kho cấp lô nguyên liệu '
                          'đã được xác nhận xuất dùng trước khi Sản xuất bắt đầu.</p>'
                          + quality_sku_field(db, row, draft.get('own_sku_id', '')) + fields)
        form = submit_form(f'{ORDER_URL}/{row["id"]}', csrf, action, fields, revision=row['revision'], multipart=action == 'edit')
        title = 'Chỉnh sửa lệnh' if action == 'edit' else ACTIONS[action]
        actions.append(f'<details class="action-panel"{" open" if draft else ""}><summary>{title}</summary>{form}</details>')
    return f'<section class="panel"><h2>Xử lý lệnh</h2>{"".join(actions)}</section>' if actions else ''


def distribution(db, scope, row, csrf):
    if row['state'] != 'published':
        return ''
    identity = row['id']
    received = dict((department, (actor, when)) for department, actor, when in db.execute("""
        SELECT r.department,e.actor,e.happened FROM manufacturing_receipts r JOIN manufacturing_events e ON e.id=r.event_id
        WHERE r.order_id=?""", (identity,)))
    open_to = ack_choices(db, scope, row)
    items = []
    for department in DISTRIBUTION:
        label = escape(DEPARTMENTS[department])
        if department in received:
            actor, when = received[department]
            action = f'Đã nhận · {escape(actor)} · {stamped(when)}'
        elif department in open_to:
            action = submit_form(f'{ORDER_URL}/{identity}', csrf, 'ack', hidden('department', department), 'Xác nhận đã nhận')
        else:
            action = 'Chờ xác nhận'
        items.append(f'<li><strong>{label}</strong> · {action}</li>')
    return f'<section class="panel"><h2>Tiếp nhận lệnh · {len(received)}/{len(DISTRIBUTION)}</h2><ul>{"".join(items)}</ul></section>'


def order_detail(db, scope, row, csrf, values):
    identity = row['id']
    links = ''
    if row['po_id']:
        number = sales_order_code(row['po_id'])
        label = f'{number} · PO {escape(row["customer_po_ref"])}' if row['customer_po_ref'] else number
        links += f'<a href="{PO_URL}/{row["po_id"]}">{label}</a>' if can_read_po(scope, row['owner']) else f'<span>{label}</span>'
    if row['plan_id']:
        links += f'<a href="/production-plans/{row["plan_id"]}">KHSX-{row["plan_id"]:06d}</a>'
    if row['parent_id']:
        links += f'<a href="{ORDER_URL}/{row["parent_id"]}">Lệnh gốc</a>'
    if scope['planning'] and row['state'] == 'published':
        links += f'<a href="{ORDER_URL}/new?parent={identity}">Tạo lệnh bổ sung</a>'
    lots = order_lots(db, identity)
    controlled = quality.controlled_lots(db, identity)
    sku_choices = ''
    if (scope['quality_enable'] and row['state'] == 'published'
            and any(lot not in controlled and status == 'scheduled' for lot, _, status in lots)):
        sku_choices = quality_sku_field(db, row, values.get('own_sku_id', ''))
    items = []
    for lot, quantity, status in lots:
        controls = ''
        status_label = LOT_STATES[status]
        if linked := controlled.get(lot):
            status_label = quality.STATES[linked[1]][0]
            link = f'<a href="{quality.URL}/{linked[0]}">Theo dõi chất lượng lô</a>' if scope['quality_view'] else ''
            controls = f'<p>{link}</p>' if link else ''
        elif row['state'] == 'published' and scope['production']:
            options = ''.join(option(key, label, status) for key, label in LOT_STATES.items())
            fields = hidden('lot', lot) + f'<label>Tiến độ lô<select name="status">{options}</select></label>'
            controls = submit_form(f'{ORDER_URL}/{identity}', csrf, 'lot_status', fields, 'Lưu tiến độ')
        if not linked and row['state'] == 'published' and status == 'scheduled' and scope['quality_enable']:
            fields = hidden('lot', lot) + sku_choices
            quality_form = submit_form(f'{ORDER_URL}/{identity}', csrf, 'quality_enable', fields, 'Bật kiểm soát lô',
                                       revision=row['revision'])
            opened = ' open' if values.get('action') == 'quality_enable' and values.get('lot') == lot else ''
            controls = (f'<details{opened}><summary>Theo dõi chất lượng và truy xuất</summary>'
                        '<p>Lô sẽ đi qua cấp nguyên liệu, kiểm nghiệm và duyệt xuất xưởng.</p>'
                        f'{quality_form}</details>{controls}')
        items.append(f'<li><strong>{escape(lot)}</strong><span>{quantity:,} {escape(row["unit"])} · {status_label}</span>{controls}</li>')
    kind = ' · Lệnh bổ sung' if row['parent_id'] else ''
    active = STATES[row['state']]
    if row['state'] == 'published' and db.execute('SELECT count(*) FROM manufacturing_receipts WHERE order_id=?', (identity,)).fetchone()[0] == len(DISTRIBUTION):
        active += ' · Đã xác nhận đủ các phòng'
    spec = ' · '.join(filter(None, (row['customer'], row['dosage'], row['packaging'], row['assignee'] and f'QA phụ trách {row["assignee"]}')))
    contact = f'<p>Kinh doanh phụ trách · {escape(row["sales_contact"] or "Chưa phân công")}</p>' if row['customer_id'] else ''
    return (f'<header class="page-intro"><a href="{ORDER_URL}">← Lệnh sản xuất</a><h1>{escape(row["code"])}{kind}</h1>'
            f'<p>{active} · Hạn xử lý {stamped(row["due"])}</p><div class="filters">{links}</div></header>'
            f'<section class="panel"><h2>{escape(row["product"])}</h2><p>{escape(spec)}</p>{contact}'
            f'<p class="record-text">{escape(row["note"])}</p><h3>Danh sách lô</h3><ul class="research-product-list">{"".join(items)}</ul></section>'
            + order_controls(db, scope, row, csrf, values, lots) + distribution(db, scope, row, csrf)
            + history(db, ORDER_URL, identity))


def calendar_page(db, scope, csrf):
    if not (scope['admin'] or scope['director']):
        raise PermissionError
    path = f'{ORDER_URL}/calendar'
    days = ''.join(f'<li>{day} · {escape(label)} {submit_form(path, csrf, "remove", hidden("day", day), "Xóa ngày nghỉ")}</li>'
                   for day, label in db.execute('SELECT day,label FROM manufacturing_holidays ORDER BY day DESC'))
    fields = text_input('day','Ngày nghỉ',kind='date') + text_input('label','Tên ngày nghỉ',limit=120)
    return (f'<header class="page-intro"><a href="{ORDER_URL}">← Lệnh sản xuất</a><h1>Ngày nghỉ công ty</h1></header>'
            '<section class="panel"><p>ERP đã tự loại thứ Bảy và Chủ nhật. Nhập thêm các ngày nghỉ khác của công ty.</p>'
            + submit_form(path, csrf, 'save', fields, 'Lưu ngày nghỉ') + f'<ul>{days}</ul></section>')


def notice_panel(notices, csrf):
    items = ''.join(f'<li>{submit_form("/notifications", csrf, "open_manufacturing", hidden("manufacturing_event", event), escape(code + " · " + product))}'
                    f'<small>{action}</small></li>' for event, _, code, product, action in notices)
    return f'<section class="panel"><h2>Lệnh sản xuất</h2><ul>{items}</ul></section>' if items else ''
