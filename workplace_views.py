from html import escape

from auth import DEPARTMENTS
from community_chat import CHAT_URL
from daily_queue_views import QUEUE_URL
from discussion_views import discussion_panel, discussion_time
from file_views import attachment_links, batch_upload
from meetings import MEETING_URL
from personal_plans import PATH as PERSONAL_PLAN_URL
from procurement_requests import URL as PROCUREMENT_URL
from products import today
from training import URL as TRAINING_URL
from workplace import (
    ACTIVE_TASK_STATES, EVENTS, TASK_STATES, WORKPLACE_FILE_COUNT, can_comment, can_complete, can_edit_task, can_manage_participants, can_move,
    department_recipients, direct_recipients, incoming_notices, participant_role, task_creator, task_list,
    task_participants,
)


PARTICIPANT_LABELS = {'collaborator': 'Người phối hợp', 'watcher': 'Người theo dõi'}


def department_select(current=''):
    return '<option value="">Chọn phòng ban</option>' + ''.join(
        f'<option value="{key}">{escape(name)}</option>' for key, name in DEPARTMENTS.items() if key != current
    )


def assignee_picker(db, scope, *, fixed='', label='Nhân viên phụ trách'):
    people = department_recipients(db, fixed or scope) if scope else []
    if not people:
        return ''
    options = ''.join(
        f'<option value="{escape(name)}" data-team="{team}">{escape(full_name or name)} ({escape(name)}) · {escape(DEPARTMENTS[team])}</option>'
        for name, full_name, team in people
    )
    return (f'<label>{label}<select name="assignee"{" required" if fixed else " data-assignee"}>'
            f'<option value="">{"Chọn nhân viên" if fixed else "Để phòng tự phân công"}</option>{options}</select></label>')


def participants_picker(db, scope, *, participants=(), excluded=(), creating=False):
    if not scope:
        return ''
    people = {}
    excluded = set(excluded)
    for username, name, team in department_recipients(db, scope):
        if username not in excluded:
            person = people.setdefault(username, (name or username, []))
            person[1].append(DEPARTMENTS[team])
    if not people:
        return ''
    roles = {username: role for username, _, role, _, _ in participants}
    rows = []
    for username, (name, teams) in people.items():
        boxes = ''.join(
            f'<label><input type="checkbox" name="{role}_{escape(username)}" value="1"'
            f'{" checked" if roles.get(username) == role else ""} aria-label="{label} · {escape(name)}">{caption}</label>'
            for role, (label, caption) in (
                ('collaborator', (PARTICIPANT_LABELS['collaborator'], 'Phối hợp')),
                ('watcher', (PARTICIPANT_LABELS['watcher'], 'Theo dõi')),
            )
        )
        rows.append(f'<div class="workplace-person" data-workplace-person="{escape(username)}">'
                    f'<span><strong>{escape(name)}</strong><small>{escape(" · ".join(teams))}</small></span>{boxes}</div>')
    title = 'Thêm người phối hợp và theo dõi' if creating else 'Quản lý người tham gia'
    primary = '<p>Chọn đích danh người chịu trách nhiệm chính trước khi thêm người tham gia.</p>' if creating else ''
    return f"""<details class="workplace-people-picker" data-workplace-participants{" data-require-primary" if creating else ""}>
<summary>{title}<span data-participant-count></span></summary>{primary}
<label data-participant-search hidden>Tìm đồng nghiệp<input type="search" placeholder="Tên, tài khoản hoặc phòng ban"></label>
<p role="alert" class="alert" data-participant-error hidden></p>
<div class="workplace-people-list">{''.join(rows)}</div></details>"""


