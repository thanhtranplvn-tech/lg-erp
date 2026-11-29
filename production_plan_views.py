from html import escape

from auth import DEPARTMENTS
from production_plans import ACTIONS, RESULTS, STATES, TEAMS, coordination_rows, rows, source_options
from quotation_views import text_area, text_input


PLAN_URL = '/production-plans'
LEADS = ('production', 'management', 'admin')


def plan_fields(db, values):
    options = ''.join(
        f'<option value="{key}"{" selected" if key == values.get("source") else ""}>{escape(label)}</option>'
        for key, label in source_options(db).items()
    )
    inputs = (
        ('product', 'Sản phẩm', 'text', 150), ('quantity', 'Số lượng', 'number', 9),
        ('unit', 'Đơn vị tính', 'text', 40), ('lot', 'Mã lô hoặc lệnh sản xuất', 'text', 100),
        ('line', 'Dây chuyền', 'text', 100), ('response_due', 'Hạn các phòng xác nhận', 'date', 10),
        ('start', 'Ngày bắt đầu', 'date', 10), ('finish', 'Ngày kết thúc', 'date', 10),
        ('delivery', 'Ngày giao dự kiến', 'date', 10),
    )
    controls = ''.join(text_input(key, label, str(values.get(key, '')), kind=kind, limit=limit)
                       for key, label, kind, limit in inputs)
    return (f'<label>Nguồn kế hoạch<select name="source"><option value="">Kế hoạch độc lập</option>{options}</select></label>'
            f'<div class="profile-fields">{controls}</div>'
            + text_area('note', 'Ghi chú phối hợp', values.get('note', ''), required=False))


def plan_form(db, csrf, values):
    return f"""<h1>Lập kế hoạch sản xuất</h1><section>
<form action="{PLAN_URL}/new" method="post"><input type="hidden" name="csrf" value="{csrf}">
{plan_fields(db, values)}<button>Lưu bản nháp</button></form></section>"""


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


def plan_index(db, role):
    new = (f'<a class="back-link" href="{PLAN_URL}/new">Lập kế hoạch sản xuất</a>'
           if role in ('production', 'admin') else '')
    return f'<h1>Kế hoạch sản xuất liên phòng</h1>{new}<section>{plan_list(db, role)}</section>'


def coordination_panel(db, plan, role, csrf):
    identity = plan['id']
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
            fields = plan_fields(db, dict(plan))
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
    return f"""<a class="back-link" href="{PLAN_URL}">← Kế hoạch sản xuất</a>
<h1>KHSX-{identity:06d} · {escape(plan['product'])}</h1>
<section><h2>Phiên bản {version} · {state}</h2><div class="filters">{version_links}</div>
<dl class="profile-fields">
<div><dt>Nguồn</dt><dd>{escape(source)}</dd></div>
<div><dt>Số lượng</dt><dd>{plan['quantity']:,} {escape(plan['unit'])}</dd></div>
<div><dt>Mã lô hoặc lệnh</dt><dd>{escape(plan['lot'])}</dd></div>
<div><dt>Dây chuyền</dt><dd>{escape(plan['line'])}</dd></div>
<div><dt>Lịch sản xuất</dt><dd>{plan['start']} → {plan['finish']}</dd></div>
<div><dt>Ngày giao dự kiến</dt><dd>{plan['delivery']}</dd></div>
<div><dt>Hạn phản hồi</dt><dd>{plan['response_due']}</dd></div>
<div><dt>Người lập</dt><dd>{escape(plan['author'])}</dd></div></dl>
<p class="record-text">{escape(plan['note'])}</p></section>
{f'<section class="panel"><h2>Xử lý kế hoạch</h2>{"".join(controls)}</section>' if controls else ''}
{coordination_panel(db, plan, role, csrf)}
<section class="panel"><h2>Lịch sử kế hoạch</h2><ul>{history}</ul></section>"""
