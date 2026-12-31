from datetime import date, datetime, timedelta
from html import escape

import quality_incidents
import deliveries
from auth import DEPARTMENTS, user_departments
from design_requests import DESIGN_URL, PENDING_NOTICE, VISIBLE as DESIGN_VISIBLE, design_scope
from document_submissions import attention as document_attention
from home_chrome import home_icon
from leave_requests import PENDING_APPROVAL, review_scope
from manufacturing_orders import manufacturing_queue, scope_for as manufacturing_scope
from meetings import pending_meetings
from personal_plans import PATH as PERSONAL_PLAN_URL
from procurement_requests import (
    KINDS as PROCUREMENT_KINDS, URL as PROCUREMENT_URL, allowed_actions, can_record_direct_payment, reviewer_roles,
)
from production_collaboration import sales_followups
from production_plans import ROADMAP, TEAMS, plan_actions, plan_delegated_teams, plan_role
from quotations import ACTIONS as QUOTE_ACTIONS, quote_actions, quote_role, quote_rows
from quality import queue as quality_queue, scope_for as quality_scope
from research_intakes import intake_queue
from salary_advances import ADVANCE_URL, QUEUE as ADVANCE_QUEUE, advance_scope
from supplier_payments import REVIEW_STATES as PAYMENT_REVIEWS, URL as PAYMENT_URL, payment_queue, payment_scope
import sop_training
from legal_documents import legal_access
from training import pending_training, scope_for as training_scope
from work_actions import DecisionAction
from workplace import ACTIVE_TASK_STATES, can_move, pending_responses, task_list


PIPELINE = {
    'Nghiên cứu và làm mẫu': ('research', 'sample_material', 'sales_confirm', 'sample_ready'),
    'Hồ sơ và nhãn': ('ra_confirm', 'design_primary', 'design_secondary', 'ra_submit', 'ra_follow', 'ra_result'),
    'Chuẩn bị vật tư': ('raw_delivery', 'primary_delivery', 'secondary_delivery'),
    'Sản xuất': ('manufacture', 'production_process'),
    'Kiểm nghiệm': ('sample_test', 'finished_test'),
    'Duyệt xuất xưởng': ('release',),
    'Giao hàng': ('delivery',),
}

HOME_STAGES = (
    ('Nghiên cứu và hồ sơ', 'flask', PIPELINE['Nghiên cứu và làm mẫu'] + PIPELINE['Hồ sơ và nhãn']),
    ('Chuẩn bị vật tư', 'box', PIPELINE['Chuẩn bị vật tư']),
    ('Sản xuất', 'factory', PIPELINE['Sản xuất']),
    ('Kiểm nghiệm và xuất xưởng', 'shield', PIPELINE['Kiểm nghiệm'] + PIPELINE['Duyệt xuất xưởng']),
    ('Giao hàng', 'truck', PIPELINE['Giao hàng']),
)

PROCUREMENT_QUEUE_LABELS = {
    'returned': 'Bổ sung đề xuất', 'planning': 'Xem xét đề xuất', 'finance': 'Kiểm tra chi phí',
    'executive': 'Duyệt cuối', 'approved': 'Bắt đầu thực hiện', 'execution': 'Gửi nghiệm thu',
    'acceptance': 'Xác nhận nghiệm thu', 'settlement': 'Chốt chi phí',
    'direct_review': 'Duyệt khoản chi trực tiếp', 'payment': 'Xử lý khoản chờ chi',
}
QUOTE_QUEUE_ACTIONS = ('approve_final', 'release_hold', 'finance_approve', 'approve', 'receive', 'return', 'reply', 'submit_final', 'sent', 'request_pdf', 'assign')
QUOTE_DECISIONS = {'approve_final', 'release_hold', 'finance_approve', 'approve'}
ADVANCE_QUEUE_LABELS = {
    'finance': 'Kiểm tra đề xuất ứng lương', 'ceo': 'Duyệt đề xuất ứng lương',
    'returned': 'Bổ sung đề xuất ứng lương', 'approved': 'Xác nhận chi ứng lương',
}
PAYMENT_QUEUE_LABELS = {'edit_review': 'Duyệt sửa', 'void_review': 'Duyệt xóa',
                        'hr': 'Kiểm tra', 'ceo': 'Duyệt chi', 'approved': 'Xác nhận đã chi', 'returned': 'Bổ sung'}
