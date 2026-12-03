from html import escape

from auth import DEPARTMENTS
from personal_plans import PATH as PERSONAL_PLAN_URL
from procurement_requests import URL as PROCUREMENT_URL
from products import today
from workplace import EVENTS, TASK_STATES, can_comment, can_complete, can_edit_task, can_move, department_recipients, direct_recipients, incoming_notices, task_creator, task_list


def department_select(current=''):
    return '<option value="">Chọn phòng ban</option>' + ''.join(
        f'<option value="{key}">{escape(name)}</option>' for key, name in DEPARTMENTS.items() if key != current
    )


def assignee_picker(db, scope, *, fixed=''):
    people = department_recipients(db, fixed or scope) if scope else []
    if not people:
        return ''
    options = ''.join(
        f'<option value="{escape(name)}" data-team="{team}">{escape(full_name or name)} ({escape(name)}) · {escape(DEPARTMENTS[team])}</option>'
        for name, full_name, team in people
    )
    return (f'<label>Nhân viên phụ trách<select name="assignee"{" required" if fixed else " data-assignee"}>'
            f'<option value="">{"Chọn nhân viên" if fixed else "Để phòng tự phân công"}</option>{options}</select></label>')


def task_lanes(tasks):
    current_day = today()
    lanes = []
    for state, label in TASK_STATES.items():
        entries = []
        for identity, title, _, _, team, due, status, progress, owner, _ in tasks:
            if state != status:
                continue
            marker = ' · Quá hạn' if due < current_day and status != 'complete' else ''
            entries.append(f"""<li><a class="workplace-entry" href="/workplace/{identity}"><strong>{escape(title)}</strong>
<small>{escape(DEPARTMENTS[team])} · {escape(owner or 'Chưa có người nhận')}</small>
<small>{due} · {progress}%{marker}</small></a></li>""")
        lanes.append(f'<section><h2>{label} <small>{len(entries)}</small></h2><ul>{"".join(entries) or "<li>Chưa có việc.</li>"}</ul></section>')
    return f'<div class="workplace-board">{"".join(lanes)}</div>'


def my_work(db, actor, department):
    tasks = task_list(db, department, assignee=actor)
    return f"""<header class="page-intro"><h1>Việc được giao</h1>
<p>Mở công việc để tiếp nhận, báo cáo tiến độ hoặc ghi kết quả hoàn thành.</p></header>
{task_lanes(tasks)}
<a class="back-link" href="/workplace">Xem bảng công việc liên phòng</a>"""


def workplace_tabs(active, *, has_tasks=True):
    tabs = [('mine', '/workplace/mine', 'Việc được giao'), ('plans', PERSONAL_PLAN_URL, 'Kế hoạch của tôi'),
            ('sent', '/workplace/sent', 'Việc tôi giao')]
    current = ' aria-current="page"'
    links = ''.join(f'<a href="{path}"{current if key == active else ""}>{label}</a>'
                    for key, path, label in tabs if has_tasks or key == 'plans')
    return f'<nav class="workplace-tabs" aria-label="Workplace">{links}<a href="{PROCUREMENT_URL}">Đề xuất mua/sửa</a></nav>'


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
    return f'<section class="panel"><h2>Việc mới trong Workplace</h2>{f"<ul>{rows}</ul>" if rows else "<p>Không có việc mới chưa đọc.</p>"}</section>'


def board(db, department, csrf, error='', *, direct_scope=''):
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
    return f"""<header class="page-intro"><h1>Workplace</h1><p>{description}</p></header>
<details class="panel action-panel" id="assign-task" open><summary>Giao việc mới</summary>{message}
<form method="post" action="/workplace"><input type="hidden" name="csrf" value="{csrf}">
<label>Tên công việc<input name="title" required maxlength="180"></label>
<label>Yêu cầu và kết quả cần bàn giao<textarea name="description" required maxlength="4000"></textarea></label>
<div class="profile-fields"><label>Nơi nhận<select name="department" required>{destinations}</select></label>
{assignee_picker(db, direct_scope)}
<label>Hạn xử lý<input type="date" name="due" required></label></div><button>Giao việc</button></form></details>
{task_lanes(task_list(db, department))}
<a class="back-link" href="/module/tasks">Mở hồ sơ công việc và báo cáo đính kèm →</a>
<script defer src="/workplace-assignment.js"></script>"""


