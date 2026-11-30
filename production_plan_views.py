from html import escape
import json
from urllib.parse import urlencode

from auth import DEPARTMENTS
from production_plans import (
    ACTIONS, PLAN_EDITORS, PLAN_METADATA, RESULTS, ROADMAP, ROADMAP_STATES, STATES, TEAMS,
    coordination_rows, roadmap_access, rows, source_options,
)
from quotation_views import text_area, text_input


PLAN_URL = '/production-plans'
LEADS = (*PLAN_EDITORS, 'management')


def plan_fields(db, values, *, initial=False):
    options = ''.join(
        f'<option value="{key}"{" selected" if key == values.get("source") else ""}>{escape(label)}</option>'
        for key, label in source_options(db).items()
    )
    inputs = (
        ('product', 'Sản phẩm', 'text', 150), ('quantity', 'Số lượng', 'number', 9),
        ('unit', 'Đơn vị tính', 'text', 40),
    )
    release_fields = (
        ('lot', 'Mã lô hoặc lệnh sản xuất', 'text', 100), ('line', 'Dây chuyền', 'text', 100),
        ('response_due', 'Hạn các phòng xác nhận', 'date', 10), ('delivery', 'Ngày giao thành phẩm dự kiến', 'date', 10),
    )
    if not initial:
        release_fields += (('start', 'Bắt đầu sản xuất (kế hoạch)', 'date', 10),
                           ('finish', 'Kết thúc sản xuất (kế hoạch)', 'date', 10))
    controls = ''.join(text_input(key, label, str(values.get(key, '')), kind=kind, limit=limit)
                       for key, label, kind, limit in inputs)
    release = ''.join(text_input(key, label, str(values.get(key, '')), kind=kind, limit=limit, required=False)
                      for key, label, kind, limit in release_fields)
    metadata = ''.join(text_input(key, label, values.get(key, ''), kind='date' if key == 'contract_date' else 'text',
                                  limit=200, required=False) for key, label in PLAN_METADATA.items())
    customers = ''.join(
        f'<option value="{identity}"{" selected" if str(identity) == str(values.get("customer_id")) else ""}>'
        f'KH-{identity:06d} · {escape(name)}</option>'
        for identity, name in db.execute('SELECT id,name FROM customers ORDER BY name,id')
    )
    legacy = (f'<p class="subtle">Tên đã lưu trước đây: {escape(values["customer_name"])}. Chọn mã CRM để liên kết.</p>'
              if values.get('customer_name') and not values.get('customer_id') else '')
    return (f'<label>Nguồn kế hoạch<select name="source"><option value="">Kế hoạch độc lập</option>{options}</select></label>'
            f'<label>Mã khách hàng từ CRM<select name="customer_id"><option value="">Không chọn / tự lấy từ đơn gia công</option>'
            f'{customers}</select></label>{legacy}'
            f'<div class="profile-fields">{controls}{metadata}</div>'
            + (initial_tracking_fields(values) if initial else '')
            + text_area('note', 'Ghi chú', values.get('note', ''), required=False)
            + f'<details><summary>Thông tin cần trước khi trình duyệt</summary><div class="profile-fields">{release}</div></details>')


def plan_form(db, csrf, values):
    return f"""<header class="operations-heading planning-heading"><div><h1>Lập kế hoạch sản xuất</h1>
<p>Điền thông tin sản phẩm và các mốc đã biết. Có thể lưu nháp rồi bổ sung sau.</p></div>
<a href="{PLAN_URL}">Về dashboard sản xuất</a></header>
<section class="planning-entry panel">
<form action="{PLAN_URL}/new" method="post"><input type="hidden" name="csrf" value="{csrf}">
{plan_fields(db, values, initial=True)}
<div class="planning-save"><button>Lưu bản nháp</button><a href="{PLAN_URL}">Quay lại</a></div>
</form></section>"""


