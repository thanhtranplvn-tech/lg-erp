from html import escape

from auth import DEPARTMENTS, user_departments
from procurement_requests import (
    ACTIONS, GROUPS, KINDS, MAX_LINES, METHODS, POST_URL, STATES, TRANSITIONS, URGENCIES, URL,
    allowed_actions, material_code, money, options, reviewer_roles, supplier_code,
)


def request_form(db, user, csrf, *, row=None, values=None, plan=None, kind='purchase'):
    values = values or {}
    target = f'{POST_URL}/{row["id"]}' if row else f'{POST_URL}/new'
    hidden = (f'<input type="hidden" name="revision" value="{row["revision"]}">' if row else
              f'<input type="hidden" name="plan" value="{plan or ""}">')
    teams = DEPARTMENTS if user[1] == 'admin' else dict((team, DEPARTMENTS[team]) for team in user_departments(user))
    initial = dict(row) if row else {'department': user[4], 'kind': kind, 'urgency': 'normal'}
    saved = {line: (material, name, pack, quantity, unit, price) for line, material, name, pack, quantity, unit, price in
             db.execute('SELECT line,material,name,pack,quantity,unit,price FROM procurement_lines WHERE request=?',
                        (row['id'],))} if row else {}
    materials = {identity: f'{material_code(identity, category)} · {name} ({unit})'
                 for identity, category, name, unit in db.execute('SELECT id,kind,name,unit FROM purchase_materials ORDER BY name')}
    lines = []
    for index in range(1, MAX_LINES + 1):
        existing = saved.get(index, (None, '', '', '', '', None))
        material, name, pack, quantity, unit, price = (values.get(f'{key}_{index}', old) for key, old in
                   zip(('material', 'name', 'pack', 'quantity', 'unit', 'price'), existing))
        expanded = ' open' if index == 1 or material or name else ''
        def val(value):
            return escape(str(value if value is not None else ''))
        lines.append(f'''<details{expanded}><summary>Dòng vật tư {index}</summary>
<div class="profile-fields"><label>Mã vật tư<select name="material_{index}"><option value="">Nhập vật tư mới</option>{options(materials, material)}</select></label>
<label>Tên vật tư mới<input name="name_{index}" maxlength="180" value="{val(name)}"></label>
<label>Quy cách<input name="pack_{index}" maxlength="160" value="{val(pack)}"></label>
<label>Số lượng<input name="quantity_{index}" inputmode="decimal" value="{val(quantity)}"></label>
<label>Đơn vị<input name="unit_{index}" maxlength="40" value="{val(unit)}"></label>
<label>Đơn giá dự kiến<input name="price_{index}" inputmode="numeric" value="{val(price)}"></label></div></details>''')
    def value(key):
        return escape(str(values.get(key, initial.get(key, '')) or ''))
    return f'''<form class="procurement-form" method="post" action="{target}" enctype="multipart/form-data">{hidden}
<input type="hidden" name="csrf" value="{csrf}">
<div class="profile-fields"><label>Phòng đề xuất<select name="department" required><option value="">Chọn phòng</option>{options(teams, value("department"))}</select></label>
<label>Loại đề xuất<select name="kind">{options(KINDS, value("kind"))}</select></label>
<label>Ưu tiên<select name="urgency">{options(URGENCIES, value("urgency"))}</select></label>
<label>Ngày cần hoàn thành<input type="date" name="due" required value="{value("due")}"></label></div>
<label>Tên đề xuất<input name="title" maxlength="180" required value="{value("title")}"></label>
<label>Lý do<textarea name="reason" maxlength="2000" required>{value("reason")}</textarea></label>
<fieldset class="procurement-repair"><legend>Thông tin sửa chữa</legend><div class="profile-fields">
<label>Mã hoặc tên máy<input name="equipment" maxlength="160" value="{value("equipment")}"></label>
<label>Vị trí<input name="location" maxlength="160" value="{value("location")}"></label>
<label>Ảnh hưởng vận hành<input name="impact" maxlength="500" value="{value("impact")}"></label></div></fieldset>
<fieldset class="procurement-lines"><legend>Danh mục vật tư</legend>{''.join(lines)}</fieldset>
<label>Tài liệu hoặc ảnh hiện trạng (tối đa 4 MB)<input type="file" name="attachment"></label>
<div class="filters">{'<button name="action" value="draft">Lưu nháp</button>' if not row else ''}
<button name="action" value="submit">Gửi KHVT – Kho</button></div></form>'''


