from html import escape

from auth import DEPARTMENTS, user_departments
from home_chrome import deadline_label
from products import today
from procurement_requests import (
    ACTIONS, GROUPS, KINDS, MAX_LINES, METHODS, NOTE_REQUIRED, POST_URL, ROUTES, STATES, TRANSITIONS, URGENCIES, URL, VAT_RATES,
    allowed_actions, can_record_direct_payment, direct_material_problem, line_amount, material_code, material_total,
    material_vat, money, options, request_lines, reviewer_roles, supplier_code, tax_amount,
)


def request_form(db, user, csrf, *, row=None, values=None, plan=None, kind='purchase'):
    values = values or {}
    target = f'{POST_URL}/{row["id"]}' if row else f'{POST_URL}/new'
    hidden = (f'<input type="hidden" name="revision" value="{row["revision"]}">' if row else
              f'<input type="hidden" name="plan" value="{plan or ""}">')
    teams = DEPARTMENTS if user[1] == 'admin' else dict((team, DEPARTMENTS[team]) for team in user_departments(user))
    initial = (dict(row) if row else {'department': user[4], 'kind': kind, 'urgency': 'normal',
                                     'route': 'direct' if kind == 'expense' else 'standard'})
    saved = {line[0]: line[1:] for line in request_lines(db, row['id'])} if row else {}
    materials = {identity: f'{material_code(identity, category)} · {name} ({unit})'
                 for identity, category, name, unit in db.execute('SELECT id,kind,name,unit FROM purchase_materials ORDER BY name')}
    lines = []
    for index in range(1, MAX_LINES + 1):
        existing = saved.get(index, (None, '', '', '', '', None, None))
        material, name, pack, quantity, unit, price, rate = (values.get(f'{key}_{index}', old) for key, old in
                   zip(('material', 'name', 'pack', 'quantity', 'unit', 'price', 'vat_rate'), existing))
        expanded = ' open' if index == 1 or material or name else ''
        def val(value):
            return escape(str(value if value is not None else ''))
        lines.append(f'''<details data-procurement-line{expanded}><summary>Dòng vật tư {index}</summary>
<div class="profile-fields"><label>Mã vật tư<select name="material_{index}"><option value="">Nhập vật tư mới</option>{options(materials, material)}</select></label>
<label>Tên vật tư mới<input name="name_{index}" maxlength="180" value="{val(name)}"></label>
<label>Quy cách<input name="pack_{index}" maxlength="160" value="{val(pack)}"></label>
<label>Số lượng<input name="quantity_{index}" inputmode="decimal" value="{val(quantity)}"></label>
<label>Đơn vị<input name="unit_{index}" maxlength="40" value="{val(unit)}"></label>
<label>Đơn giá trước VAT<input name="price_{index}" inputmode="numeric" maxlength="18" value="{val(price)}"></label>
<label>Thuế suất VAT<select name="vat_rate_{index}"><option value="">Chọn VAT</option>{options(VAT_RATES, rate)}</select></label></div></details>''')
    def value(key):
        raw = values.get(key, initial.get(key, ''))
        return escape(str(raw if raw is not None else ''))
    return f'''<form class="procurement-form" method="post" action="{target}" enctype="multipart/form-data">{hidden}
<input type="hidden" name="csrf" value="{csrf}">
<div class="profile-fields"><label>Phòng đề xuất<select name="department" required><option value="">Chọn phòng</option>{options(teams, value("department"))}</select></label>
<label>Loại đề xuất<select name="kind">{options(KINDS, value("kind"))}</select></label>
<label>Ưu tiên<select name="urgency">{options(URGENCIES, value("urgency"))}</select></label>
<label>Ngày cần hoàn thành<input type="date" name="due" required value="{value("due")}"></label></div>
<label class="procurement-route">Luồng xử lý<select name="route">{options(ROUTES, value("route"))}</select></label>
<label>Tên đề xuất<input name="title" maxlength="180" required value="{value("title")}"></label>
<label>Lý do<textarea name="reason" maxlength="2000" required>{value("reason")}</textarea></label>
<fieldset class="procurement-direct"><legend>Thông tin đề xuất chi trực tiếp</legend>
<label>Đơn vị hoặc người nhận tiền<input name="payment_recipient" maxlength="180" value="{value("payment_recipient")}"></label>
<div class="profile-fields procurement-manual-estimate procurement-vat-choice">
<label>Số tiền trước VAT (đồng)<input name="estimate" maxlength="18" inputmode="numeric" value="{value("estimate")}"></label>
<label>Thuế suất VAT<select name="vat_rate"><option value="">Nhập số tiền VAT</option>{options(VAT_RATES, value("vat_rate"))}</select></label>
<label class="procurement-manual-vat">Tiền VAT (đồng, nếu có)<input name="vat" maxlength="18" inputmode="numeric" value="{value("vat")}"></label></div>
<div class="procurement-auto-estimate profile-fields">
<div><strong id="procurement-total-label">Tiền hàng trước VAT</strong><output data-procurement-total aria-labelledby="procurement-total-label">Tính theo vật tư</output></div>
<div><strong id="procurement-tax-label">Tiền VAT</strong><output data-procurement-tax aria-labelledby="procurement-tax-label">Chọn VAT từng dòng</output></div>
<div><strong id="procurement-gross-label">Tổng sau VAT</strong><output data-procurement-gross aria-labelledby="procurement-gross-label">—</output></div></div></fieldset>
<fieldset class="procurement-repair"><legend>Thông tin sửa chữa</legend><div class="profile-fields">
<label>Mã hoặc tên máy<input name="equipment" maxlength="160" value="{value("equipment")}"></label>
<label>Vị trí<input name="location" maxlength="160" value="{value("location")}"></label>
<label>Ảnh hưởng vận hành<input name="impact" maxlength="500" value="{value("impact")}"></label></div></fieldset>
<fieldset class="procurement-lines"><legend>Danh mục vật tư</legend>{''.join(lines)}</fieldset>
<label>Tài liệu hoặc ảnh hiện trạng (tối đa 10 MB)<input type="file" name="attachment"></label>
<div class="filters">{'<button name="action" value="draft">Lưu nháp</button>' if not row else ''}
<button name="action" value="submit"><span class="procurement-send-standard">Gửi KHVT – Kho</span>
<span class="procurement-send-direct">Trình Tổng giám đốc duyệt chi</span></button></div></form>
<script defer src="/procurement-totals.js"></script>'''