def plan_list(db, role, *, limit=None):
    privileged = role in LEADS
    results = rows(db, """
        SELECT p.id,p.state,p.published_version,v.number,v.product,v.start,
               (SELECT count(*) FROM production_coordination c
                WHERE c.plan_id=p.id AND c.version=p.published_version AND c.result='ready') AS ready,
               (SELECT count(*) FROM production_coordination c
                WHERE c.plan_id=p.id AND c.version=p.published_version AND c.result='blocked') AS blocked
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
          AND v.number=CASE WHEN ? THEN p.version ELSE p.published_version END
        ORDER BY p.state='review' DESC,v.start,p.id DESC LIMIT ?
    """, (privileged, limit or -1))
    links = []
    for item in results:
        state = STATES[item['state']] if privileged else STATES['published']
        if item['published_version']:
            state += f' · V{item["published_version"]}: {item["ready"]}/{len(TEAMS)} sẵn sàng · {item["blocked"]} vướng'
        links.append(
            f'<a class="work-row" href="{PLAN_URL}/{item["id"]}"><span>KHSX-{item["id"]:06d}</span>'
            f'<strong>{escape(item["product"])}</strong><span class="tag">{state} · {item["start"]}</span></a>'
        )
    return ''.join(links) or '<p>Chưa có kế hoạch.</p>'


TRACKING_COLUMNS = (
    ('THỜI GIAN R&D', (('research', 'Bắt đầu'), ('research', 'Kết thúc'))),
    ('TÌNH TRẠNG R&D', (('research', 'Trạng thái'),)),
    ('CHUẨN BỊ NL LÀM MẪU', (('sample_material', 'Kết thúc'),)),
    ('KD CHỐT THÔNG TIN', (('sales_confirm', 'Kết thúc'),)),
    ('NGÀY XONG MẪU', (('sample_ready', 'Kết thúc'),)),
    ('RA CHỐT THÔNG TIN', (('ra_confirm', 'Kết thúc'),)),
    ('GỬI MẪU KIỂM NGHIỆM', (('sample_test', 'Bắt đầu'), ('sample_test', 'Kết thúc'))),
    ('CHỐT FILE THIẾT KẾ', (('design_primary', 'BB1'), ('design_secondary', 'BB2'))),
    ('THỜI GIAN GIAO', (('raw_delivery', 'NL'), ('primary_delivery', 'BB1'), ('secondary_delivery', 'BB2'))),
    ('THỜI GIAN SẢN XUẤT', (('manufacture', 'Bắt đầu'), ('manufacture', 'Kết thúc'))),
    ('KIỂM NGHIỆM THÀNH PHẨM', (('finished_test', 'Bắt đầu'), ('finished_test', 'Kết thúc'))),
    ('QUÁ TRÌNH SẢN XUẤT', (('production_process', 'Bắt đầu'), ('production_process', 'Kết thúc'))),
    ('TÌNH TRẠNG SẢN XUẤT', (('manufacture', 'Trạng thái'),)),
)


def initial_tracking_fields(values):
    groups = []
    for label, columns in TRACKING_COLUMNS:
        fields = []
        for key, sub in columns:
            if sub == 'Trạng thái':
                name = f'{key}_state'
                options = ''.join(f'<option value="{state}"{" selected" if values.get(name) == state else ""}>{text}</option>'
                                  for state, text in ROADMAP_STATES.items())
                fields.append(f'<label>{sub}<select name="{name}">{options}</select></label>')
                continue
            suffix = 'start' if sub == 'Bắt đầu' else 'end'
            for prefix, timing in (('expected', 'kế hoạch'), ('actual', 'thực tế')):
                name = f'{key}_{prefix}_{suffix}'
                if key == 'manufacture' and prefix == 'expected':
                    name = 'start' if suffix == 'start' else 'finish'
                fields.append(text_input(name, f'{sub} ({timing})', values.get(name, ''), kind='date', required=False))
        groups.append(f'<fieldset class="planning-milestone"><legend>{label}</legend><div class="profile-fields">{"".join(fields)}</div></fieldset>')
    sections = (
        ('Nghiên cứu và làm mẫu', 0, 7),
        ('Thiết kế, vật tư và bao bì', 7, 9),
        ('Sản xuất và kiểm nghiệm thành phẩm', 9, len(groups)),
    )
    panels = ''.join(
        f'<details class="planning-stage"{" open" if values.get("product") else ""}><summary>{title}</summary><div>{"".join(groups[start:end])}</div></details>'
        for title, start, end in sections
    )
    return f'<div class="planning-stages"><h2>Công đoạn</h2>{panels}</div>'