def task_lanes(tasks, *, roles=None):
    current_day = today()
    lanes, finished = [], []
    total_finished = 0
    for state, label in TASK_STATES.items():
        entries = []
        for identity, title, _, _, team, due, status, progress, owner, _ in tasks:
            if state != status:
                continue
            marker = ' · Quá hạn' if due < current_day and status in ACTIVE_TASK_STATES else ''
            role = PARTICIPANT_LABELS.get((roles or {}).get(identity))
            role_marker = f'<small class="workplace-role-badge">{role}</small>' if role else ''
            entries.append(f"""<li><a class="workplace-entry" href="/workplace/{identity}"><strong>{escape(title)}</strong>
<small>{escape(DEPARTMENTS[team])} · {escape(owner or 'Chưa có người nhận')}</small>
<small>{due} · {progress}%{marker}</small>{role_marker}</a></li>""")
        lane = f'<section><h2>{label} <small>{len(entries)}</small></h2><ul>{"".join(entries) or "<li>Chưa có việc.</li>"}</ul></section>'
        if state in ACTIVE_TASK_STATES:
            lanes.append(lane)
        elif entries:
            finished.append(lane)
            total_finished += len(entries)
    history = (f'<details class="workplace-history"><summary>Lịch sử công việc · {total_finished}</summary>'
               f'<div class="workplace-board">{"".join(finished)}</div></details>') if finished else ''
    return f'<div class="workplace-board">{"".join(lanes)}</div>{history}'


def my_work(db, actor, department):
    tasks = task_list(db, department, assignee=actor)
    roles = dict(db.execute('SELECT task_id,role FROM workplace_task_participants WHERE username=?', (actor,)))
    return f"""<header class="page-intro"><h1>Việc được giao</h1>
<p>Mở công việc để xem vai trò, tiếp nhận hoặc báo cáo tiến độ.</p></header>
{task_lanes(tasks, roles=roles)}
<a class="back-link" href="/workplace">Xem bảng công việc liên phòng</a>"""


def workplace_tabs(active, *, has_tasks=True):
    work = [('plans', PERSONAL_PLAN_URL, 'Kế hoạch của tôi'), ('procurement', PROCUREMENT_URL, 'Đề xuất mua/sửa')]
    if has_tasks:
        work[:0] = [('mine', '/workplace/mine', 'Việc được giao'), ('sent', '/workplace/sent', 'Việc tôi giao')]
    calendar = [('meetings', MEETING_URL, 'Lịch họp'), ('training', TRAINING_URL, 'Lịch đào tạo')]
    selected = ('work' if active == 'board' or any(key == active for key, _, _ in work)
                else 'calendar' if active in ('meetings', 'training') else active)
    primary = [('queue', QUEUE_URL, 'Chờ tôi xử lý'), ('work', work[0][1], 'Công việc'),
               ('calendar', MEETING_URL, 'Lịch của tôi'), ('chat', CHAT_URL, 'Tin nhắn')]

    def links(tabs, current):
        marker = ' aria-current="page"'
        return ''.join(f'<a href="{path}"{marker if key == current else ""}>{label}</a>'
                       for key, path, label in tabs)

    secondary = ''
    if selected in ('work', 'calendar'):
        options = work if selected == 'work' else calendar
        label = 'Mục công việc' if selected == 'work' else 'Mục lịch'
        secondary = f'<nav class="workplace-subnav" aria-label="{label}">{links(options, active)}</nav>'
    return f'<nav class="workplace-tabs" aria-label="Bàn làm việc">{links(primary, selected)}</nav>{secondary}'


def sent_work(db, actor, department):
    tasks = task_list(db, department, creator=actor)
    return f"""<header class="page-intro"><h1>Việc tôi giao</h1>
<a href="/workplace#assign-task">+ Giao việc mới</a></header>{task_lanes(tasks)}"""


def task_inbox(db, actor, department, csrf):
    rows = ''.join(
        f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="event" value="{event}"><button class="notice-open" name="action" value="open">{escape(title)}</button>'
        f'<small>{escape(sender)} · Hạn {due}</small><button>Đánh dấu đã đọc</button></form></li>'
        for event, _, title, sender, due in incoming_notices(db, actor, department)
    )
    return f'<section class="panel"><h2>Công việc được giao</h2><ul>{rows}</ul></section>' if rows else ''