DESIGN_QUEUE_LABELS = {'doing': 'Gửi phiên bản thiết kế', 'changes': 'Chỉnh sửa thiết kế', 'approved': 'Bàn giao thiết kế'}


def published_plan_url(identity, published, working):
    url = f'/production-plans/{identity}'
    return f'{url}?version={published}' if published != working else url


def active_milestones(db):
    return db.execute("""
        SELECT p.id,v.product,r.milestone,r.expected_end,v.number,p.version
        FROM production_plans p
        JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        JOIN production_roadmap r ON r.plan_id=p.id
        WHERE r.state NOT IN ('done','skip')
        ORDER BY r.expected_end='',r.expected_end,p.id DESC
    """).fetchall()


def milestones_for(active, keys):
    return [
        (f'{published_plan_url(identity, published, working)}#milestone-{key}', product, ROADMAP[key][0], end)
        for identity, product, key, end, published, working in active if key in keys
    ]


def production_pipeline(db, role, *, can_create=False):
    if not role:
        return ''
    active = active_milestones(db)
    stages = []
    for label, milestones in PIPELINE.items():
        entries = milestones_for(active, milestones)
        stages.append(f'<details class="pipeline-stage"><summary>{label} <strong>{len(entries)}</strong></summary>'
                      f'{action_rows(entries, "Chưa có mốc đang mở.")}</details>')
    create = '<a href="/production-plans/new">Lập kế hoạch sản xuất</a>' if can_create else ''
    return ('<section class="panel pipeline-panel"><div class="panel-heading"><div><h2>Tiến độ liên phòng</h2>'
            '<p>Mốc chưa hoàn tất trong kế hoạch đã phát hành.</p></div><div class="pipeline-links">'
            f'<a href="/production-plans">Theo dõi tiến độ sản xuất</a>{create}</div></div>'
            f'<div class="pipeline-grid">{"".join(stages)}</div></section>')


def home_pipeline(db, role, *, can_create=False):
    if not role:
        return ''
    active = active_milestones(db)
    stages = []
    for label, icon, keys in HOME_STAGES:
        entries = milestones_for(active, keys)
        stages.append(f'<details class="home-flow-step"><summary>{home_icon(icon)}<strong>{label}</strong>'
                      f'<small>{len(entries)} mốc đang mở</small></summary>'
                      f'{action_rows(entries[:4], "Chưa có mốc đang mở.")}</details>')
    plans = len({item[0] for item in active if item[2] in ROADMAP})
    create = '<a href="/production-plans/new">Lập kế hoạch sản xuất</a>' if can_create else ''
    return f"""<section class="home-panel home-pipeline">
<div class="home-section-heading"><h2>{home_icon('layers')}Tiến độ liên phòng</h2>
<a href="/production-plans">Xem kế hoạch{home_icon('arrow-right', 'home-arrow')}</a></div>
<div class="home-flow">{"".join(stages)}</div>
<a href="/production-plans" class="home-flow-mobile home-row">{home_icon('factory')}
<span class="home-row-copy"><strong>{plans} kế hoạch có mốc đang mở</strong>
<small>Từ nghiên cứu đến giao hàng</small></span>{home_icon('arrow-right', 'home-arrow')}</a>
{'<div class="home-panel-links">' + create + '</div>' if create else ''}
</section>"""