def tracking_table(db, role, query, state):
    milestones = {}
    blocked = set()
    for item in rows(db, 'SELECT * FROM production_roadmap'):
        milestones[item['plan_id'], item['milestone']] = item
        if item['state'] == 'blocked':
            blocked.add(item['plan_id'])
    plans = rows(db, """
        SELECT p.id,p.state,v.product,v.quantity,v.unit,v.start,v.finish,v.details,v.note,c.name AS customer,
               c.id AS customer_id
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
          AND v.number=CASE WHEN ? THEN p.version ELSE p.published_version END
        LEFT JOIN contract_orders o ON v.source='order:' || o.id
        LEFT JOIN opportunities op ON op.id=o.opportunity_id
        LEFT JOIN customers c ON c.id=coalesce(v.customer_id,op.customer_id)
        ORDER BY v.start,p.id DESC
    """, (role in LEADS,))
    headers = ''.join(f'<th scope="col" rowspan="2">{label}</th>' for label in
                      ('STT', 'KHÁCH HÀNG', 'SẢN PHẨM', 'NGÀY KÝ HĐ', 'PHÂN LOẠI', 'DẠNG BÀO CHẾ', 'SỐ LƯỢNG / QUY CÁCH'))
    groups, subheads = [], []
    colgroups = ['<colgroup span="7"></colgroup>']
    for label, columns in TRACKING_COLUMNS:
        colgroups.append(f'<colgroup span="{len(columns)}"></colgroup>')
        if len(columns) == 1:
            groups.append(f'<th scope="col" rowspan="2">{label}</th>')
        else:
            groups.append(f'<th scope="colgroup" colspan="{len(columns)}">{label}</th>')
            subheads.extend(f'<th scope="col">{sub}</th>' for _, sub in columns)
    records = []
    for plan in plans:
        identity = plan['id']
        metadata = json.loads(plan['details'])
        customer = (f'KH-{plan["customer_id"]:06d} · {plan["customer"]}' if plan['customer_id']
                    else metadata.get('customer_name', ''))
        if query.casefold() not in f'{customer} {plan["product"]} KHSX-{identity:06d}'.casefold():
            continue
        production = milestones.get((identity, 'manufacture'))
        if state == 'review' and plan['state'] != 'review':
            continue
        if state == 'blocked_any' and identity not in blocked:
            continue
        if state in ROADMAP_STATES and state != (production['state'] if production else 'pending'):
            continue
        package = ' · '.join(filter(None, (f'{plan["quantity"]:,} {plan["unit"]}', metadata.get('packaging'))))
        values = (customer, metadata.get('contract_date'), metadata.get('classification'), metadata.get('dosage'), package)
        product = f'<a href="{PLAN_URL}/{identity}">{escape(plan["product"])}</a><small>KHSX-{identity:06d}</small>'
        cells = [f'<td>{len(records) + 1}</td>', f'<td>{escape(values[0] or "—")}</td>', f'<th scope="row">{product}</th>']
        cells.extend(f'<td>{escape(value or "—")}</td>' for value in values[1:])
        for _, columns in TRACKING_COLUMNS:
            for key, label in columns:
                item = milestones.get((identity, key))
                if label == 'Trạng thái':
                    value = ROADMAP_STATES[item['state'] if item else 'pending']
                else:
                    suffix = 'start' if label == 'Bắt đầu' else 'end'
                    expected = item['expected_' + suffix] if item else ''
                    actual = item['actual_' + suffix] if item else ''
                    if key == 'manufacture' and not expected:
                        expected = plan['start' if suffix == 'start' else 'finish']
                    value = f'<span>KH {expected or "—"}</span><small>TT {actual or "—"}</small>'
                cells.append(f'<td>{value}</td>')
        records.append(f'<tr>{"".join(cells)}<td class="record-text">{escape(plan["note"] or "—")}</td></tr>')
    if not records:
        return '<p>Không có kế hoạch phù hợp.</p>'
    return f"""<p>KH là ngày kế hoạch. TT là ngày thực tế. Chọn tên sản phẩm để mở hồ sơ.</p>
<div class="directory-scroll" tabindex="0" role="region" aria-label="Bảng theo dõi sản xuất">
<table class="directory-table production-tracking">{''.join(colgroups)}<colgroup span="1"></colgroup><thead><tr>{headers}{''.join(groups)}
<th scope="col" rowspan="2">GHI CHÚ</th></tr><tr>{''.join(subheads)}</tr></thead>
<tbody>{''.join(records)}</tbody></table></div>"""


