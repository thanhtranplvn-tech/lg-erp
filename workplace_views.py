from datetime import date, timedelta
from html import escape

import task_checkpoints
from auth import DEPARTMENTS
from community_chat import CHAT_URL
from crm import search_text
from daily_queue_views import QUEUE_URL
from discussion_views import discussion_panel, discussion_time
from file_views import attachment_links, batch_upload
from home_chrome import deadline_label
from meetings import MEETING_URL
from personal_plans import PATH as PERSONAL_PLAN_URL
from procurement_requests import URL as PROCUREMENT_URL
from products import today
from quality_incidents import URL as INCIDENT_URL
from training import URL as TRAINING_URL
from workplace import (
    ACTIVE_TASK_STATES, EVENTS, TASK_STATES, WORKPLACE_FILE_COUNT, can_comment, can_complete, can_edit_task, can_manage_participants, can_move,
    department_recipients, direct_recipients, incoming_notices, participant_role, quality_incident_task, task_creator, task_list,
    pending_responses, response_info, suggested_response, task_participants,
)


PARTICIPANT_LABELS = {'collaborator': 'Người phối hợp', 'watcher': 'Người theo dõi', 'delegated': 'Đã phân công'}


def department_select(current='', *, selected='', eligible=None):
    return '<option value="">Chọn phòng ban</option>' + ''.join(
        f'<option value="{key}"{" selected" if key == selected else ""}>{escape(name)}</option>'
        for key, name in DEPARTMENTS.items() if key != current and (eligible is None or key in eligible)
    )


def assignee_picker(db, scope, *, fixed='', label='Nhân viên phụ trách', selected=('', ''), excluded=(), eligible=None,
                    named=False):
    people = department_recipients(db, fixed or scope) if scope else []
    if eligible is not None:
        people = [p for p in people if p[0] in eligible.get(p[2], ())]
    if not people:
        return ''
    options = ''.join(
        f'<option value="{escape(name)}" data-team="{team}"{" selected" if (name, team) == selected else ""}>'
        f'{escape(full_name or name)} ({escape(name)}) · {escape(DEPARTMENTS[team])}</option>'
        for name, full_name, team in people if name not in excluded
    )
    return (f'<label>{label}<select name="assignee"{" required" if fixed else " data-assignee"}>'
            f'<option value="">{"Chọn nhân viên" if fixed or named else "Để phòng tự phân công"}</option>{options}</select></label>')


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


def task_owner_names(db, tasks):
    owners = sorted({task[8] for task in tasks if task[8]})
    names = {}
    for index in range(0, len(owners), 900):
        batch = owners[index:index + 900]
        placeholders = ','.join('?' for _ in batch)
        names.update(db.execute(f'SELECT username,full_name FROM users WHERE username IN ({placeholders})', batch))
    return names


def task_card(task, person, *, overdue, role='', response='', response_late=False):
    identity, title, _, _, team, due, _, progress, _, _ = task
    deadline = (f'<time class="workplace-entry-due" datetime="{escape(due)}">Hạn {deadline_label(due)}</time>'
                if due else '<span class="workplace-entry-due">Chưa có hạn</span>')
    marker = '<span class="workplace-entry-overdue">Quá hạn</span>' if overdue else ''
    if response:
        deadline += f'<time datetime="{escape(response)}">Phản hồi {deadline_label(response)}</time>'
    if response_late and not overdue:
        marker = '<span class="workplace-entry-overdue">Quá hạn phản hồi</span>'
    role_marker = f'<small class="workplace-role-badge">{role}</small>' if role else ''
    return f"""<li><a class="workplace-entry" href="/workplace/{identity}"><strong>{escape(title)}</strong>
<small class="workplace-entry-person">{escape(person or 'Chưa có người nhận')} · {escape(DEPARTMENTS[team])}</small>
<small class="workplace-entry-meta">{deadline}<span class="workplace-entry-progress">{progress}%</span>{marker}</small>{role_marker}</a></li>"""