def request_steps(row):
    direct = row['route'] == 'direct'
    stages = (
        (('Đề xuất', ('draft', 'returned')), ('Tổng giám đốc duyệt', ('direct_review',)),
         ('KT–NS chi', ('payment', 'closed'))) if direct else
        (('Đề xuất', ('draft', 'returned')), ('Rà soát', ('planning', 'finance')),
         ('Tổng giám đốc duyệt', ('executive',)), ('Thực hiện', ('approved', 'execution', 'acceptance')),
         ('Chốt chi phí', ('settlement', 'closed')))
    )
    active = next((index for index, (_, states) in enumerate(stages) if row['state'] in states), None)
    if active is None:
        return ''
    items = []
    for index, (label, _) in enumerate(stages):
        done = row['state'] == 'closed' or index < active
        current = index == active and not done
        marker = '✓' if done else str(index + 1)
        flags = ' class="procurement-step-done"' if done else ' aria-current="step"' if current else ''
        items.append(f'<li{flags}><span aria-hidden="true">{marker}</span>{label}</li>')
    return f'<ol class="procurement-steps" aria-label="Các bước xử lý">{"".join(items)}</ol>'


def request_controls(db, user, row, csrf, values, supplier, problem):
    identity = row['id']
    choices = dict(allowed_actions(user, row))
    if problem:
        choices.pop('approve_direct', None)
        choices.pop('pay_direct', None)
    if not choices:
        return ''
    if 'submit' in choices:
        return request_form(db, user, csrf, row=row, values=values)
    if row['state'] == 'executive' and not ((row['estimate'] or 0) + (row['vat'] or 0)):
        choices.pop('approve_direct', None)
    previous = values.get('action')
    def prefill(key, fallback=''):
        return escape(str(values.get(key, fallback)))
    forms = []
    for action in choices:
        if action == 'internal':
            continue
        same_form = previous == action or (action == 'send_finance' and previous == 'internal')
        opened = same_form if previous else not forms
        fields = ''
        if action == 'send_finance':
            suppliers = {code: f'{supplier_code(code)} · {name}' for code, name in db.execute('SELECT id,name FROM suppliers ORDER BY name')}
            budgets = {code: f'DC-{code:06d} · {product}' for code, product in db.execute('SELECT id,product FROM purchase_budgets ORDER BY id DESC')}
            methods = {key: METHODS[key] for key in (('buy', 'stock') if row['kind'] == 'purchase' else ('external', 'internal'))}
            fields = f'''<div class="profile-fields procurement-vat-choice"><label>Phương án<select name="method" required><option value="">Chọn phương án</option>
{options(methods, values.get('method', row['method']))}</select></label>
<label>Phòng chịu chi phí<select name="cost_department">{options(DEPARTMENTS, values.get('cost_department', row['cost_department']))}</select></label>
<label>Nhà cung cấp<select name="supplier"><option value="">Chưa chọn</option>{options(suppliers, values.get('supplier', row['supplier']))}</select></label>
<label>Hồ sơ dự chi<select name="budget"><option value="">Chưa liên kết</option>{options(budgets, values.get('budget', row['budget']))}</select></label>
<label>Dự toán trước VAT (đồng)<input name="estimate" inputmode="numeric" maxlength="14" value="{prefill('estimate', row['estimate'] if row['estimate'] is not None else '')}"></label>
<label>Thuế suất VAT<select name="vat_rate"><option value="">Nhập số tiền VAT</option>{options(VAT_RATES, values.get('vat_rate', row['vat_rate']))}</select></label>
<label class="procurement-manual-vat">Tiền VAT (đồng)<input name="vat" inputmode="numeric" maxlength="18" value="{prefill('vat', row['vat'] or '')}"></label></div>
<label>Phương án thực hiện<textarea name="approach" maxlength="2000" required>{prefill('approach', row['approach'] or '')}</textarea></label>'''
        elif action == 'approve_direct' and row['route'] == 'standard':
            fields = f'''<label>Đơn vị hoặc người nhận tiền<input name="payment_recipient" maxlength="180"
value="{prefill('payment_recipient', supplier)}" required></label>'''
        elif action in ('close', 'pay_direct'):
            direct = action == 'pay_direct'
            fields = f'''<div class="profile-fields">
<label>Số tiền thực tế trước VAT (đồng)<input name="actual" inputmode="numeric" maxlength="14" required
value="{prefill('actual', row['estimate'] if direct else '') if same_form or direct else ''}"></label>
<label>VAT thực tế (đồng, nếu có)<input name="actual_vat" inputmode="numeric" maxlength="14"
value="{prefill('actual_vat', row['vat'] or '') if same_form or direct else ''}"></label></div>'''
            if direct:
                current = today()
                fields += f'''<div class="profile-fields"><label>Ngày chi<input type="date" name="paid_on"
value="{prefill('paid_on', current)}" max="{current}" required></label>
<label>Số chứng từ hoặc mã giao dịch<input name="payment_ref" maxlength="120" value="{prefill('payment_ref')}" required></label></div>'''
        buttons = f'<button name="action" value="{action}">{ACTIONS[action]}</button>'
        if action == 'send_finance' and 'internal' in choices:
            buttons += f'<button class="procurement-secondary" name="action" value="internal">{ACTIONS["internal"]}</button>'
        note_label = 'Lý do' if action in NOTE_REQUIRED else 'Ghi chú (nếu có)'
        note = prefill('note') if same_form else ''
        note_field = (f'<label>{note_label}<textarea name="note" rows="2" maxlength="2000"'
                      f'{" required" if action in NOTE_REQUIRED else ""}>{note}</textarea></label>')
        upload = '<label>Chứng từ hoặc tài liệu (tối đa 10 MB)<input type="file" name="attachment"></label>'
        if action not in NOTE_REQUIRED and action != 'send_finance':
            extras = (f'<details class="procurement-upload"{" open" if note else ""}>'
                      f'<summary>Ghi chú và đính kèm</summary>{note_field}{upload}</details>')
        else:
            extras = note_field + f'<details class="procurement-upload"><summary>Đính kèm tài liệu</summary>{upload}</details>'
        label = 'Phương án và dự toán' if action == 'send_finance' else ACTIONS[action]
        forms.append(f'''<details class="procurement-action"{' open' if opened else ''}>
<summary>{label}</summary><form method="post" action="{POST_URL}/{identity}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{row['revision']}">
{fields}{extras}<div class="filters">{buttons}</div></form></details>''')
    return ''.join(forms)