def plan_index(db, role, query='', state=''):
    new = (f'<a class="planning-primary" href="{PLAN_URL}/new">Lập kế hoạch sản xuất</a>'
           if role in PLAN_EDITORS else '')
    query = query.strip()[:120]
    states = dict(ROADMAP_STATES, blocked_any='Có vướng mắc ở bất kỳ công đoạn nào')
    if role in LEADS:
        states['review'] = 'Chờ duyệt kế hoạch'
    state = state if state in states else ''
    options = ''.join(f'<option value="{key}"{" selected" if key == state else ""}>{label}</option>'
                      for key, label in states.items())
    return f"""<header class="operations-heading planning-heading"><div><h1>Kế hoạch sản xuất liên phòng</h1>
<p>Theo dõi từ nghiên cứu, chuẩn bị vật tư đến kiểm nghiệm thành phẩm.</p></div>{new}</header>
{planning_summary(db, role, query, state)}
<section class="panel" id="planning-table"><h2>Bảng theo dõi công đoạn</h2>
<form action="{PLAN_URL}" method="get" class="directory-filter">
<label>Mã hoặc tên khách hàng, sản phẩm hoặc mã kế hoạch<input name="q" value="{escape(query)}" maxlength="120"></label>
<label>Tình trạng<select name="state"><option value="">Tất cả</option>{options}</select></label>
<button>Lọc</button><a href="{PLAN_URL}">Xóa bộ lọc</a></form>{tracking_table(db, role, query, state)}</section>"""


def planning_summary(db, role, query, state):
    lead = role in LEADS
    total, reviewing, producing, blocked = db.execute("""
        SELECT count(*), count(CASE WHEN p.state='review' THEN 1 END),
          count(CASE WHEN EXISTS (
              SELECT 1 FROM production_roadmap r WHERE r.plan_id=p.id AND r.milestone='manufacture' AND r.state='doing'
          ) THEN 1 END),
          count(CASE WHEN EXISTS (
              SELECT 1 FROM production_roadmap r WHERE r.plan_id=p.id AND r.state='blocked'
          ) THEN 1 END)
        FROM production_plans p WHERE ? OR p.published_version IS NOT NULL
    """, (lead,)).fetchone()
    metrics = [('', 'Tổng kế hoạch', total, '')]
    if lead:
        metrics.append(('review', 'Chờ duyệt', reviewing, ' decision-approval'))
    metrics.extend((('doing', 'Đang sản xuất', producing, ''), ('blocked_any', 'Có vướng mắc', blocked, ' decision-overdue')))
    cards = []
    for key, label, count, style in metrics:
        params = urlencode({key: value for key, value in (('q', query), ('state', key)) if value})
        current = ' aria-current="true"' if state == key else ''
        cards.append(f'<a class="decision-card{style}" href="{PLAN_URL}?{escape(params)}#planning-table"{current}>'
                     f'<span>{label}</span><strong>{count}</strong></a>')
    return f'<div class="decision-grid planning-metrics">{"".join(cards)}</div>'


