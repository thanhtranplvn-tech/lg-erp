from html import escape
import json
import so_plan_views
from urllib.parse import urlencode

from auth import DEPARTMENTS
from crm import search_text
from customer_handover_views import HANDOVER_URL
from discussion_views import discussion_time
from products import today
from production_collaboration import (
    NOTICE_LABELS as COLLABORATION_NOTICE_LABELS, SALES_TARGETS, STATUSES as COLLABORATION_STATES, TARGETS,
)
from production_plans import (
    ACTIONS, PLAN_EDITORS, PLAN_LEADS, PLAN_METADATA, PLAN_NOTICE_LABELS, RESULTS, ROADMAP, ROADMAP_STATES, STATES, TEAMS,
    DECLARATION, coordination_rows, plan_version_sql, roadmap_access, rows, schedule_checks, schedule_index, source_options,
)
from quotation_views import text_area, text_input
from quality import STATES as QUALITY_STATES, URL as QUALITY_URL


PLAN_URL = '/production-plans'
REVIEW_FILTERS = {'review': 'Chờ duyệt kế hoạch', 'approved': 'Đã duyệt, chờ phát hành'}
NO_MATCHING_PLANS = '<p>Không có kế hoạch phù hợp.</p>'


def schedule_link(identity, checks):
    by_version = {}
    for risk in checks or ():
        by_version.setdefault(risk.version, risk.label)
    return ''.join(f'<small><a class="deadline-late" href="{PLAN_URL}/{identity}?version={version}#plan-schedule">'
                   f'V{version} · {escape(label)} →</a></small>' for version, label in by_version.items())


def schedule_hint(delivery='', *, active=True):
    if not active:
        return ''
    return (f'<p class="alert" role="status" data-schedule-check="{today()}" '
            f'data-delivery="{escape(delivery)}" hidden></p>')


def plan_notice_panel(entries, csrf):
    links = ''.join(f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                    f'<input type="hidden" name="event" value="{event}"><button class="notice-open" name="action"'
                    f' value="open_production_plan">{PLAN_NOTICE_LABELS[action]} · {escape(product)}</button></form></li>'
                    for event, _, product, action in entries)
    return f'<section class="panel"><h2>Kế hoạch sản xuất liên phòng</h2><ul>{links}</ul></section>' if links else ''


def collaboration_notice_panel(entries, csrf):
    links = ''.join(
        f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="event" value="{event}"><button class="notice-open" name="action"'
        f' value="open_plan_collaboration">{escape(COLLABORATION_NOTICE_LABELS[action])} · {escape(product)}'
        f' · {escape(SALES_TARGETS.get(target, TARGETS[target]))}</button></form></li>'
        for event, _, _, target, product, action in entries
    )
    return f'<section class="panel"><h2>Phối hợp kế hoạch sản xuất</h2><ul>{links}</ul></section>' if links else ''


def plan_fields(db, values, *, initial=False, open_schedule=False):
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
            + '<label><input type="checkbox" name="company_view" value="1"'
            + (' checked' if str(values.get('company_view')) == '1' else '')
            + '> Toàn công ty được xem sau khi phát hành</label>'
            + f'<details{" open" if open_schedule else ""}><summary>Thông tin cần trước khi trình duyệt</summary>'
              f'<div class="profile-fields">{release}</div></details>{schedule_hint()}')


def plan_form(db, csrf, values, *, order_scope=None):
    values, origin = so_plan_views.draft_source(db, order_scope, values)
    if origin and not values:
        return origin + '<a href="/records/customer-pos">Về danh sách đơn bán hàng</a>'
    return f"""<header class="operations-heading planning-heading"><div><h1>Lập kế hoạch sản xuất</h1>
<p>Điền thông tin sản phẩm và các mốc đã biết. Có thể lưu nháp rồi bổ sung sau.</p></div>
<a href="{PLAN_URL}">Về dashboard sản xuất</a></header>
<section class="planning-entry panel">
<form action="{PLAN_URL}/new" method="post"><input type="hidden" name="csrf" value="{csrf}">
{origin}{plan_fields(db, values, initial=True, open_schedule=bool(origin))}
<div class="planning-save"><button>Lưu bản nháp</button><a href="{PLAN_URL}">Quay lại</a></div>
</form></section><script defer src="/production-tracking.js"></script>"""


def plan_list(db, role, *, limit=None):
    results = rows(db, f"""
        SELECT p.id,CASE WHEN v.number=p.published_version THEN 'published' ELSE p.state END AS state,
               p.published_version,v.number,v.product,v.start,
               (SELECT count(*) FROM production_coordination c
                WHERE c.plan_id=p.id AND c.version=p.published_version AND c.result='ready') AS ready,
               (SELECT count(*) FROM production_coordination c
                WHERE c.plan_id=p.id AND c.version=p.published_version AND c.result='blocked') AS blocked
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
          AND v.number={plan_version_sql(role)}
        WHERE (?=0 OR v.company_view=1)
        ORDER BY p.state='review' DESC,v.start,p.id DESC LIMIT ?
    """, (role == 'company', limit or -1))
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
    ('CÔNG BỐ SẢN PHẨM', (('ra_submit', 'Nộp'), ('ra_follow', 'Theo dõi'), ('ra_result', 'Kết quả'))),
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


def tracking_rows(db, role, query, state):
    search = search_text(query)
    milestones = {}
    for item in rows(db, 'SELECT * FROM production_roadmap'):
        milestones.setdefault(item['plan_id'], {})[item['milestone']] = item
    plans = rows(db, f"""
        SELECT p.id,CASE WHEN v.number=p.published_version THEN 'published' ELSE p.state END AS state,
               v.product,v.quantity,v.unit,v.start,v.finish,v.delivery,v.details,v.note,c.name AS customer,
               c.id AS customer_id,coalesce(nullif(u.full_name,''),c.owner,'') AS owner
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
          AND v.number={plan_version_sql(role)}
        LEFT JOIN contract_orders o ON v.source='order:' || o.id
        LEFT JOIN opportunities op ON op.id=o.opportunity_id
        LEFT JOIN customers c ON c.id=coalesce(v.customer_id,op.customer_id)
        LEFT JOIN users u ON u.username=c.owner
        WHERE (?=0 OR v.company_view=1)
        ORDER BY v.start,p.id DESC
    """, (role == 'company',))
    for plan in plans:
        identity = plan['id']
        metadata = json.loads(plan['details'])
        customer = (f'KH-{plan["customer_id"]:06d} · {plan["customer"]}' if plan['customer_id']
                    else metadata.get('customer_name', ''))
        if search not in search_text(f'{customer} {plan["product"]} KHSX-{identity:06d} {plan["owner"]}'):
            continue
        items = milestones.get(identity, {})
        production = items.get('manufacture')
        if state in REVIEW_FILTERS and plan['state'] != state:
            continue
        if state == 'blocked_any' and not any(item['state'] == 'blocked' for item in items.values()):
            continue
        if state in ROADMAP_STATES and state != (production['state'] if production else 'pending'):
            continue
        yield plan, metadata, customer, items