def request_detail(db, user, row, csrf, values=None, *, payment_link=''):
    identity = row['id']
    values = values or {}
    state = row['state']
    direct = row['route'] == 'direct'
    lines = request_lines(db, identity)
    problem = direct_material_problem(row, lines) if direct and state in ('direct_review', 'payment') else ''
    supplier = db.execute('SELECT name FROM suppliers WHERE id=?', (row['supplier'],)).fetchone() if row['supplier'] else None
    supplier_name = supplier[0] if supplier else ''
    controls = request_controls(db, user, row, csrf, values, supplier_name, problem)
    action_panel = f'<section class="panel procurement-next"><h2>Xử lý bước này</h2>{controls}</section>' if controls else ''
    materials = []
    for _, _, name, pack, qty, unit, price, rate in lines:
        amount = line_amount(qty, price)
        tax = tax_amount(amount, rate)
        tax_label = f'{rate}% · {money(tax)}' if tax is not None else '—'
        materials.append(f'<tr><td>{escape(name)}<br><small>{escape(pack)}</small></td><td>{escape(qty)} {escape(unit)}</td>'
                         f'<td>{money(price)}</td><td>{money(amount)}</td><td>{tax_label}</td></tr>')
    total = material_total(lines)
    tax_total = material_vat(lines)
    subtotal = ''
    if total is not None:
        gross = (f'<tr><th scope="row" colspan="4">Tổng sau VAT</th><td><strong>{money(total + tax_total)}</strong></td></tr>'
                 if tax_total is not None else '')
        subtotal = (f'<tfoot><tr><th scope="row" colspan="3">Cộng tiền hàng và VAT</th>'
                    f'<td><strong>{money(total)}</strong></td><td>{money(tax_total)}</td></tr>{gross}</tfoot>')
    material_section = (f'<section class="panel procurement-materials"><h2>Vật tư đề xuất</h2><div class="directory-scroll"><table class="directory-table">'
                        f'<thead><tr><th>Vật tư</th><th>Số lượng</th><th>Đơn giá trước VAT</th><th>Thành tiền trước VAT</th><th>VAT</th></tr>'
                        f'</thead><tbody>{"".join(materials)}</tbody>{subtotal}'
                        '</table></div></section>') if materials else ''
    discrepancy = (f'<div class="alert procurement-feedback" role="alert"><strong>Đối chiếu tiền vật tư</strong>'
                   f'<p>{escape(problem)}</p></div>') if problem else ''
    history, documents = [], []
    latest_feedback = ''
    for event, actor, action, note, filename, created in db.execute(
            'SELECT id,actor,action,note,name,created FROM procurement_events WHERE request=? ORDER BY id DESC', (identity,)):
        title = ACTIONS.get(action, 'Lưu nháp')
        note_line = f'<p class="record-text">{escape(note)}</p>' if note else ''
        if not history and note and action in ('return_requester', 'return_direct', 'return_planning', 'reject'):
            latest_feedback = (f'<div class="alert procurement-feedback"><strong>{title}</strong>'
                               f'<p class="record-text">{escape(note)}</p></div>')
        history.append(f'<li><strong>{title} · {escape(actor)}</strong><small>{created} UTC</small>{note_line}</li>')
        if filename:
            documents.append(f'<li><a href="{URL}/{identity}/files/{event}">{escape(filename)}</a><small>{title}</small></li>')
    group = TRANSITIONS.get(state, ('', {}))[0]
    waiting = 'Phòng đề xuất' if group == 'requester' else GROUPS.get(group, '')
    status = 'Đã xác nhận chi' if direct and state == 'closed' else STATES[state]
    estimate = None if row['estimate'] is None else row['estimate'] + (row['vat'] or 0)
    actual = None if row['actual'] is None else row['actual'] + (row['actual_vat'] or 0)
    amount_label = ('Đã chi' if direct else 'Chi phí thực tế') if actual is not None else (
        'Số tiền trên hồ sơ' if problem else 'Số tiền được duyệt' if state == 'payment'
        else 'Số tiền đề xuất' if direct else 'Dự toán sau VAT')
    amount = money(actual if actual is not None else estimate)
    facts = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in (
        ('Phòng đề xuất', DEPARTMENTS[row['department']]), ('Người đề xuất', row['author']),
        ('Phòng chịu chi phí', DEPARTMENTS[row['cost_department']]), ('Ưu tiên', URGENCIES[row['urgency']]),
        ('Người nhận tiền', row['payment_recipient']),
        ('VAT dự kiến', money(row['vat']) + (f' · {row["vat_rate"]}%' if row['vat_rate'] is not None else '')
         if row['vat'] is not None else ''),
        ('Số tiền đã duyệt', money(estimate) if direct and actual is not None else ''),
        ('Ngày chi', row['paid_on']), ('Số chứng từ / giao dịch', row['payment_ref']),
        ('Phương án', METHODS.get(row['method'], '')), ('Nhà cung cấp', supplier_name),
        ('Thiết bị', row['equipment']), ('Vị trí', row['location']), ('Ảnh hưởng', row['impact']),
    ) if value)
    plan = f'<a href="/workplace/plans#personal-plan-{row["plan"]}">Kế hoạch cá nhân</a>' if row['plan'] else ''
    budget = f'<a href="/purchase-budgets/{row["budget"]}">Dự chi DC-{row["budget"]:06d}</a>' if row['budget'] and reviewer_roles(user) else ''
    linked = f'<div class="filters">{plan}{budget}{payment_link}</div>' if plan or budget or payment_link else ''
    approach = f'<p class="record-text">{escape(row["approach"])}</p>' if row['approach'] else ''
    files = f'<ul>{"".join(documents)}</ul>' if documents else '<p>Chưa có tệp đính kèm.</p>'
    return f'''<div class="procurement-detail">
<header class="page-intro procurement-header"><a class="back-link" href="{URL}">← Đề xuất mua sắm &amp; sửa chữa</a>
<div class="procurement-heading"><div><small>DX-{identity:06d} · {KINDS[row['kind']]}</small>
<h1>{escape(row['title'])}</h1></div><span class="tag">{status}</span></div>
<dl class="procurement-summary"><div><dt>Bộ phận xử lý</dt><dd>{escape(waiting or '—')}</dd></div>
<div><dt>{amount_label}</dt><dd>{amount}</dd></div>
<div><dt>Ngày cần hoàn thành</dt><dd>{deadline_label(row['due'])}</dd></div></dl>{request_steps(row)}</header>
{discrepancy}{latest_feedback}{action_panel}
<div class="procurement-content">
<div><section class="panel"><h2>Nội dung đề xuất</h2><p class="record-text">{escape(row['reason'])}</p>
<dl class="profile-fields">{facts}</dl>{approach}{linked}</section>{material_section}</div>
<aside><section class="panel procurement-documents"><h2>Tài liệu đính kèm</h2>{files}</section>
<details class="panel procurement-history"><summary>Lịch sử xử lý · {len(history)}</summary>
<ol>{''.join(history)}</ol></details></aside>
</div></div>'''