def task_lanes(db, tasks, route, *, query=None, roles=None, team_only=False):
    query = query or {}
    roles = roles or {}
    typed = query.get('q', [''])[0][:120].strip()
    phrase = search_text(' '.join(typed.split()))
    filters = {'overdue': 'Quá hạn', 'soon': 'Đến hạn trong 7 ngày', 'unassigned': 'Chưa có người nhận',
               'waiting': 'Chờ tiếp nhận', 'response_late': 'Quá hạn phản hồi lần đầu'}
    status_filter = query.get('status', [''])[0]
    if status_filter not in filters:
        status_filter = ''
    filtered = bool(typed or status_filter)
    choices = ''.join(f'<option value="{key}"{" selected" if key == status_filter else ""}>{label}</option>'
                      for key, label in filters.items())
    reset = f'<a href="{route}{"?team=own" if team_only else ""}">Xóa bộ lọc</a>' if filtered else ''
    team_filter = '<input type="hidden" name="team" value="own">' if team_only else ''
    if route == '/workplace/mine' and query.get('role'):
        team_filter += f'<input type="hidden" name="role" value="{escape(query["role"][0])}">'
    form = f"""<form class="workplace-filters" id="workplace-filters" method="get" action="{route}#workplace-filters"
aria-label="Tìm và lọc công việc">{team_filter}
<label>Tìm công việc<input type="search" name="q" maxlength="120" value="{escape(typed)}" placeholder="Tên việc hoặc người phụ trách"></label>
<label>Trạng thái<select name="status"><option value="">Tất cả</option>
{choices}</select></label>
<div class="workplace-filter-actions"><button>Lọc</button>{reset}</div></form>"""
    current_day = today()
    soon = (date.fromisoformat(current_day) + timedelta(days=6)).isoformat()
    names = task_owner_names(db, tasks)
    responses = pending_responses(db, tasks)
    grouped = {state: [] for state in TASK_STATES}
    for task in tasks:
        identity, title, _, _, _, due, status, _, owner, _ = task
        overdue = bool(due and due < current_day and status in ACTIVE_TASK_STATES)
        response = responses.get(identity, '')
        response_late = bool(response and response < current_day)
        if ((status_filter == 'overdue' and not overdue)
                or (status_filter == 'response_late' and not response_late)
                or (status_filter == 'soon' and not (current_day <= due <= soon and status in ACTIVE_TASK_STATES))
                or (status_filter == 'unassigned' and (owner or status != 'waiting'))
                or (status_filter == 'waiting' and status != 'waiting')):
            continue
        person = names.get(owner) or owner
        if phrase and not any(phrase in search_text(' '.join(value.split())) for value in (title, person, owner)):
            continue
        role = PARTICIPANT_LABELS.get(roles.get(identity), '')
        grouped[status].append(task_card(task, person, overdue=overdue, role=role, response=response,
                                         response_late=response_late))
    if filtered and not any(grouped.values()):
        return form + '<p class="workplace-list-empty">Không tìm thấy công việc phù hợp.</p>'
    lanes, finished = [], []
    for state, entries in grouped.items():
        active = state in ACTIVE_TASK_STATES
        if not entries and (filtered or not active):
            continue
        items = ''.join(entries) or '<li class="workplace-list-empty">Chưa có việc.</li>'
        lane = f'<section class="workplace-lane"><h2>{TASK_STATES[state]} <small>{len(entries)}</small></h2><ul>{items}</ul></section>'
        (lanes if active else finished).append(lane)
    current = f'<div class="workplace-board">{"".join(lanes)}</div>' if lanes else ''
    total_finished = sum(len(entries) for state, entries in grouped.items() if state not in ACTIVE_TASK_STATES)
    history = (f'<details class="workplace-history"{" open" if phrase else ""}><summary>Lịch sử công việc · {total_finished}</summary>'
               f'<div class="workplace-board">{"".join(finished)}</div></details>') if finished else ''
    return form + current + history