def tracking_table(plans, empty=NO_MATCHING_PLANS, *, risks=None):
    headers = ''.join(f'<th scope="col" rowspan="2"{css}>{label}</th>' for label, css in (
        ('STT', ''), ('KHÁCH HÀNG', ' class="tracking-customer"'), ('SẢN PHẨM', ' class="tracking-product"'),
        ('NGÀY KÝ HĐ', ''), ('PHÂN LOẠI', ''), ('DẠNG BÀO CHẾ', ''), ('SỐ LƯỢNG / QUY CÁCH', ''), ('HẠN GIAO', ''),
    ))
    groups, subheads = [], []
    colgroups = ['<colgroup span="8"></colgroup>']
    for label, columns in TRACKING_COLUMNS:
        colgroups.append(f'<colgroup span="{len(columns)}"></colgroup>')
        if len(columns) == 1:
            groups.append(f'<th scope="col" rowspan="2">{label}</th>')
        else:
            groups.append(f'<th scope="colgroup" colspan="{len(columns)}">{label}</th>')
            subheads.extend(f'<th scope="col">{sub}</th>' for _, sub in columns)
    records = []
    for plan, metadata, customer, milestones in plans:
        identity = plan['id']
        package = ' · '.join(filter(None, (f'{plan["quantity"]:,} {plan["unit"]}', metadata.get('packaging'))))
        values = (metadata.get('contract_date'), metadata.get('classification'), metadata.get('dosage'), package, plan['delivery'])
        product = f'<a href="{PLAN_URL}/{identity}">{escape(plan["product"])}</a><small>KHSX-{identity:06d}</small>'
        product += schedule_link(identity, (risks or {}).get(identity))
        owner = f'<small>KD: {escape(plan["owner"])}</small>' if plan['owner'] else ''
        cells = [f'<td>{len(records) + 1}</td>', f'<td class="tracking-customer">{escape(customer or "—")}{owner}</td>',
                 f'<th scope="row" class="tracking-product">{product}</th>']
        cells.extend(f'<td>{escape(value or "—")}</td>' for value in values)
        for _, columns in TRACKING_COLUMNS:
            for key, label in columns:
                item = milestones.get(key)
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
        return empty
    return f"""<p>KH là ngày kế hoạch. TT là ngày thực tế. Chọn tên sản phẩm để mở hồ sơ.</p>
<div class="tracking-top-scroll" hidden tabindex="0" role="region" aria-label="Cuộn ngang bảng theo dõi"><div></div></div>
<div class="directory-scroll tracking-scroll" tabindex="0" role="region" aria-label="Bảng theo dõi sản xuất">
<table class="directory-table production-tracking">{''.join(colgroups)}<colgroup span="1"></colgroup><thead><tr>{headers}{''.join(groups)}
<th scope="col" rowspan="2">GHI CHÚ</th></tr><tr>{''.join(subheads)}</tr></thead>
<tbody>{''.join(records)}</tbody></table></div><script defer src="/production-tracking.js"></script>"""


def priority_milestone(milestones):
    priority = {'blocked': 0, 'doing': 1, 'pending': 2}
    tracked = ((key, milestones[key]) for key in ROADMAP if key in milestones and milestones[key]['state'] in priority)
    return min(tracked, key=lambda entry: (priority[entry[1]['state']],
               entry[1]['expected_end'] or entry[1]['expected_start'] or '9999-12-31'), default=None)


def overview_table(plans, empty=NO_MATCHING_PLANS, *, risks=None):
    desktop, mobile = [], []
    labels = ('Công đoạn cần chú ý', 'Phòng phụ trách', 'Mốc kế hoạch', 'Hạn giao', 'Trạng thái')
    for plan, _, customer, milestones in plans:
        identity = plan['id']
        selected = priority_milestone(milestones)
        stage, team, next_date = 'Chưa có mốc đang mở', '—', '—'
        state = ''
        if selected:
            key, item = selected
            label, department = ROADMAP[key]
            stage = f'<a href="{PLAN_URL}/{identity}#milestone-{key}">{escape(label)}</a>'
            team = escape(DEPARTMENTS[department])
            next_date = escape(item['expected_end'] or item['expected_start'] or (plan['delivery'] if key == 'delivery' else '') or '—')
            state = item['state']
            if state == 'blocked' and item['note']:
                excerpt = item['note']
                stage += f'<small>{escape(excerpt[:150])}{"…" if len(excerpt) > 150 else ""}</small>'
        plan_state = plan['state']
        status = STATES[plan_state] if plan_state in REVIEW_FILTERS else ROADMAP_STATES.get(state, STATES[plan_state])
        tone = ' overdue-pill' if state == 'blocked' else ''
        facts = (stage, team, next_date, escape(plan['delivery'] or '—'), f'<span class="tag{tone}">{status}</span>')
        product = (f'<a href="{PLAN_URL}/{identity}">{escape(plan["product"])}</a>'
                   f'<small>{escape(customer or "Chưa gắn khách hàng")} · KHSX-{identity:06d}</small>')
        if plan['owner']:
            product += f'<small>Kinh doanh: {escape(plan["owner"])}</small>'
        product += schedule_link(identity, (risks or {}).get(identity))
        desktop.append(f'<tr><th scope="row">{product}</th>{"".join(f"<td>{value}</td>" for value in facts)}</tr>')
        details = ''.join(f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in zip(labels, facts))
        mobile.append(f'<li><strong>{product}</strong><dl>{details}</dl></li>')
    if not desktop:
        return empty
    heads = ''.join(f'<th scope="col">{label}</th>' for label in labels)
    return f"""<div class="directory-scroll plan-compact-table" tabindex="0" role="region" aria-label="Tổng quan kế hoạch">
<table class="directory-table"><thead><tr><th scope="col">Khách hàng · Sản phẩm</th>{heads}</tr></thead>
<tbody>{''.join(desktop)}</tbody></table></div>
<ul class="plan-compact-cards" aria-label="Kế hoạch theo sản phẩm">{''.join(mobile)}</ul>"""


