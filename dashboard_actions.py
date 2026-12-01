from datetime import date, timedelta
from html import escape

from auth import DEPARTMENTS, user_departments
from leave_requests import review_scope
from production_plans import ROADMAP, plan_actions, plan_role
from quotations import quote_actions, quote_role, quote_rows
from workplace import task_list


PIPELINE = {
    'Nghiên cứu và làm mẫu': ('research', 'sample_material', 'sales_confirm', 'sample_ready'),
    'Hồ sơ và nhãn': ('ra_confirm', 'design_primary', 'design_secondary'),
    'Chuẩn bị vật tư': ('raw_delivery', 'primary_delivery', 'secondary_delivery'),
    'Sản xuất': ('manufacture', 'production_process'),
    'Kiểm nghiệm': ('sample_test', 'finished_test'),
    'Duyệt xuất xưởng': ('release',),
    'Giao hàng': ('delivery',),
}


def production_pipeline(db, role, *, can_create=False):
    if not role:
        return ''
    active = db.execute("""
        SELECT p.id,v.product,r.milestone,r.expected_end
        FROM production_plans p
        JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        JOIN production_roadmap r ON r.plan_id=p.id
        WHERE r.state NOT IN ('done','skip')
        ORDER BY r.expected_end='',r.expected_end,p.id DESC
    """).fetchall()
    stages = []
    for label, milestones in PIPELINE.items():
        entries = [
            (f'/production-plans/{identity}#milestone-{key}', product, ROADMAP[key][0], end)
            for identity, product, key, end in active if key in milestones
        ]
        stages.append(f'<details class="pipeline-stage"><summary>{label} <strong>{len(entries)}</strong></summary>'
                      f'{action_rows(entries, "Chưa có mốc đang mở.")}</details>')
    create = '<a href="/production-plans/new">Lập kế hoạch sản xuất</a>' if can_create else ''
    return ('<section class="panel pipeline-panel"><div class="panel-heading"><div><h2>Tiến độ liên phòng</h2>'
            '<p>Mốc chưa hoàn tất trong kế hoạch đã phát hành.</p></div><div class="pipeline-links">'
            f'<a href="/production-plans">Theo dõi tiến độ sản xuất</a>{create}</div></div>'
            f'<div class="pipeline-grid">{"".join(stages)}</div></section>')


def personal_actions(db, user, allowed):
    actor, account_role, _, _, department, _ = user
    entries = []
    if quote_role(user, allowed):
        for quote in quote_rows(db):
            actions = quote_actions(quote, user)
            if 'approve_final' in actions or 'approve' in actions:
                label = 'Duyệt cuối báo giá' if 'approve_final' in actions else 'Duyệt báo giá'
                entries.append((f'/quotations/{quote["id"]}', quote['product'], label, quote['due']))
    role = plan_role(user, allowed)
    if 'approve' in plan_actions('review', role):
        entries.extend(
            (f'/production-plans/{identity}', product, 'Duyệt kế hoạch sản xuất', due)
            for identity, product, due in db.execute("""
                SELECT p.id,v.product,v.start FROM production_plans p
                JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.version
                WHERE p.state='review'
            """)
        )
    leave_stage, leave_department = review_scope(user)
    if leave_stage or leave_department:
        entries.extend(
            (f'/leave#leave-{identity}', name, 'Duyệt đơn nghỉ phép', start)
            for identity, name, start in db.execute("""
                SELECT r.id, COALESCE(NULLIF(u.full_name,''), r.applicant), r.start_date
                FROM leave_requests r JOIN users u ON u.username=r.applicant
                WHERE r.applicant <> ? AND (r.stage=? OR (r.stage='department' AND r.department=? AND ? <> ''))
            """, (actor, leave_stage, leave_department, leave_department))
        )
    teams = user_departments(user)
    if 'tasks' in allowed and (account_role == 'admin' or teams):
        scope = None if account_role == 'admin' else teams
        quote_ids = {int(path.rsplit('/', 1)[-1]) for path, *_ in entries if path.startswith('/quotations/')}
        entries.extend(
            (f'/workplace/{identity}', title, 'Công việc cần xử lý', due)
            for identity, title, _, _, team, due, status, _, owner, _ in task_list(db, scope, assignee=actor)
            if status != 'complete' and identity not in quote_ids and (owner == actor or team in teams)
        )
    return sorted(entries, key=lambda item: (item[3] or '9999-12-31', item[1].casefold(), item[0]))


def production_risks(db, role, current):
    if not role:
        return []
    cutoff = (date.fromisoformat(current) + timedelta(days=6)).isoformat()
    risks = []
    for identity, product, delivery, key, state, end, actor in db.execute("""
        SELECT p.id,v.product,v.delivery,r.milestone,r.state,r.expected_end,r.actor
        FROM production_plans p
        JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        JOIN production_roadmap r ON r.plan_id=p.id
        WHERE r.state NOT IN ('done','skip') AND (
            r.state='blocked' OR (r.expected_end <> '' AND r.expected_end < ?)
            OR (v.delivery <> '' AND v.delivery <= ?)
        )
    """, (current, cutoff)):
        if key not in ROADMAP:
            continue
        milestone, team = ROADMAP[key]
        reason = 'Có vướng mắc' if state == 'blocked' else 'Quá hạn mốc' if end and end < current else 'Đến hạn giao · Mốc chưa hoàn tất'
        detail = ' · '.join(part for part in (
            reason, milestone, DEPARTMENTS[team], actor, f'Giao {delivery}' if delivery else '',
        ) if part)
        risks.append((f'/production-plans/{identity}#milestone-{key}', product, detail, end or delivery))
    for identity, product, delivery, team, actor, due, result in db.execute("""
        SELECT p.id,v.product,v.delivery,c.department,c.actor,v.response_due,c.result
        FROM production_plans p
        JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        JOIN production_coordination c ON c.plan_id=p.id AND c.version=v.number
        WHERE c.result='blocked' OR (c.result='waiting' AND v.response_due <> '' AND v.response_due < ?)
    """, (current,)):
        detail = ' · '.join(part for part in (
            'Có vướng mắc phối hợp' if result == 'blocked' else 'Quá hạn phản hồi',
            DEPARTMENTS.get(team, team), actor, f'Giao {delivery}' if delivery else '',
        ) if part)
        risks.append((f'/production-plans/{identity}#team-{team}', product, detail, due or delivery))
    return sorted(risks, key=lambda item: (item[3] or '9999-12-31', item[0]))


def action_rows(entries, empty):
    if not entries:
        return f'<p class="operations-empty">{empty}</p>'
    rows = ''.join(
        f'<li><a class="priority-item" href="{escape(path)}"><span><strong>{escape(title)}</strong>'
        f'<small>{escape(detail)}</small></span><span class="priority-deadline">'
        f'<small>{escape(due or "Chưa có hạn")}</small></span></a></li>'
        for path, title, detail, due in entries
    )
    return f'<ul class="dashboard-priority">{rows}</ul>'


def action_panel(identity, title, entries, empty):
    more = (
        f'<details class="decision-more"><summary>Xem thêm {len(entries) - 5} mục</summary>'
        f'{action_rows(entries[5:], empty)}</details>' if len(entries) > 5 else ''
    )
    return (f'<section class="panel decision-panel" id="{identity}"><div class="panel-heading">'
            f'<h2>{title}</h2><span class="decision-count">{len(entries)}</span></div>'
            f'{action_rows(entries[:5], empty)}{more}</section>')