def board(db, department, csrf, error='', *, direct_scope='', actor=''):
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    destinations = department_select()
    if direct_scope:
        people = ''.join(
            f'<option value="person:{escape(name)}">{escape(full_name or name)} ({escape(name)}) · {escape(DEPARTMENTS[team])}</option>'
            for name, full_name, team in direct_recipients(db, direct_scope) if team in DEPARTMENTS
        )
        departments = ''.join(f'<option value="{key}">{escape(label)}</option>' for key, label in DEPARTMENTS.items())
        destinations = f'<option value="">Chọn nơi nhận</option><optgroup label="Phòng ban">{departments}</optgroup>'
        if people:
            destinations += f'<optgroup label="Giao đích danh nhân viên">{people}</optgroup>'
    description = 'Giao việc, tiếp nhận và bàn giao giữa các phòng ban.'
    if direct_scope:
        description = ('Giao việc cho phòng ban hoặc chọn đích danh một nhân viên đang hoạt động.'
                       if direct_scope == '*' else 'Chọn đích danh nhân viên trong phòng bạn hoặc giao việc đến phòng ban.')
    return f"""<header class="page-intro"><h1>Bàn làm việc</h1><p>{description}</p></header>
<details class="panel action-panel" id="assign-task" open><summary>Giao việc mới</summary>{message}
<form method="post" action="/workplace"><input type="hidden" name="csrf" value="{csrf}">
<label>Tên công việc<input name="title" required maxlength="180"></label>
<label>Yêu cầu và kết quả cần bàn giao<textarea name="description" required maxlength="4000"></textarea></label>
<div class="profile-fields"><label>Nơi nhận<select name="department" required>{destinations}</select></label>
{assignee_picker(db, direct_scope, label='Người chịu trách nhiệm chính')}
<label>Hạn xử lý<input type="date" name="due" required></label></div>
{participants_picker(db, direct_scope, excluded=(actor,), creating=True)}
<div class="filters"><button>Giao việc</button><a class="button secondary" href="/workplace/sent">Xem việc tôi giao</a></div>
</form></details>
{task_lanes(task_list(db, department))}
<a class="back-link" href="/module/tasks">Mở hồ sơ công việc và báo cáo đính kèm →</a>
<script defer src="/workplace-assignment.js"></script>"""