def plan_index(db, role, query='', state='', view=''):
    new = (f'<a class="planning-primary" href="{PLAN_URL}/new">Lập kế hoạch sản xuất</a>'
           if role in PLAN_EDITORS else '')
    query = query.strip()[:120]
    states = dict(ROADMAP_STATES, blocked_any='Có vướng mắc ở bất kỳ công đoạn nào',
                  schedule_risk='Cần rà lịch')
    if role != 'company':
        states.update(REVIEW_FILTERS)
    state = state if state in states else ''
    full = view == 'full'
    risks = schedule_index(db, role, today())
    plans = list(tracking_rows(db, role, query, state))
    review = [row for row in plans if row[0]['id'] in risks]
    if state == 'schedule_risk':
        plans = review
    empty = NO_MATCHING_PLANS
    if role not in PLAN_LEADS and not (query or state):
        empty = ('<p>Chưa có kế hoạch đã phát hành cho toàn công ty.</p>' if role == 'company' else
                 '<p>Chưa có kế hoạch để theo dõi. Hồ sơ sẽ xuất hiện tại đây từ lúc trình duyệt.</p>')
    listing = (tracking_table if full else overview_table)(plans, empty, risks=risks)
    tabs = ''.join(
        f'<a class="tag" href="{PLAN_URL}?{escape(urlencode(dict(q=query, state=state, view=key)))}#planning-table"'
        f'{" aria-current=page" if full == bool(key) else ""}>{label}</a>'
        for key, label in (('', 'Tổng quan'), ('full', 'Bảng đầy đủ'))
    )
    if review or state == 'schedule_risk':
        params = urlencode(dict(q=query, state='schedule_risk', view='full' if full else ''))
        active = ' aria-current="true"' if state == 'schedule_risk' else ''
        label = f'Cần rà lịch · {len(review)}' if not state or active else 'Cần rà lịch'
        tabs += f'<a class="tag approval-pill" href="{PLAN_URL}?{escape(params)}#planning-table"{active}>{label}</a>'
    options = ''.join(f'<option value="{key}"{" selected" if key == state else ""}>{label}</option>'
                      for key, label in states.items())
    return f"""<header class="operations-heading planning-heading"><div><h1>Kế hoạch sản xuất liên phòng</h1>
<p>Theo dõi từ nghiên cứu, chuẩn bị vật tư đến kiểm nghiệm thành phẩm.</p></div>{new}</header>
{planning_summary(db, role, query, state, view if full else '')}
<section class="panel" id="planning-table"><div class="panel-heading"><h2>{'Bảng theo dõi công đoạn' if full else 'Tổng quan kế hoạch'}</h2>
<nav class="filters" aria-label="Chế độ xem kế hoạch">{tabs}</nav></div>
<form action="{PLAN_URL}" method="get" class="directory-filter">
<input type="hidden" name="view" value="{'full' if full else ''}">
<label>Tìm khách hàng, sản phẩm, mã kế hoạch hoặc người phụ trách<input name="q" value="{escape(query)}" maxlength="120"></label>
<label>Tình trạng<select name="state"><option value="">Tất cả</option>{options}</select></label>
<button>Lọc</button><a href="{PLAN_URL}{'?view=full' if full else ''}">Xóa bộ lọc</a></form>{listing}</section>"""


def planning_summary(db, role, query, state, view=''):
    lead = role in PLAN_LEADS
    total, reviewing, producing, blocked = db.execute(f"""
        SELECT count(*), count(CASE WHEN p.state='review' THEN 1 END),
          count(CASE WHEN EXISTS (
              SELECT 1 FROM production_roadmap r WHERE r.plan_id=p.id AND r.milestone='manufacture' AND r.state='doing'
          ) THEN 1 END),
          count(CASE WHEN EXISTS (
              SELECT 1 FROM production_roadmap r WHERE r.plan_id=p.id AND r.state='blocked'
          ) THEN 1 END)
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
            AND v.number={plan_version_sql(role)}
        WHERE (?=0 OR v.company_view=1)
    """, (role == 'company',)).fetchone()
    total_label = 'Kế hoạch đã phát hành' if role == 'company' else 'Tổng kế hoạch'
    metrics = [('', total_label, total, '')]
    if lead:
        metrics.append(('review', 'Chờ duyệt', reviewing, ' decision-approval'))
    metrics.extend((('doing', 'Đang sản xuất', producing, ''), ('blocked_any', 'Có vướng mắc', blocked, ' decision-overdue')))
    cards = []
    for key, label, count, style in metrics:
        params = urlencode({key: value for key, value in (('q', query), ('state', key), ('view', view)) if value})
        current = ' aria-current="true"' if state == key else ''
        cards.append(f'<a class="decision-card{style if count else ""}" href="{PLAN_URL}?{escape(params)}#planning-table"{current}>'
                     f'<span>{label}</span><strong>{count}</strong></a>')
    return f'<div class="decision-grid planning-metrics">{"".join(cards)}</div>'


STATUS_TONES = {'done': 'done', 'ready': 'done', 'released': 'done', 'published': 'done',
                'complete': 'done', 'working': 'active', 'doing': 'active', 'review': 'active', 'approved': 'active',
                'blocked': 'warning', 'returned': 'warning'}
LOT_EXCEPTIONS = {'qa_fail', 'retest', 'held', 'rejected'}


def plan_day(value):
    if not value:
        return '—'
    return f'<time datetime="{escape(value)}">{escape("/".join(reversed(value.split("-"))))}</time>'


def day_range(start, end):
    return f'{plan_day(start)} → {plan_day(end)}' if start or end else 'Chưa có ngày'


def plan_status(state, label):
    return f'<span class="plan-status is-{STATUS_TONES.get(state, "muted")}">{escape(label)}</span>'


def detail_disclosure(identity, label, content, *, note='', opened=False):
    summary = f'<small>{escape(note)}</small>' if note else ''
    return (f'<details class="plan-detail-disclosure" id="{identity}"{" open" if opened else ""}>'
            f'<summary><span>{escape(label)}</span>{summary}</summary>'
            f'<div class="plan-disclosure-content">{content}</div></details>')