def personal_actions(db, user, allowed):
    actor, account_role, *_ = user
    teams = user_departments(user)
    scope = None if account_role == 'admin' else teams
    tasks = {}
    collaboration = []
    if 'tasks' in allowed and (scope is None or teams):
        participants = {task: (role, acknowledged, progress) for task, role, acknowledged, progress in db.execute(
            'SELECT task_id,role,acknowledged,progress FROM workplace_task_participants WHERE username=?', (actor,)
        )}
        for task in task_list(db, scope, assignee=actor):
            identity, title, _, origin, _, due, state, *_ = task
            role, acknowledged, progress = participants.get(identity, ('', 0, 0))
            if can_move(task, actor, scope, role=role):
                tasks[identity] = task
            elif role == 'collaborator' and state in ACTIVE_TASK_STATES and (not acknowledged or progress < 100):
                label = 'Xác nhận phối hợp' if not acknowledged else 'Cập nhật phần việc phối hợp'
                collaboration.append((f'/workplace/{identity}', title, f'{label} · Giao bởi {DEPARTMENTS[origin]}', due))

    entries = collaboration
    if quote_role(user, allowed):
        for quote in quote_rows(db):
            available = quote_actions(quote, user)
            action = next((action for action in QUOTE_QUEUE_ACTIONS if action in available), '')
            if action and (action in QUOTE_DECISIONS or quote['id'] in tasks):
                label = 'Kiểm tra báo giá KT–NS' if action == 'finance_approve' else QUOTE_ACTIONS[action]
                if action == 'approve_final' and quote['signature_required']:
                    label = 'Duyệt PDF báo giá' if quote['costed'] else 'Duyệt nội dung hoặc ký báo giá'
                if action == 'request_pdf':
                    label = 'Đã duyệt nội dung · Cần bản gửi khách'
                item = (f'/quotations/{quote["id"]}', quote['product'], label, quote['due'])
                entries.append(DecisionAction(*item) if action in QUOTE_DECISIONS else item)
    role = plan_role(user, allowed)
    for state, action, label in (
        ('review', 'approve', 'Duyệt kế hoạch sản xuất'),
        ('approved', 'publish', 'Phát hành kế hoạch sản xuất'),
        ('returned', 'submit', 'Bổ sung kế hoạch sản xuất'),
    ):
        if action in plan_actions(state, role):
            entries.extend(
                DecisionAction(f'/production-plans/{identity}', product, label, due) if action == 'approve'
                else (f'/production-plans/{identity}', product, label, due)
                for identity, product, due in db.execute("""
                    SELECT p.id,v.product,v.start FROM production_plans p
                    JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.version
                    WHERE p.state=? AND (p.state<>'returned' OR p.author=?)
                """, (state, actor))
            )
    if role:
        entries.extend(production_coordination_actions(db, user, role))
    if 'plan-tracker' in allowed:
        listed = {entry[0] for entry in entries}
        entries.extend(item for item in sales_followups(db, user) if item[0] not in listed)
    leave_stage, leave_department = review_scope(user)
    if leave_stage or leave_department:
        entries.extend(
            DecisionAction(f'/leave#leave-{identity}', name, 'Duyệt đơn nghỉ phép', start)
            for identity, name, start in db.execute(
                "SELECT r.id,COALESCE(NULLIF(u.full_name,''), r.applicant),r.start_date " + PENDING_APPROVAL,
                dict(actor=actor, approval=leave_stage, department=leave_department),
            )
        )
    if tasks:
        specialized = {identity for identity, in db.execute(
            'SELECT id FROM quotations UNION ALL SELECT task_id FROM production_coordination'
        )}
        responses = pending_responses(db, tasks.values())
        for identity, title, _, origin, _, due, state, *_ in tasks.values():
            if identity in specialized:
                continue
            label = 'Tiếp nhận công việc' if state == 'waiting' else 'Cập nhật tiến độ công việc'
            if identity in responses:
                label = f'Hạn phản hồi lần đầu · Hạn xử lý {"/".join(reversed(due.split("-")))}'
            entries.append((f'/workplace/{identity}', title, f'{label} · Giao bởi {DEPARTMENTS[origin]}',
                            responses.get(identity, due)))
    entries.extend(procurement_actions(db, user))
    entries.extend(intake_queue(db, user, allowed))
    entries.extend(manufacturing_queue(db, manufacturing_scope(user, allowed)))
    entries.extend(quality_queue(db, quality_scope(user, allowed)))
    if 'delivery-approval' in allowed:
        entries.extend(deliveries.queue(db, deliveries.scope_for(user, allowed)))
    for incident in quality_incidents.attention(db, user):
        state = incident['state']
        item = (f'{quality_incidents.URL}/{incident["id"]}',
                f'{quality_incidents.KINDS[incident["kind"]]} · {quality_incidents.code(incident["id"])}',
                quality_incidents.STATES[state], incident['due'] if state in ('assignment', 'processing') else '')
        entries.append(DecisionAction(*item) if state in ('qa_review', 'final_review') else item)
    entries.extend(pending_training(db, training_scope(user)))
    entries.extend((f'/records/legal-documents/{doc}#phien-ban-{key}', f'{title} · V{version}',
                    'Đánh giá nhu cầu đào tạo SOP', '')
                   for doc, key, title, version in sop_training.awaiting_review(db, legal_access(user, allowed)))
    entries.extend((f'/records/legal-documents/{doc}#phien-ban-{key}', f'{title} · V{version}',
                    'Đọc và xác nhận SOP', due)
                   for doc, key, title, version, due in sop_training.assigned(db, actor))
    entries.extend(pending_meetings(db, actor))
    entries.extend(advance_actions(db, user, allowed))
    for row in payment_queue(db, payment_scope(user, allowed)):
        item = (f'{PAYMENT_URL}/{row["id"]}', row['supplier_name'],
                f'Thanh toán NCC · {PAYMENT_QUEUE_LABELS[row["state"]]}', row['due'])
        entries.append(DecisionAction(*item) if row['state'] in PAYMENT_REVIEWS else item)
    entries.extend(design_actions(db, user, allowed))
    entries.extend(
        (f'{PERSONAL_PLAN_URL}#personal-plan-{identity}', title, 'Phản hồi lời mời kế hoạch cá nhân', due)
        for identity, title, due in db.execute("""
            SELECT p.id,p.title,p.due FROM personal_plan_invites i JOIN personal_plans p ON p.id=i.plan
            WHERE i.username=? AND i.response='pending' AND p.status='active'
        """, (actor,))
    )
    entries.extend(document_attention(db, user))
    return sorted(entries, key=lambda item: (item[3] or '9999-12-31', item[1].casefold(), item[0]))