def my_work(db, actor, department, *, query=None):
    tasks = task_list(db, department, assignee=actor, include_delegated=True)
    roles = dict(db.execute('SELECT task_id,role FROM workplace_task_participants WHERE username=?', (actor,)))
    delegated = {row[0] for row in db.execute(
        "SELECT DISTINCT task_id FROM workplace_events WHERE actor=? AND action IN ('assign','forward')", (actor,))}
    for task in tasks:
        if task[0] in delegated and task[8] != actor:
            roles.setdefault(task[0], 'delegated')
    selected = (query or {}).get('role', [''])[0]
    filters = {'': 'Tất cả', 'owner': 'Tôi phụ trách', 'delegated': 'Tôi đã phân công',
               'collaborator': 'Tôi phối hợp', 'watcher': 'Tôi theo dõi'}
    if selected in filters and selected:
        tasks = [task for task in tasks if (task[8] == actor if selected == 'owner' else
                 task[0] in delegated if selected == 'delegated' else roles.get(task[0]) == selected)]
    tabs = ''.join(f'<a class="tag" href="/workplace/mine?role={key}"'
                   + (' aria-current="true"' if key == selected else '') + f'>{label}</a>'
                   for key, label in filters.items())
    return f"""<div class="workplace-list-page"><header class="page-intro"><h1>Việc được giao</h1>
<p>Mở công việc để xem vai trò, tiếp nhận hoặc báo cáo tiến độ.</p>
<nav class="filters" aria-label="Vai trò công việc">{tabs}<a href="/workplace/sent">Việc tôi yêu cầu</a></nav></header>
{task_lanes(db, tasks, '/workplace/mine', query=query, roles=roles)}
<a class="back-link" href="/workplace">Xem bảng công việc liên phòng</a></div>"""


def workplace_tabs(active, *, has_tasks=True):
    work = [('plans', PERSONAL_PLAN_URL, 'Kế hoạch của tôi'), ('procurement', PROCUREMENT_URL, 'Đề xuất mua/sửa'),
            ('quality-incidents', INCIDENT_URL, 'Sự cố và khiếu nại')]
    if has_tasks:
        work[:0] = [('mine', '/workplace/mine', 'Việc được giao'), ('sent', '/workplace/sent', 'Việc tôi giao'),
                    ('review', '/workplace?review=mine', 'Cần cập nhật')]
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


def sent_work(db, actor, department, *, query=None):
    tasks = task_list(db, department, creator=actor)
    return f"""<div class="workplace-list-page"><header class="page-intro"><h1>Việc tôi giao</h1>
<a class="workplace-new-link" href="/workplace#assign-task">+ Giao việc mới</a></header>
{task_lanes(db, tasks, '/workplace/sent', query=query)}</div>"""


def task_inbox(db, actor, department, csrf):
    rows = ''.join(
        f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
        f'<input type="hidden" name="event" value="{event}"><button class="notice-open" name="action" value="open">{escape(title)}</button>'
        f'<small>{escape(sender)} · Hạn {deadline_label(due)}</small><button>Đánh dấu đã đọc</button></form></li>'
        for event, _, title, sender, due in incoming_notices(db, actor, department)
    )
    return f'<section class="panel"><h2>Công việc được giao</h2><ul>{rows}</ul></section>' if rows else ''


def response_input(value='', *, current='', suggestion='', required=False):
    attrs = ' required' if required else ''
    if suggestion:
        attrs += f' min="{current}" data-response-default="{suggestion}"'
    help_text = ('Hạn bấm Tiếp nhận. Gợi ý ngày làm việc kế tiếp, không sau hạn xử lý.'
                 if suggestion else 'Ngày cần bấm Tiếp nhận, chậm nhất bằng hạn xử lý.')
    return (f'<label>Hạn phản hồi lần đầu{"" if required else " (nếu có)"}'
            f'<input type="date" name="response_due" value="{escape(value)}"{attrs}>'
            f'<small>{help_text}</small></label>')


