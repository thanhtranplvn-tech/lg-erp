from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode

import quality
from file_views import attachment_links, batch_upload
from qc import QC_FILE_COUNT, QC_FILE_LIMIT, QC_RESULTS


KINDS = {'material': 'Nguyên liệu', 'finished': 'Thành phẩm'}
FILTERS = {'pending': 'Cần xử lý', 'risk': 'Không đạt hoặc tạm giữ', 'released': 'Đã duyệt', 'all': 'Tất cả'}
OPEN_STATES = {'pending', 'running', 'testing', 'qa_pass', 'qa_fail', 'retest', 'reviewed', 'held'}
RISK_STATES = {'qa_fail', 'retest', 'rejected', 'held'}


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(str(value), quote=True)}">'


def time_label(value):
    clock = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    return clock.astimezone(timezone(timedelta(hours=7))).strftime('%d/%m/%Y · %H:%M')


def day_label(value):
    return datetime.fromisoformat(value).strftime('%d/%m/%Y') if value else '—'


def state_badge(row):
    state = row['status']
    tone = 'risk' if state in RISK_STATES else 'good' if state == 'released' else 'pending'
    label = quality.state_label(row)
    if state == 'released' and row['expires_on'] < quality.today():
        tone, label = 'risk', 'Đã hết hạn'
    return f'<span class="quality-badge quality-{tone}">{label}</span>'


def lot_card(row):
    kind = 'material' if row['material_lot_id'] else 'finished'
    stage = quality.STATES[row['status']][1]
    return (f'<a class="quality-lot-row" href="{quality.URL}/{row["id"]}">'
            f'<span><small>{KINDS[kind]} · {escape(row["code"])}</small><strong>{escape(row["title"])}</strong></span>'
            f'<span class="quality-lot-status">{state_badge(row)}<small>{stage}</small></span></a>')


def lot_index(db, scope, query):
    search = query.get('q', [''])[0][:120].strip()
    selected = query.get('filter', ['pending'])[0]
    if selected not in FILTERS:
        selected = 'pending'
    kind = query.get('kind', [''])[0]
    if kind not in KINDS:
        kind = ''
    rows = list(quality.record_rows(db))
    filters = {
        'pending': [row for row in rows if row['status'] in OPEN_STATES],
        'risk': [row for row in rows if row['status'] in RISK_STATES],
        'released': [row for row in rows if row['status'] == 'released' and row['expires_on'] >= quality.today()],
        'all': rows,
    }
    cards = ''.join(
        f'<a href="{quality.URL}?{escape(urlencode(dict(filter=key, q=search, kind=kind)))}" '
        f'aria-current="{"true" if key == selected else "false"}"><span>{label}</span><strong>{len(filters[key])}</strong></a>'
        for key, label in FILTERS.items() if key != 'all'
    )
    option = ''.join(f'<option value="{key}"{" selected" if kind == key else ""}>{label}</option>'
                     for key, label in KINDS.items())
    matched = [row for row in filters[selected]
               if (not kind or (kind == 'material') == bool(row['material_lot_id']))
               and search.casefold() in f'{row["title"]} {row["code"]} {row["order_code"] or ""}'.casefold()]
    matched.sort(key=lambda row: not quality.pending(scope, row))
    listing = ''.join(lot_card(row) for row in matched[:100])
    limit = '<p>Hiển thị 100 lô đầu tiên. Lọc theo mã lô hoặc tên để xem tiếp.</p>' if len(matched) > 100 else ''
    mine = sum(quality.pending(scope, row) for row in rows)
    return f"""<header class="quality-hero"><h1>{quality.TITLE}</h1>
<p>Theo dõi lô từ nhập kho, kiểm nghiệm đến quyết định xuất dùng hoặc xuất xưởng.</p></header>
<div class="quality-metrics">{cards}</div>
<section class="panel quality-list"><div class="panel-heading"><h2>{FILTERS[selected]}</h2>
<a href="/workplace/queue?module=quality-lots">Chờ tôi xử lý ({mine})</a></div>
<form class="quality-filters" method="get" action="{quality.URL}">
{hidden('filter', selected)}
<label>Tìm lô<input name="q" maxlength="120" value="{escape(search)}" placeholder="Mã lô, sản phẩm hoặc lệnh sản xuất"></label>
<label>Loại lô<select name="kind"><option value="">Tất cả</option>{option}</select></label>
<button>Lọc</button><a href="{quality.URL}?filter=all">Xem mọi trạng thái</a></form>
{listing or '<p class="quality-empty">Không có lô phù hợp.</p>'}{limit}</section>"""