def production_coordination_actions(db, user, role):
    team = 'planning' if role == 'planning_lead' else role
    teams = set(plan_delegated_teams(user))
    if team in TEAMS:
        teams.add(team)
    if not teams:
        return
    for identity, version, product, department, response, expected, due in db.execute("""
        SELECT p.id,v.number,v.product,c.department,c.result,c.expected,v.response_due
        FROM production_plans p
        JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        JOIN production_coordination c ON c.plan_id=p.id AND c.version=v.number
        JOIN workplace_tasks t ON t.id=c.task_id
        WHERE c.result IN ('waiting','blocked')
          AND (c.department<>'sales' OR c.result<>'waiting' OR t.owner='' OR t.owner=?)
    """, (user[0],)):
        if department in teams:
            label = 'Cập nhật vướng mắc' if response == 'blocked' else 'Phản hồi kế hoạch sản xuất'
            yield (f'/production-plans/{identity}?version={version}#team-{department}', product,
                   f'{label} · {DEPARTMENTS[department]}', expected or due)


def procurement_actions(db, user):
    for identity, title, kind, due, state, author, department in db.execute("""
        SELECT id,title,kind,due,state,author,department FROM procurement_requests
        WHERE state NOT IN ('draft','closed','rejected') AND (author=? OR ?)
    """, (user[0], bool(reviewer_roles(user)))):
        if state == 'payment' and not can_record_direct_payment(user):
            continue
        if allowed_actions(user, {'state': state, 'author': author}):
            item = (f'{PROCUREMENT_URL}/{identity}', title, f'{PROCUREMENT_QUEUE_LABELS[state]} · {PROCUREMENT_KINDS[kind]} · {DEPARTMENTS.get(department, department)}', due)
            yield DecisionAction(*item) if state in ('planning', 'finance', 'executive', 'acceptance', 'direct_review') else item