def request_detail(db, user, row, csrf, values=None):
    identity = row['id']
    actions = allowed_actions(user, row)
    fields = ''
    controls = ''
    if 'submit' in actions:
        controls = request_form(db, user, csrf, row=row, values=values)
    elif actions:
        if 'send_finance' in actions:
            suppliers = {code: f'{supplier_code(code)} · {name}' for code, name in db.execute('SELECT id,name FROM suppliers ORDER BY name')}
            budgets = {code: f'DC-{code:06d} · {product}' for code, product in db.execute('SELECT id,product FROM purchase_budgets ORDER BY id DESC')}
            fields = f'''<div class="profile-fields"><label>Phương án<select name="method"><option value="">Chọn phương án</option>{options(
                {k: METHODS[k] for k in (('buy','stock') if row['kind'] == 'purchase' else ('external','internal'))}, row['method'])}</select></label>
<label>Phòng chịu chi phí<select name="cost_department">{options(DEPARTMENTS,row['cost_department'])}</select></label>
<label>Nhà cung cấp<select name="supplier"><option value="">Chưa chọn</option>{options(suppliers,row['supplier'])}</select></label>
<label>Hồ sơ dự chi<select name="budget"><option value="">Chưa liên kết</option>{options(budgets,row['budget'])}</select></label>
<label>Dự toán trước VAT (đồng)<input name="estimate" inputmode="numeric" value="{row['estimate'] if row['estimate'] is not None else ''}"></label>
<label>Tiền VAT (đồng)<input name="vat" inputmode="numeric" value="{row['vat'] or ''}"></label></div>
<label>Phương án thực hiện<textarea name="approach" maxlength="2000">{escape(row['approach'] or '')}</textarea></label>'''
        if 'close' in actions:
            fields = '''<div class="profile-fields"><label>Thực tế trước VAT (đồng)<input name="actual" inputmode="numeric"></label>
<label>VAT thực tế (đồng)<input name="actual_vat" inputmode="numeric"></label></div>'''
        controls = f'''<form method="post" action="{POST_URL}/{identity}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{row['revision']}">
{fields}<label>Ghi chú<textarea name="note" maxlength="2000"></textarea></label>
<label>Tài liệu hoặc ảnh (tối đa 4 MB)<input type="file" name="attachment"></label>
<label>Thao tác<select name="action" required><option value="">Chọn thao tác</option>{options({key: ACTIONS[key] for key in actions})}</select></label>
<button>Lưu và chuyển bước</button></form>'''
    materials = ''.join(f'<tr><td>{escape(name)}<br><small>{escape(pack)}</small></td><td>{escape(qty)} {escape(unit)}</td>'
                        f'<td>{money(price)}</td></tr>' for name, pack, qty, unit, price in db.execute(
                            'SELECT name,pack,quantity,unit,price FROM procurement_lines WHERE request=? ORDER BY line', (identity,)))
    material_section = (f'<section class="panel"><h2>Vật tư đề xuất</h2><div class="directory-scroll"><table class="directory-table">'
                        f'<thead><tr><th>Vật tư</th><th>Số lượng</th><th>Đơn giá dự kiến</th></tr></thead><tbody>{materials}</tbody>'
                        '</table></div></section>') if materials else ''
    history = []
    for event, actor, action, note, filename, created in db.execute(
            'SELECT id,actor,action,note,name,created FROM procurement_events WHERE request=? ORDER BY id DESC', (identity,)):
        link = f'<a href="{URL}/{identity}/files/{event}">{escape(filename)}</a>' if filename else ''
        history.append(f'<li><strong>{escape(ACTIONS.get(action, "Lưu nháp"))} · {escape(actor)}</strong>'
                       f'<p>{created} UTC</p><p class="record-text">{escape(note)}</p>{link}</li>')
    group, _ = TRANSITIONS.get(row['state'], ('', {}))
    waiting = GROUPS.get(group, f'Phòng đề xuất · {row["author"]}' if group == 'requester' else '—')
    plan = f'<p><a href="/workplace/plans#personal-plan-{row["plan"]}">Kế hoạch cá nhân liên quan</a></p>' if row['plan'] else ''
    budget = f'<p><a href="/purchase-budgets/{row["budget"]}">Hồ sơ dự chi DC-{row["budget"]:06d}</a></p>' if row['budget'] and reviewer_roles(user) else ''
    method = METHODS.get(row['method'], '—')
    return f'''<header class="page-intro"><a class="back-link" href="{URL}">← Đề xuất mua sắm &amp; sửa chữa</a>
<h1>{escape(row['title'])}</h1><p>DX-{identity:06d} · {KINDS[row['kind']]} · {STATES[row['state']]}</p></header>
<section class="panel"><h2>Thông tin đề xuất</h2>
<p><strong>Đang chờ</strong> {escape(waiting)}</p>
<dl class="profile-fields"><div><dt>Phòng đề xuất</dt><dd>{escape(DEPARTMENTS[row['department']])}</dd></div>
<div><dt>Người đề xuất</dt><dd>{escape(row['author'])}</dd></div><div><dt>Ngày cần hoàn thành</dt><dd>{row['due']}</dd></div>
<div><dt>Phòng chịu chi phí</dt><dd>{escape(DEPARTMENTS[row['cost_department']])}</dd></div>
<div><dt>Ưu tiên</dt><dd>{URGENCIES[row['urgency']]}</dd></div><div><dt>Phương án</dt><dd>{method}</dd></div>
<div><dt>Dự toán sau VAT</dt><dd>{money(None if row['estimate'] is None else row['estimate'] + row['vat'])}</dd></div>
<div><dt>Thực tế sau VAT</dt><dd>{money(None if row['actual'] is None else row['actual'] + row['actual_vat'])}</dd></div></dl>
<p class="record-text">{escape(row['reason'])}</p>
<p>{escape(' · '.join(filter(None, (row['equipment'], row['location'], row['impact']))))}</p>
<p class="record-text">{escape(row['approach'] or '')}</p>{plan}{budget}</section>
{material_section}{f'<section class="panel"><h2>Xử lý hồ sơ</h2>{controls}</section>' if controls else ''}
<section class="panel"><h2>Lịch sử xử lý</h2><ol>{''.join(history)}</ol></section>'''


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
                states = [state for state, (role, _) in TRANSITIONS.items() if role in roles]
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
    records = db.execute(f'''SELECT id,title,department,kind,state,due FROM procurement_requests r
                            WHERE {condition} ORDER BY id DESC LIMIT 100''', params).fetchall()
    summaries = db.execute(f'''SELECT cost_department,kind,count(*),
                        sum(CASE WHEN state IN ('approved','execution','acceptance','settlement','closed') THEN estimate+vat END),
                        sum(actual+actual_vat),sum(CASE WHEN actual IS NOT NULL THEN actual+actual_vat-estimate-vat END)
                        FROM procurement_requests r WHERE {condition} GROUP BY cost_department,kind''', params)
    totals = ''.join(f'<tr><td>{escape(DEPARTMENTS[team])}</td><td>{KINDS[kind]}</td><td>{count}</td>'
                     f'<td>{money(estimate)}</td><td>{money(actual)}</td><td>{money(diff)}</td></tr>'
                     for team, kind, count, estimate, actual, diff in summaries)
    rows = ''.join(f'<li><a href="{URL}/{code}"><strong>{escape(title)}</strong></a> · DX-{code:06d}'
                   f'<br><small>{escape(DEPARTMENTS[team])} · {KINDS[kind]} · {STATES[state]} · Hạn {due}</small></li>'
                   for code, title, team, kind, state, due in records)
    items = db.execute(f'''SELECT r.department,l.name,l.unit,count(DISTINCT r.id),
                        sum(CASE WHEN r.state IN ('settlement','closed') THEN cast(l.quantity AS REAL) END)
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
    return f'''<header class="page-intro"><h1>Đề xuất mua sắm &amp; sửa chữa</h1>
<nav class="filters"><a href="{URL}/new?kind=purchase">+ Đề xuất mua sắm</a><a href="{URL}/new?kind=repair">+ Đề xuất sửa chữa</a></nav></header>
<section class="panel"><form method="get" action="{URL}">
<label>Tìm mã đề xuất, tên, thiết bị hoặc vật tư<input name="q" value="{escape(search)}"></label>
<div class="profile-fields">{''.join(controls)}</div><button>Lọc hồ sơ</button></form></section>
<section class="panel"><h2>Chi phí theo phòng chịu chi phí</h2><div class="directory-scroll"><table class="directory-table">
<thead><tr><th>Phòng</th><th>Loại</th><th>Hồ sơ</th><th>Dự toán đã duyệt</th><th>Thực tế</th><th>Chênh lệch</th></tr></thead>
<tbody>{totals or '<tr><td colspan="6">Chưa có dữ liệu.</td></tr>'}</tbody></table></div></section>
<section class="panel"><details><summary>Danh mục vật tư và thiết bị theo phòng</summary>
<h3>Vật tư đề xuất</h3><ul>{material_rows or '<li>Chưa có dữ liệu.</li>'}</ul>
<h3>Thiết bị sửa chữa</h3><ul>{repair_rows or '<li>Chưa có dữ liệu.</li>'}</ul></details></section>
<section class="panel"><h2>Hồ sơ gần đây</h2><ul>{rows or '<li>Chưa có đề xuất.</li>'}</ul></section>'''