def progression(row):
    material = bool(row['material_lot_id'])
    first = 'Nhập kho' if material else 'Sản xuất'
    last = 'Xuất dùng' if material else 'Xuất xưởng'
    indices = {'pending': 0, 'running': 0, 'testing': 1, 'retest': 1, 'qa_pass': 2, 'qa_fail': 2,
               'held': 2, 'reviewed': 3, 'released': 3, 'rejected': 2}
    current = indices[row['status']]
    steps = []
    for index, label in enumerate((first, 'QC kiểm', 'QA rà soát', last)):
        past = ' class="quality-step-done"' if index < current else ''
        active = ' aria-current="step"' if index == current else ''
        steps.append(f'<li{past}{active}>{label}</li>')
    return f'<ol class="quality-steps" aria-label="Các bước xử lý lô">{"".join(steps)}</ol>'


def test_fields(row, values):
    qc_metadata = (f'<div class="quality-form-grid">'
                   f'<label>Mã hồ sơ QC<input name="code" maxlength="80" value="{escape(values.get("code", ""))}" required></label>'
                   f'<label>Tiêu chuẩn cơ sở<input name="standard" maxlength="4000" value="{escape(values.get("standard", ""))}" required></label></div>'
                   if not row['qc_record_id'] else '')
    choices = ''.join(f'<label><input type="radio" name="result" value="{key}"'
                      f'{" checked" if key == values.get("result") else ""} required> {label}</label>'
                      for key, label in QC_RESULTS.items())
    return f"""{qc_metadata}<fieldset class="quality-results"><legend>Kết quả kiểm nghiệm</legend>{choices}</fieldset>
<label>Kết luận<textarea name="conclusion" rows="3" maxlength="4000" required>{escape(values.get('conclusion', ''))}</textarea></label>
{batch_upload('Biên bản hoặc phiếu kiểm nghiệm', max_files=QC_FILE_COUNT, max_total=QC_FILE_LIMIT)}"""


def action_form(row, csrf, action, body, *, secondary=False):
    enctype = ' enctype="multipart/form-data"' if action == 'test' else ''
    button = ' class="button-secondary"' if secondary else ''
    return (f'<form class="quality-action-form" action="{quality.URL}/{row["id"]}" method="post"'
            f'{enctype}>'
            f'{hidden("csrf", csrf)}{hidden("action", action)}{hidden("revision", row["revision"])}'
            f'{body}<button{button}>{quality.ACTIONS[action]}</button></form>')


def select_options(rows, selected):
    return ''.join(
        f'<option value="{key}"{" selected" if str(key) == selected else ""}>{escape(label)}</option>'
        for key, label in rows
    )


def allocation_fields(db, row, values, *, remove=False):
    if remove:
        entries = [(key, f'{name} · {code} · {quantity} {unit}') for key, name, code, quantity, unit, _ in
                   quality.material_links(db, row['id'], for_material=False)]
    else:
        entries = [(key, f'{name} · {code} · Còn {quantity:f} {unit}') for key, name, code, quantity, unit in
                   quality.available_inputs(db, row['id'])]
    if not entries:
        return ''
    options = select_options(entries, values.get('material_case_id'))
    select = (f'<label>Lô nguyên liệu<select name="material_case_id" required>'
              f'<option value="">Chọn lô</option>{options}</select></label>')
    if remove:
        return select + f'<label>Lý do<textarea name="note" rows="2" maxlength="2000" required>{escape(values.get("note", ""))}</textarea></label>'
    return (f'<div class="quality-form-grid">{select}'
            f'<label>Số lượng cấp<input name="quantity" inputmode="decimal" maxlength="16" '
            f'value="{escape(values.get("quantity", ""))}" required></label></div>')


def production_fields(row, action, values):
    if action == 'start':
        return '<p>Xác nhận lô đã nhận đủ nguyên liệu theo danh sách cấp.</p>'
    if action == 'finish':
        day = escape(values.get('manufactured') or quality.today())
        expiry = escape(values.get('expiry', ''))
        output = escape(values.get('output', ''))
        return (f'<div class="quality-form-grid"><label>Sản lượng thực tế ({escape(row["unit"])})'
                f'<input name="output" type="number" min="1" max="{row["planned_quantity"]}" value="{output}" required></label>'
                f'<label>Ngày sản xuất<input name="manufactured" type="date" value="{day}" required></label>'
                f'<label>Hạn sử dụng<input name="expiry" type="date" value="{expiry}" required></label></div>')
    remaining = row['output'] - row['dispatched']
    return (f'<p>Còn có thể giao <strong>{remaining} {escape(row["unit"])}</strong> cho {escape(row["customer"])}.</p>'
            f'<div class="quality-form-grid"><label>Số phiếu xuất hoặc chứng từ'
            f'<input name="dispatch_ref" maxlength="120" value="{escape(values.get("dispatch_ref", ""))}" required></label>'
            f'<label>Số lượng giao<input name="quantity" type="number" min="1" max="{remaining}" '
            f'value="{escape(values.get("quantity", ""))}" required></label></div>')