def may_report(plan, role, team, delegated):
    return (('planning' if role == 'planning_lead' else role) == team or team in delegated) and (
        plan['version'] == plan['published_version'])


def collaboration_block(plan, csrf, target, assignment, people, actor, *, can_assign=False, retry=None):
    current = assignment or {}
    editable = plan['version'] == plan['published_version']
    can_assign = editable and can_assign
    can_report = editable and current.get('username') == actor and bool(actor)
    if not current and not (can_assign and people):
        return ''

    common = (f'<input type="hidden" name="csrf" value="{csrf}">'
              f'<input type="hidden" name="target" value="{escape(target)}">'
              f'<input type="hidden" name="version" value="{plan["version"]}">'
              f'<input type="hidden" name="revision" value="{current.get("revision", 0)}">')
    controls = []
    if current:
        origin = ''
        if target in SALES_TARGETS:
            origin = ' · Theo CRM' if current.get('from_crm') else ' · Chỉ định riêng'
        controls.append(
            f'<div class="plan-collaborator-heading"><span>Người phối hợp{origin}</span>'
            f'<strong>{escape(current["name"])}</strong>'
            f'{plan_status(current["status"], COLLABORATION_STATES[current["status"]])}</div>'
        )
        if current.get('note'):
            controls.append(f'<p class="record-text">{escape(current["note"])}</p>')
    elif target in SALES_TARGETS and can_assign:
        controls.append('<p class="muted">Chưa có người phối hợp. Anh/chị có thể chọn nhân viên cho riêng bước này.</p>')
    if can_assign and people:
        assign_retry = retry and retry.get('action') == 'assign_collaborator'
        selected = retry.get('assignee') if assign_retry else current.get('username')
        choices = ''.join(
            f'<option value="{escape(username)}"{" selected" if username == selected else ""}>'
            f'{escape(name)}{" · " + escape(DEPARTMENTS[team]) if team in DEPARTMENTS else ""}</option>'
            for username, name, team in people
        )
        summary = 'Đổi người phối hợp' if current else 'Giao người phối hợp'
        controls.append(f"""<details class="plan-collaboration-control"{' open' if assign_retry else ''}>
<summary>{summary}</summary><form method="post" action="{PLAN_URL}/{plan['id']}">
{common}<input type="hidden" name="action" value="assign_collaborator">
<label>Nhân viên phối hợp<select name="assignee" data-plan-collaborator required>
<option value="">Chọn nhân viên</option>{choices}</select></label>
<button>{'Lưu người phối hợp' if current else 'Giao phối hợp'}</button></form></details>""")
    if can_report:
        report_retry = retry and retry.get('action') == 'report_collaboration'
        values = retry if report_retry else current
        state = values.get('status')
        options = ''.join(
            f'<option value="{key}"{" selected" if key == state else ""}>{label}</option>'
            for key, label in COLLABORATION_STATES.items() if key != 'assigned'
        )
        controls.append(f"""<details class="plan-collaboration-control" data-plan-collaboration-report{' open' if report_retry else ''}>
<summary>Cập nhật phối hợp</summary><form method="post" action="{PLAN_URL}/{plan['id']}">
{common}<input type="hidden" name="action" value="report_collaboration">
<label>Trạng thái phối hợp<select name="status">{options}</select></label>
{text_area('note', 'Ghi chú phối hợp (bắt buộc khi có vướng mắc)', values.get('note', ''), limit=2000, required=False)}
<button>Lưu phối hợp</button></form></details>""")
    if current.get('history'):
        entries = ''.join(
            f'<li><strong>{escape(COLLABORATION_STATES[action])} · {escape(name)}</strong>'
            f'<small>{discussion_time(timestamp)}</small><span class="record-text">{escape(note)}</span></li>'
            for action, name, note, timestamp in current['history']
        )
        controls.append(f'<details class="plan-collaboration-control"><summary>Lịch sử phối hợp</summary><ul>{entries}</ul></details>')
    return f'<div class="plan-collaboration">{"".join(controls)}</div>'


def coordination_panel(db, plan, role, csrf, coordination, *, delegated=(), draft=None,
                       collaboration=None, collaboration_target='', delivery_open=True):
    if not coordination:
        return ''
    identity = plan['id']
    history = {}
    for task, actor, note, timestamp in db.execute("""
        SELECT e.task_id,e.actor,e.note,e.created_at FROM workplace_events e
        JOIN production_coordination c ON c.task_id=e.task_id
        WHERE c.plan_id=? AND c.version=? AND e.action IN ('update','complete') ORDER BY e.id DESC
    """, (identity, plan['version'])):
        history.setdefault(task, []).append(
            f'<li><strong>{escape(actor)}</strong><small>{discussion_time(timestamp)}</small>'
            f'<span class="record-text">{escape(note)}</span></li>'
        )
    panels = []
    retrying = False
    for row in coordination:
        team = row['department']
        target = f'team-{team}'
        report = ''
        if may_report(plan, role, team, delegated):
            retry = draft and draft.get('action') == 'report' and draft.get('task') == str(row['task_id'])
            values = draft if retry else row
            retrying = retrying or retry
            choices = ''.join(
                f'<option value="{key}"{" selected" if values.get("result") == key else ""}>{RESULTS[key]}</option>'
                for key in ('ready', 'blocked')
            )
            report = f"""<details class="plan-team-reply"{' open' if retry else ''}><summary>Phản hồi của phòng</summary>
<form action="{PLAN_URL}/{identity}" method="post">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="report">
<input type="hidden" name="task" value="{row['task_id']}"><input type="hidden" name="revision" value="{row['revision']}">
<label>Trạng thái<select name="result">{choices}</select></label>
{text_area('note', 'Ghi chú, bắt buộc khi có vướng mắc', values.get('note', ''), required=False)}
{text_input('expected', 'Ngày dự kiến xử lý, bắt buộc khi có vướng mắc', values.get('expected', ''), kind='date', required=False)}
{schedule_hint(plan['delivery'], active=delivery_open)}
<button>Lưu phản hồi</button></form></details>"""
        actor = escape(row['actor'] or 'Chưa có người phản hồi')
        expected = f' · Dự kiến {plan_day(row["expected"])}' if row['expected'] else ''
        updates = ''.join(history.get(row['task_id'], []))
        timeline = f'<details><summary>Lịch sử phản hồi</summary><ul>{updates}</ul></details>' if updates else ''
        support = collaboration(target) if collaboration else ''
        panels.append(f"""<li id="{target}"><div class="plan-team-heading"><strong>{DEPARTMENTS[team]}</strong>
{plan_status(row['result'], RESULTS[row['result']])}</div><span>{TEAMS[team]}</span><small>{actor}{expected}</small>
<span class="record-text">{escape(row['note'])}</span>{report}{timeline}{support}</li>""")
    ready = sum(row['result'] == 'ready' for row in coordination)
    return detail_disclosure('plan-coordination', 'Phối hợp liên phòng',
                             f'<ul class="plan-team-list">{"".join(panels)}</ul>',
                             note=f'{ready}/{len(coordination)} phòng sẵn sàng',
                             opened=retrying or collaboration_target.startswith('team-'))