def coordination_panel(db, plan, role, csrf):
    identity = plan['id']
    role = 'planning' if role == 'planning_lead' else role
    history = {}
    for task, actor, note, timestamp in db.execute("""
        SELECT e.task_id,e.actor,e.note,e.created_at FROM workplace_events e
        JOIN production_coordination c ON c.task_id=e.task_id
        WHERE c.plan_id=? AND c.version=? AND e.action IN ('update','complete') ORDER BY e.id DESC
    """, (identity, plan['version'])):
        history.setdefault(task, []).append(
            f'<li><strong>{escape(actor)}</strong><small>{timestamp} UTC</small>'
            f'<span class="record-text">{escape(note)}</span></li>'
        )
    panels = []
    for row in coordination_rows(db, identity, plan['version']):
        team = row['department']
        report = ''
        if role == team and plan['version'] == plan['published_version']:
            choices = ''.join(
                f'<option value="{key}"{" selected" if row["result"] == key else ""}>{RESULTS[key]}</option>'
                for key in ('ready', 'blocked')
            )
            report = f"""<details><summary>Phản hồi của phòng</summary>
<form action="{PLAN_URL}/{identity}" method="post">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="report">
<input type="hidden" name="task" value="{row['task_id']}"><input type="hidden" name="revision" value="{row['revision']}">
<label>Trạng thái<select name="result">{choices}</select></label>
{text_area('note', 'Ghi chú, bắt buộc khi có vướng mắc', row['note'], required=False)}
{text_input('expected', 'Ngày dự kiến xử lý, bắt buộc khi có vướng mắc', row['expected'], kind='date', required=False)}
<button>Lưu phản hồi</button></form></details>"""
        actor = escape(row['actor'] or 'Chưa có người phản hồi')
        expected = f' · Dự kiến {row["expected"]}' if row['expected'] else ''
        updates = ''.join(history.get(row['task_id'], []))
        timeline = f'<details><summary>Lịch sử phản hồi</summary><ul>{updates}</ul></details>' if updates else ''
        panels.append(f"""<li id="team-{team}"><strong>{DEPARTMENTS[team]} · {RESULTS[row['result']]}</strong>
<span>{TEAMS[team]}</span><small>{actor}{expected}</small>
<span class="record-text">{escape(row['note'])}</span>{report}{timeline}</li>""")
    return f'<section class="panel"><h2>Phối hợp liên phòng</h2><ul>{"".join(panels)}</ul></section>' if panels else ''


def roadmap_panel(db, plan, role, csrf):
    identity = plan['id']
    milestones = {row['milestone']: dict(row) for row in rows(db, 'SELECT * FROM production_roadmap WHERE plan_id=?', (identity,))}
    entries = []
    for key, (label, team) in ROADMAP.items():
        item = milestones.get(key, {})
        displayed = dict(item)
        if key == 'manufacture':
            displayed['expected_start'] = displayed.get('expected_start') or plan['start']
            displayed['expected_end'] = displayed.get('expected_end') or plan['finish']
        state = item.get('state', 'pending')
        planned, actual = roadmap_access(role, key, bool(plan['published_version']))
        controls = ''
        for enabled, prefix, title in ((planned, 'expected', 'kế hoạch'), (actual, 'actual', 'thực tế')):
            if enabled:
                controls += ''.join(text_input(f'{prefix}_{suffix}', f'{term} {title}', displayed.get(f'{prefix}_{suffix}', ''),
                                               kind='date', required=False)
                                    for suffix, term in (('start', 'Bắt đầu'), ('end', 'Kết thúc')))
        if actual:
            choices = ''.join(f'<option value="{value}"{" selected" if value == state else ""}>{text}</option>'
                              for value, text in ROADMAP_STATES.items())
            controls += (f'<label>Trạng thái<select name="state">{choices}</select></label>'
                         + text_area('note', 'Ghi chú hoặc vướng mắc', item.get('note', ''), limit=1000, required=False))
        form = f"""<form method="post" action="{PLAN_URL}/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="milestone">
<input type="hidden" name="milestone" value="{key}"><input type="hidden" name="revision" value="{item.get('revision', 0)}">
<div class="profile-fields">{controls}</div><button>Lưu công đoạn</button></form>""" if controls else ''
        entries.append(f"""<li id="milestone-{key}"><details><summary>{label} · {ROADMAP_STATES[state]}</summary>
<p>{escape(DEPARTMENTS[team])}</p>
<p>Kế hoạch {displayed.get('expected_start') or '—'} → {displayed.get('expected_end') or '—'}</p>
<p>Thực tế {item.get('actual_start') or '—'} → {item.get('actual_end') or '—'}</p>
<p class="record-text">{escape(item.get('note', ''))}</p>
{f"<small>Cập nhật bởi {escape(item['actor'])}</small>" if item else ''}{form}</details></li>""")
    done = sum(item['state'] == 'done' for item in milestones.values())
    blocked = sum(item['state'] == 'blocked' for item in milestones.values())
    return f"""<section class="panel"><h2>Tiến độ từ nghiên cứu đến thành phẩm</h2>
<p>{done} hoàn tất · {blocked} có vướng mắc. Tiến độ được theo dõi chung qua các phiên bản lịch.</p>
<ul>{''.join(entries)}</ul></section>"""