def controls(db, row, scope, csrf, values):
    actions = quality.actions_for(scope, row)
    blocks = []
    for action in actions:
        draft = values if values.get('action') == action else {}
        note = escape(values.get('note', '')) if values.get('action') == action else ''
        if action == 'test':
            body = test_fields(row, draft)
        elif action in ('allocate', 'unallocate'):
            body = allocation_fields(db, row, draft, remove=action == 'unallocate')
            if not body:
                if action == 'allocate':
                    blocks.append('<p>Kho chưa có lô nguyên liệu còn khả dụng để cấp.</p>')
                continue
        elif action in ('start', 'finish', 'ship'):
            if action == 'start' and not row['allocated']:
                blocks.append('<p>Chờ Kho cấp nguyên liệu theo số lô.</p>')
                continue
            body = production_fields(row, action, draft)
        elif action in ('review', 'retest', 'reject', 'hold', 'release_finished'):
            required = action != 'review'
            label = 'Lý do hoặc căn cứ' if required else 'Ghi chú rà soát'
            body = f'<label>{label}<textarea name="note" rows="2" maxlength="2000"{" required" if required else ""}>{note}</textarea></label>'
        else:
            body = '<p>Kho có thể cấp lô nguyên liệu này cho sản xuất sau khi xác nhận.</p>'
        secondary = action in ('reject', 'hold', 'unallocate')
        form = action_form(row, csrf, action, body, secondary=secondary)
        if secondary:
            opened = ' open' if values.get('action') == action else ''
            form = f'<details{opened}><summary>{quality.ACTIONS[action]}</summary>{form}</details>'
        blocks.append(form)
    if not blocks:
        return ''
    return f'<section class="panel quality-action"><h2>Xử lý lô</h2>{"".join(blocks)}</section>'


def result_panel(db, row):
    files = {}
    for identity, attempt, name in db.execute('SELECT id,attempt_id,name FROM qc_files WHERE record_id=? ORDER BY id',
                                              (row['qc_record_id'],)):
        files.setdefault(attempt, []).append(attachment_links(f'{quality.URL}/{row["id"]}/files/{identity}', name))
    entries = []
    for identity, number, result, conclusion, actor, timestamp in quality.attempts(db, row):
        tone = 'good' if result == 'pass' else 'risk'
        attached = ''.join(f'<li>{item}</li>' for item in files.get(identity, ()))
        entries.append(f'<article class="quality-attempt"><header><h3>Lần {number}</h3>'
                       f'<span class="quality-badge quality-{tone}">{QC_RESULTS[result]}</span></header>'
                       f'<p>{escape(conclusion)}</p><small>{escape(actor)} · {time_label(timestamp)}</small>'
                       f'{"<ul>" + attached + "</ul>" if attached else ""}</article>')
    header = (f'<p><strong>{escape(row["qc_code"])}</strong> · Tiêu chuẩn {escape(row["standard"])}</p>'
              if row['qc_record_id'] else '')
    return (f'<section class="panel"><h2>Kết quả kiểm nghiệm</h2>{header}'
            f'{"".join(entries) or "<p>Chưa có kết quả QC.</p>"}</section>')


def history_panel(db, row):
    entries = ''.join(
        f'<li><strong>{quality.ACTIONS[action]}</strong><small>{escape(name)} · {time_label(timestamp)}'
        f'{f" · Lần kiểm {attempt}" if attempt else ""}</small>'
        f'{f"<p>{escape(note)}</p>" if note else ""}</li>'
        for action, _, note, timestamp, attempt, name in quality.history(db, row['id'])
    )
    return f'<section class="panel"><h2>Lịch sử xử lý</h2><ol class="quality-timeline">{entries}</ol></section>'