def roadmap_panel(plan, role, csrf, milestones, current, draft=None, *, delegated=(),
                  collaboration=None, collaboration_target=''):
    identity = plan['id']
    entries = {}
    editable = plan['version'] == plan['published_version'] or (
        role in PLAN_EDITORS and plan['version'] == plan['working_version'])
    editing = draft.get('milestone') if draft else None
    coordinating = collaboration_target.removeprefix('milestone-') if collaboration_target.startswith('milestone-') else ''
    for key, (label, team) in ROADMAP.items():
        item = milestones.get(key, {})
        displayed = dict(item)
        if key == 'manufacture':
            displayed['expected_start'] = displayed.get('expected_start') or plan['start']
            displayed['expected_end'] = displayed.get('expected_end') or plan['finish']
        if key == 'delivery':
            displayed['expected_end'] = displayed.get('expected_end') or plan['delivery']
        state = item.get('state', 'pending')
        planned, actual = roadmap_access(role, key, bool(plan['published_version']), delegated=delegated) if editable else (False, False)
        retry = draft if draft and draft.get('milestone') == key else None
        values = retry if retry is not None else displayed
        controls = ''
        for enabled, prefix, title in ((planned, 'expected', 'kế hoạch'), (actual, 'actual', 'thực tế')):
            if enabled:
                date_fields = ''.join(text_input(f'{prefix}_{suffix}', term, values.get(f'{prefix}_{suffix}', ''),
                                               kind='date', required=False)
                                    for suffix, term in (('start', 'Bắt đầu'), ('end', 'Kết thúc')))
                controls += f'<fieldset class="plan-date-fields"><legend>Ngày {title}</legend><div class="profile-fields">{date_fields}</div></fieldset>'
        if actual:
            choices = ''.join(f'<option value="{value}"{" selected" if value == values.get("state", state) else ""}>{text}</option>'
                              for value, text in ROADMAP_STATES.items())
            controls += (f'<label>Trạng thái<select name="state">{choices}</select></label>'
                         + text_area('note', 'Ghi chú hoặc vướng mắc', values.get('note', ''), limit=1000, required=False))
        upload = ''
        if key in DECLARATION and actual:
            upload = ' enctype="multipart/form-data"'
            controls += ('<label>Minh chứng (nếu có) · tối đa 10 MB<input type="file" name="attachment"></label>'
                         '<small>Ghi số hồ sơ và ngày thực tế. Nếu không áp dụng, chọn bỏ qua và ghi lý do.</small>')
        if planned and milestones.get('delivery', {}).get('state') not in ('done', 'skip'):
            controls += schedule_hint(plan['delivery'])
        form = f"""<details class="plan-milestone-editor"{" open" if retry else ""}><summary>Cập nhật công đoạn</summary>
<form method="post"{upload} action="{PLAN_URL}/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="milestone">
<input type="hidden" name="milestone" value="{key}"><input type="hidden" name="revision" value="{item.get('revision', 0)}">
{controls}<button>Lưu công đoạn</button></form></details>""" if controls else ''
        note = f'<p class="record-text">{escape(item["note"])}</p>' if item.get('note') else ''
        note += ''.join(f'<p><a href="{PLAN_URL}/{identity}/proof/{file_id}">{escape(name)}</a> · {escape(actor)}</p>'
                        for file_id, name, actor in item.get('files', ()))
        if key in DECLARATION and state not in ('done', 'skip') and item.get('expected_end') and item['expected_end'] < today():
            note += '<p class="alert">Quá hạn công bố · RA cần cập nhật tiến độ.</p>'
        highlight = ' is-current' if key == current else ''
        target = f'milestone-{key}'
        support = collaboration(target) if collaboration else ''
        opened = retry or key in (current, coordinating) or state == 'blocked'
        entries[key] = f"""<li id="{target}"><details class="plan-milestone{highlight}"{" open" if opened else ""}>
<summary><span>{label}</span>{plan_status(state, ROADMAP_STATES[state])}</summary>
<dl class="plan-milestone-facts">
<div><dt>Phụ trách</dt><dd>{escape(DEPARTMENTS[team])}</dd></div>
<div><dt>Kế hoạch</dt><dd>{day_range(displayed.get('expected_start'), displayed.get('expected_end'))}</dd></div>
<div><dt>Thực tế</dt><dd>{day_range(item.get('actual_start'), item.get('actual_end'))}</dd></div></dl>{note}
{f"<small>Cập nhật bởi {escape(item['actor'])}</small>" if item else ''}{form}{support}</details></li>"""
    done = sum(item['state'] == 'done' for item in milestones.values())
    blocked = sum(item['state'] == 'blocked' for item in milestones.values())
    phases = (
        ('Nghiên cứu và làm mẫu', ('research', 'sample_material', 'sales_confirm', 'sample_ready', 'sample_test')),
        ('Hồ sơ và thiết kế', ('ra_confirm', 'design_primary', 'design_secondary', *DECLARATION)),
        ('Vật tư và bao bì', ('raw_delivery', 'primary_delivery', 'secondary_delivery')),
        ('Sản xuất', ('manufacture', 'production_process')),
        ('Kiểm nghiệm và xuất xưởng', ('finished_test', 'release')),
        ('Giao hàng', ('delivery',)),
    )
    phase_cards = []
    for index, (title, keys) in enumerate(phases):
        states = [milestones.get(key, {}).get('state', 'pending') for key in keys]
        completed = states.count('done')
        problems = states.count('blocked')
        count = f'{completed}/{len(keys) - states.count("skip")} hoàn tất'
        if problems:
            count += f' · {problems} vướng'
        expanded = (editing in keys or coordinating in keys or current in keys or problems
                    or (not current and not editing and not coordinating and index == 0))
        phase_cards.append(f'<details class="plan-roadmap-stage"{" open" if expanded else ""}>'
                           f'<summary class="plan-stage-summary"><span>{title}</span><small class="plan-stage-count">{count}</small></summary>'
                           f'<ul class="plan-stage-milestones">{"".join(entries[key] for key in keys)}</ul></details>')
    issues = f' · {blocked} có vướng mắc' if blocked else ''
    return f"""<section class="panel plan-roadmap-panel" id="plan-roadmap" aria-labelledby="plan-roadmap-heading">
<div class="panel-heading"><h2 id="plan-roadmap-heading">Tiến độ công đoạn</h2><span>{done} hoàn tất{issues}</span></div>
<div class="plan-roadmap">{''.join(phase_cards)}</div></section>"""