def board(db, department, csrf, error='', *, direct_scope='', actor='', query=None, values=None):
    values = values or {}
    current = today()
    suggestion = suggested_response(db, current)
    response = values.get('response_due', min(suggestion, values.get('due') or suggestion))
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    target = values.get('department', '')
    destinations = department_select(selected=target)
    if direct_scope:
        people = ''.join(
            f'<option value="person:{escape(name)}"{" selected" if target == f"person:{name}" else ""}>'
            f'{escape(full_name or name)} ({escape(name)}) · {escape(DEPARTMENTS[team])}</option>'
            for name, full_name, team in direct_recipients(db, direct_scope) if team in DEPARTMENTS
        )
        departments = ''.join(
            f'<option value="{key}"{" selected" if key == target else ""}>{escape(label)}</option>'
            for key, label in DEPARTMENTS.items()
        )
        destinations = f'<option value="">Chọn nơi nhận</option><optgroup label="Phòng ban">{departments}</optgroup>'
        if people:
            destinations += f'<optgroup label="Giao đích danh nhân viên">{people}</optgroup>'
    description = 'Giao cho phòng tiếp nhận. Người bấm Tiếp nhận sẽ phụ trách chính.'
    if direct_scope:
        description = ('Chọn một người phụ trách chính. Thêm người phối hợp hoặc theo dõi nếu cần.'
                       if direct_scope == '*' else 'Chọn người phụ trách chính trong phòng bạn. Phòng khác sẽ tự tiếp nhận và phân công.')
    selected_people = []
    for key, checked in values.items():
        role, _, username = key.partition('_')
        if role in PARTICIPANT_LABELS and checked == '1':
            selected_people.append((username, '', role, False, 0))
    team_only = direct_scope in DEPARTMENTS and (query or {}).get('team') == ['own']
    tasks = task_list(db, department)
    if team_only:
        tasks = [task for task in tasks if task[4] == direct_scope]
    title = 'Việc của phòng' if team_only else 'Giao và theo dõi việc'
    return f"""<div class="workplace-list-page"><header class="page-intro"><h1>{title}</h1><p>{description}</p></header>
<details class="workplace-create" id="assign-task"{' open' if error else ''}><summary>+ Giao việc mới</summary>
<div class="panel workplace-create-body">{message}
<form method="post" action="/records/workplace-upload/new" enctype="multipart/form-data" data-named-scope="{escape(direct_scope)}"><input type="hidden" name="csrf" value="{csrf}">
<label>Tên công việc<input name="title" required maxlength="180" value="{escape(values.get('title', ''))}"></label>
<label>Yêu cầu và kết quả cần bàn giao<textarea name="description" maxlength="4000" aria-describedby="workplace-assignment-content">{escape(values.get('description', ''))}</textarea></label>
<p id="workplace-assignment-content" class="subtle">Nhập yêu cầu hoặc đính kèm tài liệu.</p>
{batch_upload('Tệp giao việc', max_files=WORKPLACE_FILE_COUNT, removable=True)}
<div class="profile-fields"><label>Nơi nhận<select name="department" required>{destinations}</select></label>
{assignee_picker(db, direct_scope, label='Người chịu trách nhiệm chính', selected=(values.get('assignee', ''), target), named=True)}
{response_input(response, current=current, suggestion=suggestion, required=True)}
<label>Hạn xử lý<input type="date" name="due" required min="{current}" value="{escape(values.get('due', ''))}"><small>Ngày cần bàn giao kết quả.</small></label></div>
{participants_picker(db, direct_scope, participants=selected_people, excluded=(actor,), creating=True)}
<div class="recipient-summary" role="status" hidden></div>
<div class="filters"><button>Giao việc</button><a class="button secondary" href="/workplace/sent">Xem việc tôi giao</a></div>
</form></div></details>
{task_lanes(db, tasks, '/workplace', query=query, team_only=team_only)}
<a class="back-link" href="/module/tasks">Mở hồ sơ công việc và báo cáo đính kèm →</a></div>
<script defer src="/workplace-assignment.js"></script>"""