def task_detail(db, task, actor, department, csrf, error='', *, direct_scope='', values=None, linked_context=''):
    values = values or {}
    identity, title, description, origin, current, due, state, progress, owner, revision = task
    participants = task_participants(db, identity)
    role = participant_role(db, identity, actor)
    personal = next((person for person in participants if person[0] == actor), None)
    own_progress = personal[4] if personal else 0
    acknowledged = bool(personal and personal[3])
    cooperating = role == 'collaborator' and state in ACTIVE_TASK_STATES
    files = {}
    for event, file_id, filename in db.execute("""SELECT f.event_id,f.id,f.file_name FROM workplace_event_files f
                  JOIN workplace_events e ON e.id=f.event_id WHERE e.task_id=? ORDER BY f.id""", (identity,)):
        url = f'/workplace/{identity}/updates/files/{file_id}'
        preview = (f'<img class="workplace-image" src="{url}?preview=1" alt="{escape(filename)}" loading="lazy">'
                   if filename.lower().endswith(('.png', '.jpg', '.jpeg')) else '')
        files.setdefault(event, []).append(f'<p>{preview}{attachment_links(url, filename)}</p>')
    upload = batch_upload('Tệp báo cáo', max_files=WORKPLACE_FILE_COUNT)
    upload_form = f'method="post" action="/records/workplace-upload/{identity}" enctype="multipart/form-data"'
    file = db.execute('SELECT file_name FROM workplace_task_files WHERE task_id=?', (identity,)).fetchone()
    attachment = f'<p>{attachment_links(f"/workplace/{identity}/file", file[0])}</p>' if file else ''
    events = ''.join(
        f'<li><strong>{escape(EVENTS[action])} · {escape(person)}</strong>'
        f'<span>{escape(DEPARTMENTS[sender])} → {escape(DEPARTMENTS[target])} · {percent}% · {discussion_time(timestamp)}</span>'
        f'<p class="record-text">{escape(note)}</p>{"".join(files.get(event, ()))}</li>'
        for event, action, person, sender, target, note, percent, timestamp in db.execute("""
            SELECT id,action,actor,origin,destination,note,progress,created_at
            FROM workplace_events WHERE task_id=? AND action<>'comment' ORDER BY id DESC
        """, (identity,))
    )
    creator = task_creator(db, identity)
    movable = can_move(task, actor, department, role=role)
    hidden = f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{revision}">'
    retry = values.get('action', '') if error else ''
    draft_note = escape(values.get('note', '')[:4000])
    compose = ''
    if can_comment(task, actor, department, creator, role=role):
        compose = f"""<details class="thread-toggle discussion-composer"{' open' if retry == 'comment' else ''}><summary>Viết phản hồi</summary>
<form {upload_form}>{hidden}<input type="hidden" name="action" value="comment">
<label>Nội dung phản hồi<textarea name="note" rows="3" required maxlength="4000">{draft_note if retry == 'comment' else ''}</textarea></label>
{upload}<button>Gửi phản hồi</button></form></details>"""
    options = []
    if movable and state == 'working':
        options.append(('update', 'Báo cáo tiến độ'))
    if cooperating and acknowledged:
        options.append(('collaborator_update', 'Báo tiến độ phần việc'))
    resolution = ''
    if can_complete(task, actor, department, creator, role=role):
        resolution = f"""<div class="workplace-resolution" aria-label="Chốt kết quả công việc" role="group">
<details class="workplace-finish"{' open' if retry == 'complete' else ''}><summary>Hoàn thành</summary>
<form {upload_form}>{hidden}
<label>Kết quả (không bắt buộc)<textarea name="note" rows="3" maxlength="4000">{draft_note if retry == 'complete' else ''}</textarea></label>
{upload}<button name="action" value="complete">Xác nhận hoàn thành</button></form></details>
<details{' open' if retry == 'close' else ''}><summary>Kết thúc có lý do</summary>
<form method="post" action="/workplace/{identity}">{hidden}
<label>Lý do kết thúc<textarea name="note" rows="3" maxlength="4000" required>{draft_note if retry == 'close' else ''}</textarea></label>
<button name="action" value="close">Xác nhận kết thúc</button></form></details>
</div>"""
    actions = ''
    if movable and state == 'waiting':
        actions += f'<form method="post" action="/workplace/{identity}">{hidden}<button name="action" value="receive">Tiếp nhận</button></form>'
    if cooperating and not acknowledged:
        actions += (f'<form method="post" action="/workplace/{identity}">{hidden}'
                    '<button name="action" value="collaborator_receive">Tiếp nhận phần việc</button></form>')
    if options:
        retry_update = retry in dict(options)
        update_kind = (f'<input type="hidden" name="action" value="{options[0][0]}">' if len(options) == 1 else
                       '<label>Loại báo cáo<select name="action">' + ''.join(
                           f'<option value="{kind}"{" selected" if retry == kind else ""}>{label}</option>' for kind, label in options)
                       + '</select></label>')
        personal_update = cooperating and acknowledged
        label = 'Tiến độ phần việc (%)' if personal_update else 'Tiến độ (%)'
        limit = 100 if personal_update else 99
        current_progress = own_progress if personal_update else min(progress, limit)
        entered_progress = escape(values.get('progress', '')) if retry_update else ''
        progress_field = (f'<label>{label}<input type="number" name="progress" min="0" max="{limit}" '
                          f'value="{entered_progress or current_progress}"></label>')
        actions += f"""<details class="thread-toggle"{' open' if retry_update else ''}><summary>{options[0][1]}</summary>
<form {upload_form}>{hidden}{update_kind}
{progress_field}<label>Nội dung báo cáo<textarea name="note" rows="3" required maxlength="4000">{draft_note if retry_update else ''}</textarea></label>
{upload}<button>Gửi báo cáo</button></form></details>"""
    other = ''
    if movable and state == 'working':
        other = f"""<form method="post" action="/workplace/{identity}">{hidden}
<label>Ghi chú bàn giao<textarea name="note" rows="2" required maxlength="4000"></textarea></label>
<div class="profile-fields">
<label>Phòng ban chuyển đến<select name="department" required>{department_select(current)}</select></label>
{assignee_picker(db, direct_scope)}</div>
<button name="action" value="forward">Chuyển tiếp</button></form>"""
    if state == 'waiting' and not role and direct_scope in ('*', current):
        picker = assignee_picker(db, direct_scope, fixed=current)
        if picker:
            other += (f'<form method="post" action="/workplace/{identity}">{hidden}{picker}'
                        '<button name="action" value="assign">Phân công người xử lý</button></form>')
    if can_manage_participants(task, actor, department, creator, direct_scope):
        scope = '*' if department is None else direct_scope
        picker = participants_picker(db, scope, participants=participants, excluded=(owner, actor, creator))
        if picker:
            other += (f'<form method="post" action="/workplace/{identity}">{hidden}{picker}'
                      '<button name="action" value="set_participants">Lưu người tham gia</button></form>')
    if other:
        actions += (f'<details class="thread-toggle"{" open" if retry in ("forward", "assign", "set_participants") else ""}>'
                    f'<summary>Thao tác khác</summary>{other}</details>')
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    comments = (
        (person, timestamp, note, ''.join(files.get(event, ())))
        for event, person, timestamp, note in db.execute("""
            SELECT e.id,coalesce(nullif(u.full_name,''),e.actor),e.created_at,e.note
            FROM workplace_events e LEFT JOIN users u ON u.username=e.actor
            WHERE e.task_id=? AND e.action='comment' ORDER BY e.id DESC
        """, (identity,))
    )
    discussion = discussion_panel(comments, compose)
    editor = ''
    if not role and can_edit_task(task, actor, department, creator):
        editor = f"""<details class="thread-toggle"{' open' if retry == 'edit' else ''}><summary>Sửa công việc</summary><form method="post" action="/workplace/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{revision}">
<label>Tên công việc<input name="title" maxlength="180" required value="{escape(title)}"></label>
<label>Nội dung<textarea name="description" maxlength="4000" required>{escape(description)}</textarea></label>
<label>Hạn xử lý<input name="due" type="date" required value="{due}"></label>
<button name="action" value="edit">Lưu chỉnh sửa</button></form></details>"""
    people_groups = []
    for kind, label in PARTICIPANT_LABELS.items():
        people = []
        for _, name, participation, accepted, percent in participants:
            if participation == kind:
                marker = (f'<small>Đã tiếp nhận · {percent}%</small>' if accepted else '<small>Chờ tiếp nhận</small>') if kind == 'collaborator' else ''
                people.append(f'<li><strong>{escape(name)}</strong>{marker}</li>')
        if people:
            people_groups.append(f'<div><h3>{label}</h3><ul>{"".join(people)}</ul></div>')
    people_section = (f'<details class="thread-toggle workplace-participant-summary"><summary>Người tham gia ({len(participants)})</summary>'
                      f'<div class="profile-fields">{"".join(people_groups)}</div></details>') if people_groups else ''
    own_role = f'<p class="subtle">Vai trò của bạn · {PARTICIPANT_LABELS[role]}</p>' if role else ''
    recipient = db.execute('SELECT full_name FROM users WHERE username=?', (owner,)).fetchone() if owner else None
    owner_name = (recipient[0] if recipient else '') or owner or 'Chưa có người nhận'
    waiting = '<small>Người được chỉ định</small>' if state == 'waiting' and owner else ''
    closed = db.execute("""SELECT note FROM workplace_events WHERE task_id=? AND action='close'
                           ORDER BY id DESC LIMIT 1""", (identity,)).fetchone() if state == 'closed' else None
    reason = f'<p class="record-text"><strong>Lý do kết thúc</strong><br>{escape(closed[0])}</p>' if closed else ''
    back = 'sent' if creator == actor else 'mine'
    back_label = 'Việc tôi giao' if back == 'sent' else 'Việc được giao'
    operations = actions + editor
    controls = f'<section class="panel thread-actions" id="task-actions"><h2>Xử lý công việc</h2>{operations}</section>' if operations else ''
    shortcut = '<a href="#task-actions">Xử lý công việc</a>' if controls else ''
    return f"""<header class="page-intro thread-intro"><a class="back-link" href="/workplace/{back}">← {back_label}</a>
<h1>{escape(title)}</h1><div class="thread-status"><span>{TASK_STATES[state]} · {progress}%</span>{shortcut}</div>{reason}{message}{resolution}</header>
<div class="thread-layout">{discussion}<aside class="thread-side" aria-label="Công việc">{controls}
<section class="panel thread-context"><h2>Thông tin công việc</h2><p class="record-text">{escape(description)}</p>{attachment}{linked_context}
<dl class="profile-fields"><div><dt>Phòng giao</dt><dd>{escape(DEPARTMENTS[origin])}</dd></div>
<div><dt>Phòng đang xử lý</dt><dd>{escape(DEPARTMENTS[current])}</dd></div>
<div><dt>Người chịu trách nhiệm chính</dt><dd>{escape(owner_name)} {waiting}</dd></div>
<div><dt>Hạn xử lý</dt><dd>{due}</dd></div></dl>{own_role}{people_section}</section></aside></div>
<details class="panel thread-toggle thread-audit"><summary>Tiến độ và lịch sử bàn giao</summary><ul>{events}</ul></details>
<script defer src="/workplace-assignment.js"></script>"""