def plan_lots(db, plan):
    if plan['version'] != plan['published_version']:
        return []
    return db.execute("""
        SELECT b.code,b.state,q.id,q.status
        FROM manufacturing_orders m JOIN manufacturing_lots b ON b.order_id=m.id
        LEFT JOIN quality_lots q ON q.order_id=m.id AND q.lot_code=b.code
        WHERE m.plan_id=? AND m.state='published'
        ORDER BY m.id,b.code
    """, (plan['id'],)).fetchall()


def lot_progress(lots, *, quality_access, shared, orders):
    if not lots:
        return detail_disclosure('plan-lots', 'Lô sản xuất', orders) if orders else ''
    finished = sum(state == 'finished' for _, state, _, _ in lots)
    released = sum(status == 'released' for _, _, _, status in lots)
    waiting = sum(status in ('testing', 'qa_pass') for _, _, _, status in lots)
    blocked = sum(status in LOT_EXCEPTIONS for _, _, _, status in lots)
    legacy = sum(identity is None for _, _, identity, _ in lots)
    counts = [f'{finished}/{len(lots)} lô đã sản xuất xong', f'{released}/{len(lots)} lô đã duyệt xuất xưởng']
    if waiting:
        counts.append(f'{waiting} lô chờ QC hoặc QA')
    if blocked:
        counts.append(f'{blocked} lô có vướng mắc chất lượng')
    if legacy:
        counts.append(f'{legacy} lô chưa theo dõi chất lượng trên ERP')
    details = []
    if not shared:
        for code, state, identity, status in lots:
            label = ('Đã duyệt xuất xưởng' if status == 'released' else QUALITY_STATES[status][0]) if identity else {
                'scheduled': 'Chờ sản xuất', 'running': 'Đang sản xuất', 'finished': 'Hoàn tất sản xuất',
            }[state]
            name = f'<a href="{QUALITY_URL}/{identity}">{escape(code)}</a>' if quality_access and identity else escape(code)
            details.append(f'<li>{name} · {label}</li>')
    listing = f'<ul class="plan-lot-list">{"".join(details)}</ul>' if details else ''
    issue = f' · {blocked} vướng' if blocked else ''
    return detail_disclosure('plan-lots', 'Lô sản xuất',
                             f'<h3>Tiến độ thực tế theo lô</h3><p>{" · ".join(counts)}</p>{listing}{orders}',
                             note=f'{released}/{len(lots)} đã duyệt xuất xưởng{issue}')


def plan_next_markup(title, *, detail='', due='', target='', action='', warning=False, note=''):
    deadline = f'<span>Hạn {plan_day(due)}</span>' if due else ''
    caption = 'Việc tiếp theo' if not warning else 'Việc tiếp theo · Có vướng mắc'
    excerpt = f'{note[:180].rstrip()}…' if len(note) > 180 else note
    extra = f'<small class="plan-next-note">{escape(excerpt)}</small>' if excerpt else ''
    link = f'<a class="button" href="{escape(target)}">{escape(action)}</a>' if target else ''
    return f"""<section class="plan-next-step{' is-warning' if warning else ''}" aria-labelledby="plan-next-title">
<div><h2 id="plan-next-title">{caption}</h2><strong>{escape(title)}</strong>
<div class="plan-next-meta"><span>{escape(detail)}</span>{deadline}</div>{extra}</div>{link}</section>"""


def plan_next_step(plan, role, actions, selected, coordination, lots, *, delegated, quality_access):
    if plan['version'] != plan['published_version']:
        if plan['version'] < plan['working_version']:
            return ''
        stage = plan['state']
        title, team, action = {
            'draft': ('Hoàn thiện và trình kế hoạch', 'Phòng lập kế hoạch', 'submit'),
            'returned': ('Bổ sung và trình lại kế hoạch', 'Phòng lập kế hoạch', 'submit'),
            'review': ('Duyệt kế hoạch sản xuất', 'Ban Tổng giám đốc', 'approve'),
            'approved': ('Phát hành kế hoạch cho các phòng', 'Phòng lập kế hoạch', 'publish'),
        }[stage]
        target = '#plan-actions' if action in actions else ''
        return plan_next_markup(title, detail=team, target=target, action='Mở phần xử lý', warning=stage == 'returned')

    team_issue = next((row for row in coordination if row['result'] == 'blocked'), None)
    lot_issue = next((lot for lot in lots if lot[3] in LOT_EXCEPTIONS), None)
    pending = [row for row in coordination if row['result'] == 'waiting']
    own = next((row for row in pending if may_report(plan, role, row['department'], delegated)), None)
    if selected and (selected[1]['state'] == 'blocked' or not (team_issue or lot_issue or own)):
        key, item = selected
        title, team = ROADMAP[key]
        warning = item['state'] == 'blocked'
        due = item['expected_end'] or item['expected_start']
        if not due and key in ('manufacture', 'delivery'):
            due = plan['finish' if key == 'manufacture' else 'delivery']
        return plan_next_markup(title, detail=DEPARTMENTS[team], due=due, target=f'#milestone-{key}',
                                action='Mở công đoạn', warning=warning, note=item['note'] if warning else '')
    if not team_issue and lot_issue:
        code, _, identity, status = lot_issue
        visible = role != 'company'
        direct = visible and quality_access
        return plan_next_markup(f'Lô {code}' if visible else 'Lô thành phẩm có vướng mắc',
                                detail=QUALITY_STATES[status][0], target=f'{QUALITY_URL}/{identity}' if direct else '#plan-lots',
                                action='Mở hồ sơ lô' if direct else 'Xem tiến độ lô', warning=True)
    next_team = team_issue or own or (pending[0] if pending else None)
    if next_team:
        team = next_team['department']
        can_reply = may_report(plan, role, team, delegated)
        warning = next_team['result'] == 'blocked'
        title = 'Xử lý vướng mắc của phòng' if warning else 'Xác nhận sẵn sàng'
        return plan_next_markup(title, detail=DEPARTMENTS[team], due=next_team['expected'] or plan['response_due'],
                                target=f'#team-{team}', action='Mở phản hồi' if can_reply else 'Xem phản hồi',
                                warning=warning, note=next_team['note'] if warning else '')
    return ''