def advance_actions(db, user, allowed):
    for identity, state, wanted in db.execute("""
        SELECT a.id,a.state,a.wanted FROM salary_advances a WHERE (a.applicant=:actor AND a.state='returned') OR
    """ + ADVANCE_QUEUE, advance_scope(user, allowed)):
        item = (f'{ADVANCE_URL}#advance-{identity}', f'Đề xuất ứng lương #{identity}', ADVANCE_QUEUE_LABELS[state], wanted)
        yield DecisionAction(*item) if state in ('finance', 'ceo') else item


def design_actions(db, user, allowed):
    scope = design_scope(user, allowed)
    waiting = 'SELECT d.id,d.title,d.version,d.due ' + PENDING_NOTICE + ' AND ' + DESIGN_VISIBLE
    for identity, title, version, due in db.execute(waiting, scope):
        yield DecisionAction(f'{DESIGN_URL}/{identity}', title, f'Duyệt thiết kế V{version}', due)
    if scope['design']:
        for identity, title, state, due in db.execute("""
            SELECT id,title,state,due FROM design_requests WHERE owner=? AND state IN ('doing','changes','approved')
        """, (scope['actor'],)):
            yield f'{DESIGN_URL}/{identity}', title, DESIGN_QUEUE_LABELS[state], due


def production_risks(db, role, current):
    if not role:
        return []
    cutoff = (date.fromisoformat(current) + timedelta(days=6)).isoformat()
    risks = []
    for identity, product, delivery, key, state, end, actor, published, working in db.execute("""
        SELECT p.id,v.product,v.delivery,r.milestone,r.state,r.expected_end,r.actor,v.number,p.version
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
        risks.append((f'{published_plan_url(identity, published, working)}#milestone-{key}', product, detail, end or delivery))
    for identity, product, delivery, team, actor, due, result, published, working in db.execute("""
        SELECT p.id,v.product,v.delivery,c.department,c.actor,v.response_due,c.result,v.number,p.version
        FROM production_plans p
        JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        JOIN production_coordination c ON c.plan_id=p.id AND c.version=v.number
        WHERE c.result='blocked' OR (c.result='waiting' AND v.response_due <> '' AND v.response_due < ?)
    """, (current,)):
        detail = ' · '.join(part for part in (
            'Có vướng mắc phối hợp' if result == 'blocked' else 'Quá hạn phản hồi',
            DEPARTMENTS.get(team, team), actor, f'Giao {delivery}' if delivery else '',
        ) if part)
        risks.append((f'{published_plan_url(identity, published, working)}#team-{team}', product, detail, due or delivery))
    return sorted(risks, key=lambda item: (item[3] or '9999-12-31', item[0]))


def deadline_text(value):
    if not value:
        return 'Chưa có hạn'
    try:
        if 'T' in value:
            return datetime.fromisoformat(value).strftime('%H:%M · %d/%m/%Y')
        return date.fromisoformat(value).strftime('%d/%m/%Y')
    except ValueError:
        return value


def action_rows(entries, empty):
    if not entries:
        return f'<p class="operations-empty">{empty}</p>'
    rows = ''.join(
        f'<li><a class="priority-item" href="{escape(path)}"><span><strong>{escape(title)}</strong>'
        f'<small>{escape(detail)}</small></span><span class="priority-deadline">'
        f'<small>{escape(deadline_text(due))}</small></span></a></li>'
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