def plan_detail(db, plan, role, csrf, actions):
    identity, version = plan['id'], plan['version']
    published_version = plan['published_version'] or 0
    if version < published_version:
        state = 'Phiên bản đã được thay thế'
    elif version == published_version:
        state = STATES['published']
    else:
        state = STATES[plan['state']]
    controls = []
    for action in actions:
        fields = ''
        if action in ('save', 'revise'):
            fields = plan_fields(db, {**json.loads(plan['details']), **dict(plan)})
            if action == 'revise':
                fields += text_area('change_reason', 'Lý do đổi kế hoạch', limit=1000)
        elif action == 'return':
            fields = text_area('note', 'Lý do trả lại', limit=1000)
        label = ACTIONS[action]
        form = f"""<form action="{PLAN_URL}/{identity}" method="post">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="{action}">
<input type="hidden" name="revision" value="{plan['revision']}">{fields}<button>{label}</button></form>"""
        controls.append(f'<details><summary>{label}</summary>{form}</details>' if fields else form)
    history = ''.join(
        f'<li><strong>{ACTIONS[action]} · {escape(actor)}</strong><small>{timestamp} UTC</small>'
        f'<span class="record-text">{escape(note)}</span></li>'
        for action, actor, note, timestamp in db.execute("""
            SELECT action,actor,note,created_at FROM production_plan_events
            WHERE plan_id=? AND version=? ORDER BY id DESC
        """, (identity, version))
    )
    version_links = ''.join(
        f'<a class="tag" href="{PLAN_URL}/{identity}?version={number}">V{number}</a>'
        for number in range(1, (plan['working_version'] if role in LEADS else published_version) + 1)
        if number != version
    )
    source = source_options(db).get(plan['source'], plan['source'] or 'Kế hoạch độc lập')
    customer = ''
    if plan['customer_id']:
        name = db.execute('SELECT name FROM customers WHERE id=?', (plan['customer_id'],)).fetchone()
        if name:
            customer = f'KH-{plan["customer_id"]:06d} · {name[0]}'
    if not customer:
        customer = json.loads(plan['details']).get('customer_name', '')
    metadata = ''.join(f'<div><dt>{PLAN_METADATA[key]}</dt><dd>{escape(value)}</dd></div>'
                       for key, value in json.loads(plan['details']).items() if key in PLAN_METADATA and value)
    return f"""<a class="back-link" href="{PLAN_URL}">← Kế hoạch sản xuất</a>
<h1>KHSX-{identity:06d} · {escape(plan['product'])}</h1>
<section><h2>Phiên bản {version} · {state}</h2><div class="filters">{version_links}</div>
<dl class="profile-fields">
<div><dt>Nguồn</dt><dd>{escape(source)}</dd></div>
<div><dt>Khách hàng</dt><dd>{escape(customer or '—')}</dd></div>
<div><dt>Số lượng</dt><dd>{plan['quantity']:,} {escape(plan['unit'])}</dd></div>
<div><dt>Mã lô hoặc lệnh</dt><dd>{escape(plan['lot'])}</dd></div>
<div><dt>Dây chuyền</dt><dd>{escape(plan['line'])}</dd></div>
<div><dt>Lịch sản xuất</dt><dd>{plan['start']} → {plan['finish']}</dd></div>
<div><dt>Ngày giao dự kiến</dt><dd>{plan['delivery']}</dd></div>
<div><dt>Hạn phản hồi</dt><dd>{plan['response_due']}</dd></div>
<div><dt>Người lập</dt><dd>{escape(plan['author'])}</dd></div>{metadata}</dl>
<p class="record-text">{escape(plan['note'])}</p></section>
{f'<section class="panel"><h2>Xử lý kế hoạch</h2>{"".join(controls)}</section>' if controls else ''}
{coordination_panel(db, plan, role, csrf)}
{roadmap_panel(db, plan, role, csrf)}
<section class="panel"><h2>Lịch sử kế hoạch</h2><ul>{history}</ul></section>"""