def plan_detail(db, plan, role, csrf, actions, *, draft=None, delegated=(), can_handover=False,
                manufacturing_access=False, manufacturing_create=False, quality_access=False, order_scope=None,
                collaboration_rows=None, collaboration_people=(), collaboration_actor='', can_assign_collaboration=False):
    identity, version = plan['id'], plan['version']
    published_version = plan['published_version'] or 0
    if version < published_version:
        state, state_label = 'historical', 'Phiên bản đã được thay thế'
    elif version == published_version:
        state, state_label = 'published', STATES['published']
    else:
        state, state_label = plan['state'], STATES[plan['state']]
    collaboration_rows = collaboration_rows or {}
    collaboration_retry = draft and draft.get('action') in ('assign_collaborator', 'report_collaboration')
    collaboration_target = draft.get('target', '') if collaboration_retry else ''

    def render_collaboration(target):
        row = collaboration_rows.get(target)
        if role == 'company' and (not row or row['username'] != collaboration_actor):
            return ''
        return collaboration_block(plan, csrf, target, row, collaboration_people, collaboration_actor,
                                   can_assign=can_assign_collaboration,
                                   retry=draft if target == collaboration_target else None)

    metadata_values = json.loads(plan['details'])
    milestones = {row['milestone']: dict(row) for row in rows(db, 'SELECT * FROM production_roadmap WHERE plan_id=?', (identity,))}
    if role in (*PLAN_LEADS, 'ra') or 'ra' in delegated:
        for key, file_id, name, actor in db.execute(
                'SELECT milestone,id,name,actor FROM production_ra_files WHERE plan_id=? ORDER BY id DESC', (identity,)):
            milestones[key].setdefault('files', []).append((file_id, name, actor))
    selected = priority_milestone(milestones)
    current = selected[0] if selected and state == 'published' else None
    coordination = [dict(row) for row in coordination_rows(db, identity, version)]
    lots = plan_lots(db, plan)
    next_step = plan_next_step(plan, role, actions, selected, coordination, lots, delegated=delegated,
                              quality_access=quality_access)
    controls = []
    for action in actions:
        if action == 'submit' and 'save' in actions:
            continue
        fields = ''
        if action in ('save', 'revise'):
            editing = draft and (draft.get('action') == action or (action == 'save' and draft.get('action') == 'submit'))
            values = {**metadata_values, **dict(plan)}
            if editing and (draft.get('plan_form') == '1' or draft.get('action') in ('save', 'revise')):
                values.update({key: draft.get(key, '') for key in (
                    'source', 'customer_id', 'product', 'quantity', 'unit', 'lot', 'line',
                    'response_due', 'start', 'finish', 'delivery', 'note', 'company_view', *PLAN_METADATA,
                )})
            fields = plan_fields(db, values, open_schedule=(action == 'save' or bool(editing)))
            if action == 'save' and 'submit' in actions:
                controls.append(f"""<details{' open' if editing else ''}><summary>Chỉnh sửa và trình duyệt</summary>
<form action="{PLAN_URL}/{identity}" method="post">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{plan['revision']}">
<input type="hidden" name="plan_form" value="1">{fields}
<div class="filters"><button name="action" value="save">Lưu chỉnh sửa</button>
<button name="action" value="submit">Trình duyệt</button></div></form></details>""")
                continue
            if action == 'revise':
                fields += text_area('change_reason', 'Lý do đổi kế hoạch', draft.get('change_reason', '') if editing else '', limit=1000)
        elif action == 'return':
            fields = text_area('note', 'Lý do trả lại', limit=1000)
        label = ACTIONS[action]
        form = f"""<form action="{PLAN_URL}/{identity}" method="post">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="{action}">
<input type="hidden" name="revision" value="{plan['revision']}">{fields}<button>{label}</button></form>"""
        controls.append(f'<details{" open" if draft and draft.get("action") == action else ""}><summary>{label}</summary>{form}</details>'
                        if fields else form)
    history = ''.join(
        f'<li><strong>{ACTIONS[action]} · {escape(actor)}</strong><small>{discussion_time(timestamp)}</small>'
        f'<span class="record-text">{escape(note)}</span></li>'
        for action, actor, note, timestamp in db.execute("""
            SELECT action,actor,note,created_at FROM production_plan_events
            WHERE plan_id=? AND version=? ORDER BY id DESC
        """, (identity, version))
    )
    working = plan['working_version']
    visible_versions = list(range(1, (working if role in PLAN_LEADS else published_version) + 1))
    if role not in PLAN_LEADS and working > published_version and plan['state'] in REVIEW_FILTERS:
        visible_versions.append(working)
    version_links = ''.join(
        f'<a class="tag" href="{PLAN_URL}/{identity}?version={number}">V{number}'
        f'{" · Đang áp dụng" if number == published_version else ""}</a>'
        for number in visible_versions if number != version and role != 'company'
    )
    preview = ('<p>Các phòng có thể xem để chuẩn bị phối hợp và gửi phản hồi sau khi kế hoạch được phát hành.</p>'
               if role not in PLAN_LEADS and version > published_version else '')
    source = source_options(db).get(plan['source'], plan['source'] or 'Kế hoạch độc lập')
    customer = owner = handover = ''
    if plan['customer_id']:
        name = db.execute("""
            SELECT c.name, coalesce(nullif(u.full_name,''),c.owner,'') FROM customers c
            LEFT JOIN users u ON u.username=c.owner WHERE c.id=?
        """, (plan['customer_id'],)).fetchone()
        if name:
            customer = f'KH-{plan["customer_id"]:06d} · {name[0]}'
            owner = name[1]
            if can_handover:
                handover = f' <a href="{HANDOVER_URL}/{plan["customer_id"]}">Bàn giao</a>'
    if not customer:
        customer = metadata_values.get('customer_name', '')
    metadata = ''.join(f'<div><dt>{PLAN_METADATA[key]}</dt><dd>{escape(value)}</dd></div>'
                       for key, value in metadata_values.items() if key in PLAN_METADATA and value)
    orders = f'<a href="/records/manufacturing-orders?plan={identity}">Lệnh sản xuất liên quan</a>' if manufacturing_access else ''
    if manufacturing_create:
        orders += f'<a href="/records/manufacturing-orders/new?plan={identity}">Lập lệnh sản xuất</a>'
    orders = f'<div class="filters">{orders}</div>' if orders else ''
    note = f'<p class="record-text">{escape(plan["note"])}</p>' if plan['note'] else ''
    information = detail_disclosure('plan-info', 'Thông tin kế hoạch', f"""<dl class="profile-fields">
<div><dt>Nguồn</dt><dd>{escape(source)}</dd></div>
<div><dt>Kinh doanh phụ trách trên CRM</dt><dd>{escape(owner or 'Chưa phân công')}{handover}</dd></div>
<div><dt>Mã lô hoặc lệnh</dt><dd>{escape(plan['lot'] or '—')}</dd></div>
<div><dt>Lịch sản xuất</dt><dd>{day_range(plan['start'], plan['finish'])}</dd></div>
<div><dt>Hạn phản hồi</dt><dd>{plan_day(plan['response_due'])}</dd></div>
<div><dt>Người lập</dt><dd>{escape(plan['author'])}</dd></div>{metadata}</dl>
<p>Phạm vi xem khi phát hành: {'Toàn công ty' if plan['company_view'] else 'Các phòng liên quan'}</p>
{note}""")
    version_nav = f'<nav class="filters" aria-label="Phiên bản kế hoạch">{version_links}</nav>' if version_links else ''
    history_panel = detail_disclosure('plan-history', 'Lịch sử kế hoạch',
                                      f'{version_nav}<ul class="plan-history-list">{history}</ul>')
    lot_panel = lot_progress(lots, quality_access=quality_access, shared=role == 'company', orders=orders)
    delivery_open = milestones.get('delivery', {}).get('state') not in ('done', 'skip')
    teams_panel = coordination_panel(db, plan, role, csrf, coordination, delegated=delegated, draft=draft,
                                     collaboration=render_collaboration, collaboration_target=collaboration_target,
                                     delivery_open=delivery_open)
    nav = [('plan-roadmap', 'Công đoạn')]
    if lot_panel:
        nav.append(('plan-lots', 'Lô sản xuất'))
    if teams_panel:
        nav.append(('plan-coordination', 'Phối hợp'))
    nav.append(('plan-history', 'Lịch sử'))
    links = ''.join(f'<a href="#{target}">{label}</a>' for target, label in nav)
    delivery_warning = ''
    delivery = plan['delivery']
    published_on = db.execute("""SELECT date(max(created_at),'+7 hours') FROM production_plan_events
                                WHERE plan_id=? AND version=? AND action='publish'""", (identity, version)).fetchone()[0]
    current_day = today()
    checks = schedule_checks(plan, milestones, coordination, current_day, published_on)
    schedule = ''
    if checks:
        links_to_check = ''.join(f'<li><a href="#{item.target}"><strong>{escape(item.label)} →</strong></a>'
                                 f'<span>{escape(item.detail)}</span></li>' for item in checks)
        label = ('Mốc giao đã qua' if state == 'published' and delivery and delivery < current_day
                 else 'Có nguy cơ trễ giao' if any(item.exceeds_delivery for item in checks)
                 else 'Cần rà lịch')
        delivery_warning = f'<small class="plan-delivery-warning">{label}</small>'
        schedule = detail_disclosure('plan-schedule', 'Rà lại lịch kế hoạch', f'<ul>{links_to_check}</ul>',
                                     note=f'{len(checks)} điểm cần kiểm tra', opened=True)
    timeline = roadmap_panel(plan, role, csrf, milestones, current,
                             draft if draft and draft.get('action') == 'milestone' else None, delegated=delegated,
                             collaboration=render_collaboration, collaboration_target=collaboration_target)
    handling = (f'<section class="panel plan-detail-actions" id="plan-actions"><h2>Xử lý kế hoạch</h2>'
                f'<div class="plan-action-forms">{"".join(controls)}</div></section>') if controls else ''
    if role != 'company' and state not in ('historical','returned'):
        from factory_controls import plan_risks
        conflicts = plan_risks(db,plan)
        if conflicts:
            handling = '<aside class="panel alert"><strong>Kiểm tra lịch dây chuyền</strong><p>' + escape(' · '.join(conflicts)) + '</p></aside>' + handling
    historical_note = ('<p class="subtle">Các công đoạn bên dưới phản ánh tiến độ chung của kế hoạch.</p>'
                       if state == 'historical' else '')
    return f"""<div class="plan-detail">
<a class="back-link plan-detail-back" href="{PLAN_URL}">← Kế hoạch sản xuất</a>
<header class="plan-detail-header">
<div class="plan-detail-heading"><div><p class="plan-detail-code">KHSX-{identity:06d} <span aria-hidden="true">·</span> Phiên bản {version}</p>
<h1>{escape(plan['product'])}</h1></div>{plan_status(state, state_label)}</div>
<dl class="plan-detail-facts">
<div><dt>Khách hàng</dt><dd>{escape(customer or 'Chưa gắn khách hàng')}</dd></div>
<div><dt>Số lượng</dt><dd>{plan['quantity']:,} {escape(plan['unit'])}</dd></div>
<div><dt>Ngày giao dự kiến</dt><dd>{plan_day(delivery)}{delivery_warning}</dd></div>
<div><dt>Dây chuyền</dt><dd>{escape(plan['line'] or '—')}</dd></div>
</dl></header>
{so_plan_views.sale_links(db, order_scope, plan) if role!='company' else ''}
{preview}{schedule}{next_step}<nav class="plan-detail-nav" aria-label="Nội dung kế hoạch">{links}</nav>
<div class="plan-detail-layout">
<div class="plan-detail-main">{handling}{historical_note}{timeline}</div>
<aside class="plan-detail-aside" aria-label="Chi tiết bổ sung">{lot_panel}{teams_panel}{information}{history_panel}</aside>
</div></div><script defer src="/production-tracking.js"></script>"""