def task_detail(db, task, actor, department, csrf, error='', *, direct_scope='', values=None, linked_context='', access=None):
    values = values or {}
    identity, title, description, origin, current, due, state, progress, owner, revision = task
    participants = task_participants(db, identity)
    role = participant_role(db, identity, actor)
    personal = next((person for person in participants if person[0] == actor), None)
    own_progress = personal[4] if personal else 0
    acknowledged = bool(personal and personal[3])
    cooperating = role == 'collaborator' and state in ACTIVE_TASK_STATES
    task_file = db.execute('SELECT file_name FROM workplace_task_files WHERE task_id=?', (identity,)).fetchone()
    assigned_files = [attachment_links(f'/workplace/{identity}/file', task_file[0])] if task_file else []
    files = {}
    for event, action, file_id, filename in db.execute("""SELECT f.event_id,e.action,f.id,f.file_name FROM workplace_event_files f
                  JOIN workplace_events e ON e.id=f.event_id WHERE e.task_id=? ORDER BY f.id""", (identity,)):
        url = f'/workplace/{identity}/updates/files/{file_id}'
        if action == 'create':
            assigned_files.append(attachment_links(url, filename))
            continue
        preview = (f'<img class="workplace-image" src="{url}?preview=1" alt="{escape(filename)}" loading="lazy">'
                   if filename.lower().endswith(('.png', '.jpg', '.jpeg')) else '')
        files.setdefault(event, []).append(f'<p>{preview}{attachment_links(url, filename)}</p>')
    upload = batch_upload('Tệp báo cáo', max_files=WORKPLACE_FILE_COUNT)
    upload_form = f'method="post" action="/records/workplace-upload/{identity}" enctype="multipart/form-data"'
    attachment = '<h3>Tệp giao việc</h3><ul>' + ''.join(f'<li>{link}</li>' for link in assigned_files) + '</ul>' if assigned_files else ''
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
    incident_task = quality_incident_task(db, identity)
    regular = task_checkpoints.is_regular(db, identity)
    eligible = access.eligible if access else None
    can_process = (not incident_task or actor == owner) and (not access or access.can_process)
    movable = can_process and can_move(task, actor, department, role=role)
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
    if can_process and can_complete(task, actor, department, creator, role=role):
        needs_report = incident_task and not db.execute("""
            SELECT 1 FROM workplace_events WHERE task_id=? AND actor=? AND action='update' AND trim(note)<>''
        """, (identity, actor)).fetchone()
        result_label = 'Kết quả xử lý' if needs_report else 'Kết quả (không bắt buộc)'
        result_required = ' required' if needs_report else ''
        resolution = f"""<div class="workplace-resolution" aria-label="Chốt kết quả công việc" role="group">
<details class="workplace-finish"{' open' if retry == 'complete' else ''}><summary>Hoàn thành</summary>
<form {upload_form}>{hidden}
<label>{result_label}<textarea name="note" rows="3" maxlength="4000"{result_required}>{draft_note if retry == 'complete' else ''}</textarea></label>
{upload}<button name="action" value="complete">Xác nhận hoàn thành</button></form></details>
<details{' open' if retry == 'close' else ''}><summary>Kết thúc có lý do</summary>
<form method="post" action="/workplace/{identity}">{hidden}
<label>Lý do kết thúc<textarea name="note" rows="3" maxlength="4000" required>{draft_note if retry == 'close' else ''}</textarea></label>
<button name="action" value="close">Xác nhận kết thúc</button></form></details>
</div>"""
    acceptance = ''
    if movable and state == 'waiting':
        checkpoint = task_checkpoints.inputs(values if retry == 'receive' else {}) if regular else ''
        acceptance += f'<form method="post" action="/workplace/{identity}">{hidden}{checkpoint}<button name="action" value="receive">Tiếp nhận</button></form>'
    if cooperating and not acknowledged:
        acceptance += (f'<form method="post" action="/workplace/{identity}">{hidden}'
                    '<button name="action" value="collaborator_receive">Tiếp nhận phần việc</button></form>')
    actions = ''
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
        checkpoint = task_checkpoints.inputs(values if retry == 'update' else {}) if regular and movable and state == 'working' and actor == owner else ''
        actions += f"""<details class="thread-toggle"{' open' if retry_update else ''}><summary>{options[0][1]}</summary>
<form {upload_form}>{hidden}{update_kind}
{progress_field}<label>Nội dung báo cáo<textarea name="note" rows="3" required maxlength="4000">{draft_note if retry_update else ''}</textarea></label>
{checkpoint}{upload}<button>Gửi báo cáo</button></form></details>"""
    other = ''
    if not incident_task and movable and state == 'working' and (eligible is None or eligible.keys() - {current}):
        other = f"""<form method="post" action="/workplace/{identity}">{hidden}
<label>Ghi chú bàn giao<textarea name="note" rows="2" required maxlength="4000"></textarea></label>
<div class="profile-fields">
<label>Phòng ban chuyển đến<select name="department" required>{department_select(current, eligible=eligible)}</select></label>
{assignee_picker(db, direct_scope, eligible=eligible)}</div>
<button name="action" value="forward">Chuyển tiếp</button></form>"""
    if not incident_task and (state == 'waiting' or (state == 'working' and actor == owner)) and not role and direct_scope in ('*', current):
        picker = assignee_picker(db, direct_scope, fixed=current, eligible=eligible)
        if picker:
            other += (f'<form method="post" action="/workplace/{identity}">{hidden}{picker}'
                        '<button name="action" value="assign">Phân công người xử lý</button>'
                        '<small>Bạn vẫn theo dõi được ở Việc được giao → Tôi đã phân công.</small></form>')
    if not incident_task and can_manage_participants(task, actor, department, creator, direct_scope):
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
    response, received = response_info(db, identity)
    response_text = ''
    if response:
        response_text = f'<div><dt>Hạn phản hồi lần đầu</dt><dd>{deadline_label(response)}</dd></div>'
    if received:
        response_text += f'<div><dt>Tiếp nhận lần đầu</dt><dd>{discussion_time(received)}</dd></div>'
    editor = ''
    if not role and can_edit_task(task, actor, department, creator):
        editing = values if retry == 'edit' and values.get('revision') == str(revision) else {}
        response_field = response_input(editing.get('response_due', response), required=regular and bool(response)) if received is None else ''
        editor = f"""<details class="thread-toggle"{' open' if retry == 'edit' else ''}><summary>Sửa công việc</summary><form method="post" action="/workplace/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{revision}">
<label>Tên công việc<input name="title" maxlength="180" required value="{escape(editing.get('title', title))}"></label>
<label>Nội dung<textarea name="description" maxlength="4000" required>{escape(editing.get('description', description))}</textarea></label>
{response_field}<label>Hạn xử lý<input name="due" type="date" required value="{escape(editing.get('due', due))}"></label>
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
    checkpoint_note = task_checkpoints.summary(db, identity) if regular else ''
    if acceptance:
        response_hint = (f'<span>Hạn phản hồi · {deadline_label(response)}</span>'
                         if response and not received and movable and state == 'waiting' else '')
        acceptance = (f'<div class="thread-accept">{acceptance}{response_hint}<span>Hạn xử lý · {deadline_label(due)}</span></div>')
        if resolution:
            expanded = ' open' if retry in ('close', 'complete') else ''
            resolution = (f'<details class="other-task-actions"{expanded}><summary>Thao tác khác</summary>'
                          f'{resolution}</details>')
    operations = actions + editor
    controls = f'<section class="panel thread-actions" id="task-actions"><h2>Xử lý công việc</h2>{operations}</section>' if operations else ''
    shortcut = '<a href="#task-actions">Xử lý công việc</a>' if controls else ''
    return f"""<header class="page-intro thread-intro"><a class="back-link" href="/workplace/{back}">← {back_label}</a>
<h1>{escape(title)}</h1><div class="thread-status"><span>{TASK_STATES[state]} · {progress}%</span>{shortcut}</div>{reason}{message}{checkpoint_note}{acceptance}{resolution}</header>
<div class="thread-layout">{discussion}<aside class="thread-side" aria-label="Công việc">{controls}
<section class="panel thread-context"><h2>Thông tin công việc</h2><p class="record-text">{escape(description)}</p>{attachment}{linked_context}
<dl class="profile-fields"><div><dt>Phòng giao</dt><dd>{escape(DEPARTMENTS[origin])}</dd></div>
<div><dt>Phòng đang xử lý</dt><dd>{escape(DEPARTMENTS[current])}</dd></div>
<div><dt>Người chịu trách nhiệm chính</dt><dd>{escape(owner_name)} {waiting}</dd></div>
{response_text}<div><dt>Hạn xử lý</dt><dd>{deadline_label(due)}</dd></div></dl>{own_role}{people_section}</section></aside></div>
<details class="panel thread-toggle thread-audit"><summary>Tiến độ và lịch sử bàn giao</summary><ul>{events}</ul></details>
<script defer src="/workplace-assignment.js"></script>"""