def request_index(db, user, query):
    roles = reviewer_roles(user)
    suppliers = {str(code): f'{supplier_code(code)} · {name}' for code, name in db.execute('SELECT id,name FROM suppliers ORDER BY name')} if roles else {}
    filters = [
        ('department', 'Phòng đề xuất', DEPARTMENTS), ('kind', 'Loại', KINDS), ('state', 'Trạng thái', STATES),
        ('queue', 'Phạm vi', {'mine': 'Đề xuất của tôi', 'review': 'Chờ tôi xử lý'}),
    ]
    if roles:
        filters.extend((('cost_department', 'Phòng chịu chi phí', DEPARTMENTS), ('supplier', 'Nhà cung cấp', suppliers)))
    where, params, controls = [], [], []
    if roles:
        where.append("(state<>'draft' OR author=?)")
    else:
        where.append('author=?')
    params.append(user[0])
    for key, label, choices in filters:
        value = query.get(key, [''])[0]
        controls.append(f'<label>{label}<select name="{key}"><option value="">Tất cả</option>{options(choices,value)}</select></label>')
        if value not in choices:
            continue
        if key == 'queue':
            if value == 'mine':
                where.append('author=?')
                params.append(user[0])
            else:
                states = [state for state, (role, _) in TRANSITIONS.items()
                          if role in roles and (state != 'payment' or can_record_direct_payment(user))]
                where.append('(state IN (' + ','.join('?' for _ in states) + ') OR (author=? AND state IN (\'returned\',\'acceptance\')))')
                params.extend((*states, user[0]))
        else:
            where.append(f'{key}=?')
            params.append(value)
    for key, operator, label in (('from', '>=', 'Từ ngày'), ('to', '<=', 'Đến ngày')):
        value = query.get(key, [''])[0]
        controls.append(f'<label>{label}<input type="date" name="{key}" value="{escape(value)}"></label>')
        if value:
            where.append(f'date(created){operator}?')
            params.append(value)
    search = query.get('q', [''])[0][:180].strip()
    if search:
        where.append("(title LIKE ? OR equipment LIKE ? OR printf('DX-%06d',id) LIKE ? OR EXISTS"
                     " (SELECT 1 FROM procurement_lines WHERE request=r.id AND name LIKE ?))")
        params.extend([f'%{search}%'] * 4)
    condition = ' AND '.join(where)
    records = db.execute(f'''SELECT id,title,department,kind,state,due,route FROM procurement_requests r
                            WHERE {condition} ORDER BY id DESC LIMIT 100''', params).fetchall()
    summaries = db.execute(f'''SELECT cost_department,kind,count(*),
                        sum(CASE WHEN state IN ('approved','execution','acceptance','settlement','payment','closed') THEN estimate+vat END),
                        sum(actual+actual_vat),sum(CASE WHEN actual IS NOT NULL THEN actual+actual_vat-estimate-vat END)
                        FROM procurement_requests r WHERE {condition} GROUP BY cost_department,kind''', params)
    totals = ''.join(f'<tr><td>{escape(DEPARTMENTS[team])}</td><td>{KINDS[kind]}</td><td>{count}</td>'
                     f'<td>{money(estimate)}</td><td>{money(actual)}</td><td>{money(diff)}</td></tr>'
                     for team, kind, count, estimate, actual, diff in summaries)
    rows = ''.join(f'<li><a class="request-row" href="{URL}/{code}"><small>DX-{code:06d}</small>'
                   f'<strong>{escape(title)}</strong><small>{escape(DEPARTMENTS[team])} · {KINDS[kind]} · Hạn {deadline_label(due)}</small>'
                   f'<span class="tag">{"Đã xác nhận chi" if lane == "direct" and state == "closed" else STATES[state]}</span></a></li>'
                   for code, title, team, kind, state, due, lane in records)
    items = db.execute(f'''SELECT r.department,l.name,l.unit,count(DISTINCT r.id),
                        sum(CASE WHEN r.route='standard' AND r.state IN ('settlement','closed') THEN cast(l.quantity AS REAL) END)
                        FROM procurement_requests r JOIN procurement_lines l ON l.request=r.id WHERE {condition}
                        GROUP BY r.department,l.name,l.unit ORDER BY r.department,l.name LIMIT 100''', params)
    material_rows = ''.join(f'<li>{escape(DEPARTMENTS[team])} · <strong>{escape(name)}</strong> · {count} hồ sơ'
                            f'{f" · {quantity:g} {escape(unit)} đã nghiệm thu" if quantity is not None else ""}</li>'
                            for team, name, unit, count, quantity in items)
    repairs = db.execute(f'''SELECT r.department,r.equipment,count(*),sum(r.actual+r.actual_vat)
                             FROM procurement_requests r WHERE {condition} AND r.kind='repair'
                             GROUP BY r.department,r.equipment ORDER BY r.department,r.equipment LIMIT 100''', params)
    repair_rows = ''.join(f'<li>{escape(DEPARTMENTS[team])} · <strong>{escape(equipment)}</strong> · {count} hồ sơ · {money(cost)}</li>'
                          for team, equipment, count, cost in repairs)
    expanded = ' open' if any(query.get(key, [''])[0] for key, _, _ in filters) or query.get('from') or query.get('to') else ''
    return f'''<header class="page-intro request-heading"><h1>Đề xuất mua sắm &amp; sửa chữa</h1>
<nav class="filters"><a href="{URL}/new?kind=purchase">+ Đề xuất mua sắm</a><a href="{URL}/new?kind=repair">+ Đề xuất sửa chữa</a>
<a href="{URL}/new?kind=expense">+ Đề xuất chi trực tiếp</a></nav></header>
<section class="panel request-list"><div class="panel-heading"><h2>Hồ sơ gần đây</h2><a href="{URL}?queue=review">Chờ tôi xử lý</a></div>
<form method="get" action="{URL}">
<label>Tìm đề xuất<input name="q" placeholder="Mã, tên, thiết bị hoặc vật tư" value="{escape(search)}"></label>
<button>Lọc hồ sơ</button>
<details{expanded}><summary>Bộ lọc theo phòng, loại, trạng thái và ngày</summary>
<div class="profile-fields">{''.join(controls)}</div><a href="{URL}">Xóa bộ lọc</a></details></form>
<ul>{rows or '<li>Chưa có đề xuất phù hợp.</li>'}</ul></section>
<section class="panel request-costs"><h2>Chi phí theo phòng chịu chi phí</h2><div class="directory-scroll"><table class="directory-table">
<thead><tr><th>Phòng</th><th>Loại</th><th>Hồ sơ</th><th>Dự toán đã duyệt</th><th>Thực tế</th><th>Chênh lệch</th></tr></thead>
<tbody>{totals or '<tr><td colspan="6">Chưa có dữ liệu.</td></tr>'}</tbody></table></div></section>
<section class="panel"><details><summary>Danh mục vật tư và thiết bị theo phòng</summary>
<h3>Vật tư đề xuất</h3><ul>{material_rows or '<li>Chưa có dữ liệu.</li>'}</ul>
<h3>Thiết bị sửa chữa</h3><ul>{repair_rows or '<li>Chưa có dữ liệu.</li>'}</ul></details></section>'''