def trace_panel(db, row):
    material = bool(row['material_lot_id'])
    links = ''.join(
        f'<li><strong><a href="{quality.URL}/{key}">{escape(code)}</a> · {escape(name)}</strong>'
        f'<small>{escape(quantity.replace(".", ","))} {escape(unit)} · {escape(actor)}</small></li>'
        for key, name, code, quantity, unit, actor in quality.material_links(db, row['id'], for_material=material)
    )
    heading = 'Lô sản xuất nhận nguyên liệu' if material else 'Nguyên liệu đã cấp'
    label = ('Còn có thể cấp' if row['status'] == 'released' and row['expires_on'] >= quality.today()
             else 'Lượng chưa cấp')
    remaining = (f'<p>{label} <strong>{quality.material_balance(db, row["id"],row["planned_quantity"]):f} '
                 f'{escape(row["unit"])}</strong></p>') if material else ''
    items = f'<ul class="quality-linked-lots">{links}</ul>' if links else '<p>Chưa có lô liên kết.</p>'
    return f'<section class="panel"><h2>{heading}</h2>{remaining}{items}</section>'


def dispatch_panel(db, row, scope):
    entries = ''.join(
        f'<li><strong>{escape(reference)} · {escape(customer)}</strong>'
        f'<small>{quantity} {escape(row["unit"])} · {escape(actor)} · {time_label(stamp)}</small></li>'
        for reference, customer, quantity, actor, stamp in quality.shipments(db, row)
    )
    listing = f'<ul class="quality-linked-lots">{entries}</ul>' if entries else '<p>Chưa có lượt giao.</p>'
    if row['own_sku_id'] and scope['warehouse']:
        listing = f'<p>Giao hàng theo đơn giữ lô trong Sản phẩm Life Gift.</p>{listing}'
    return '<section class="panel"><h2>Giao hàng theo số lô</h2>' + listing + '</section>'


def fact(label, value):
    return f'<div><dt>{label}</dt><dd>{value or "—"}</dd></div>'


def lot_detail(db, row, scope, csrf, values):
    material = bool(row['material_lot_id'])
    kind = KINDS['material' if material else 'finished']
    origin = (f'<a href="/purchase-materials/{row["material_id"]}">Danh mục nguyên liệu</a>' if scope['warehouse'] else '')
    if not material:
        origin = f'<a href="/records/manufacturing-orders/{row["order_id"]}">{escape(row["order_code"])}</a>'
    quantity_label = 'Số lượng kế hoạch'
    if material:
        quantity_label = 'Tồn kiểm đếm khi gửi QC' if row['material_opening_quantity'] else 'Số lượng nhập'
    summary = ''.join((
        fact(quantity_label, escape(str(row['planned_quantity'])) + ' ' + escape(row['unit'])),
        fact('Hạn sử dụng', day_label(row['expires_on'])),
        fact('Bước hiện tại', quality.STATES[row['status']][1]),
    ))
    metadata = ''.join((
        fact('Ngày sản xuất', day_label(row['made_on'])),
        fact('Nhà cung cấp', escape(row['supplier'] or '')) if material else fact('Lệnh sản xuất', origin),
        fact('Chứng từ nhập', escape(row['receipt_ref'])) if material else
        fact('Sản lượng thực tế', f'{row["output"]} {escape(row["unit"])}' if row['output'] else ''),
    ))
    customer = '' if material else fact('Khách hàng' if row['customer_id'] else 'Mã SKU nội bộ',
                                         escape(row['customer'] or row['own_sku'] or ''))
    result = result_panel(db, row)
    actions = controls(db, row, scope, csrf, values)
    main = result + actions if row['result'] and scope['qa_disposition'] else actions + result
    return f"""<a class="back-link" href="{quality.URL}">← Danh sách lô</a>
<header class="quality-hero"><div class="quality-hero-top"><span>{kind} · {escape(row['code'])}</span>{state_badge(row)}</div>
<h1>{escape(row['title'])}</h1>{progression(row)}</header>
<dl class="quality-facts">{summary}</dl>
<div class="quality-detail-grid"><div>{main}{trace_panel(db, row)}</div>
<div><section class="panel quality-metadata"><h2>Thông tin lô</h2><dl>{metadata}{customer}</dl>
{origin if material else ''}</section>{'' if material else dispatch_panel(db, row, scope)}{history_panel(db, row)}</div></div>"""


def notice_panel(notices, csrf):
    rows = ''.join(
        f'<form class="quality-notice" action="/notifications" method="post">{hidden("csrf", csrf)}'
        f'{hidden("action", "open_quality")}{hidden("quality_event", event)}'
        f'<button class="work-row"><strong>{escape(code)} · {escape(title)}</strong><span>{escape(label)}</span></button></form>'
        for event, _, code, title, label in notices
    )
    return f'<section class="panel"><h2>{quality.TITLE}</h2>{rows}</section>' if rows else ''