def task_detail(db, task, actor, department, csrf, error='', *, direct_scope=''):
    identity, title, description, origin, current, due, state, progress, owner, revision = task
    files = {}
    for event, file_id, filename in db.execute("""SELECT f.event_id,f.id,f.file_name FROM workplace_event_files f
                  JOIN workplace_events e ON e.id=f.event_id WHERE e.task_id=? ORDER BY f.id""", (identity,)):
        url = f'/workplace/{identity}/updates/files/{file_id}'
        preview = (f'<img class="workplace-image" src="{url}?preview=1" alt="{escape(filename)}" loading="lazy">'
                   if filename.lower().endswith(('.png', '.jpg', '.jpeg')) else '')
        files.setdefault(event, []).append(f'<p><a href="{url}">{preview}Tải {escape(filename)}</a></p>')
    upload = ('<label>Tệp báo cáo (tối đa 4 tệp, tổng 4 MB)'
              '<input type="file" name="attachment" accept=".pdf,.xlsx,.docx,.csv,.txt,.png,.jpg,.jpeg" multiple></label>')
    upload_form = f'method="post" action="/records/workplace-upload/{identity}" enctype="multipart/form-data"'
    file = db.execute('SELECT file_name FROM workplace_task_files WHERE task_id=?', (identity,)).fetchone()
    attachment = f'<p><a href="/workplace/{identity}/file">Tải tài liệu · {escape(file[0])}</a></p>' if file else ''
    events = ''.join(
        f'<li><strong>{escape(EVENTS[action])} · {escape(person)}</strong>'
        f'<span>{escape(DEPARTMENTS[sender])} → {escape(DEPARTMENTS[target])} · {percent}% · {timestamp} UTC</span>'
        f'<p class="record-text">{escape(note)}</p>{"".join(files.get(event, ()))}</li>'
        for event, action, person, sender, target, note, percent, timestamp in db.execute("""
            SELECT id,action,actor,origin,destination,note,progress,created_at
            FROM workplace_events WHERE task_id=? AND action<>'comment' ORDER BY id DESC
        """, (identity,))
    )
    creator = task_creator(db, identity)
    movable = can_move(task, actor, department)
    hidden = f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{revision}">'
    options = []
    if can_comment(task, actor, department, creator):
        options.append('<option value="comment">Trao đổi</option>')
    if movable and state == 'working':
        options.append('<option value="update">Báo cáo tiến độ</option>')
    if can_complete(task, actor, department, creator):
        options.append('<option value="complete">Đã hoàn thành</option>')
    actions = ''
    if movable:
        if state == 'waiting':
            actions += f'<form method="post" action="/workplace/{identity}">{hidden}<button name="action" value="receive">Tiếp nhận</button></form>'
    if options:
        progress_field = (f'<label class="workplace-progress">Tiến độ (%)<input type="number" name="progress" min="0" max="99" value="{min(progress, 99)}"></label>'
                          if movable and state == 'working' else '')
        actions += f"""<form class="workplace-update" {upload_form}>{hidden}
<label>Loại cập nhật<select name="action">{''.join(options)}</select></label>
{progress_field}<label>Nội dung<textarea name="note" rows="3" required maxlength="4000"></textarea></label>
{upload}<button>Gửi cập nhật</button></form>"""
    other = ''
    if movable and state == 'working':
        other = f"""<form method="post" action="/workplace/{identity}">{hidden}
<label>Ghi chú bàn giao<textarea name="note" rows="2" required maxlength="4000"></textarea></label>
<div class="profile-fields">
<label>Phòng ban chuyển đến<select name="department" required>{department_select(current)}</select></label>
{assignee_picker(db, direct_scope)}</div>
<button name="action" value="forward">Chuyển tiếp</button></form>"""
    if state == 'waiting' and direct_scope in ('*', current):
        picker = assignee_picker(db, direct_scope, fixed=current)
        if picker:
            other += (f'<form method="post" action="/workplace/{identity}">{hidden}{picker}'
                        '<button name="action" value="assign">Phân công người xử lý</button></form>')
    if other:
        actions += f'<details><summary>Thao tác khác</summary>{other}</details>'
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    controls = f'<section class="panel"><h2>Cập nhật công việc</h2>{actions}</section>' if actions else ''
    comments = ''.join(
        f'<li><strong>{escape(person)}</strong><small>{timestamp} UTC</small><p class="record-text">{escape(note)}</p>{"".join(files.get(event, ()))}</li>'
        for event, person, timestamp, note in db.execute("""
            SELECT id,actor,created_at,note FROM workplace_events WHERE task_id=? AND action='comment' ORDER BY id
        """, (identity,))
    )
    discussion = f'<section class="panel" id="discussion"><h2>Trao đổi</h2><ul>{comments or "<li>Chưa có trao đổi.</li>"}</ul></section>'
    editor = ''
    if can_edit_task(task, actor, department, creator):
        editor = f"""<details><summary>Sửa công việc</summary><form method="post" action="/workplace/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{revision}">
<label>Tên công việc<input name="title" maxlength="180" required value="{escape(title)}"></label>
<label>Nội dung<textarea name="description" maxlength="4000" required>{escape(description)}</textarea></label>
<label>Hạn xử lý<input name="due" type="date" required value="{due}"></label>
<button name="action" value="edit">Lưu chỉnh sửa</button></form></details>"""
    return f"""<a class="back-link" href="/workplace/mine">← Việc của tôi</a><h1>{escape(title)}</h1>{message}
<section class="panel"><h2>Thông tin công việc</h2><p class="record-text">{escape(description)}</p>{attachment}
<dl class="profile-fields"><div><dt>Phòng giao</dt><dd>{escape(DEPARTMENTS[origin])}</dd></div>
<div><dt>Phòng đang xử lý</dt><dd>{escape(DEPARTMENTS[current])}</dd></div>
<div><dt>{'Người được chỉ định' if state == 'waiting' and owner else 'Người nhận'}</dt><dd>{escape(owner or 'Chưa có người nhận')}</dd></div>
<div><dt>Hạn xử lý</dt><dd>{due}</dd></div>
<div><dt>Tiến độ</dt><dd>{TASK_STATES[state]} · {progress}%</dd></div></dl>{editor}</section>
{controls}{discussion}<section class="panel"><h2>Tiến độ và lịch sử bàn giao</h2><ul>{events}</ul></section>
<script defer src="/workplace-assignment.js"></script>"""
