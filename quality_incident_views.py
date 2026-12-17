from datetime import datetime
from html import escape

import quality_incidents as incidents
from auth import DEPARTMENTS
from crm import search_text
from document_submission_views import select
from file_views import attachment_links, batch_upload
from quality_views import fact, hidden
from quotation_views import text_area, text_input
from workplace import TASK_STATES, task_list


STEPS = {
    'draft': 'Khởi tạo',
    'assignment': 'QA phân công',
    'processing': 'Xử lý và tổng hợp',
    'qa_review': 'Trưởng phòng QA duyệt',
    'final_review': 'Ban Giám đốc duyệt',
    'complete': 'Hoàn tất',
}
TASK_LABELS = {**TASK_STATES, 'removed': 'Đã xóa', 'superseded': 'Đã thay thế'}


def time_text(value):
    if not value:
        return '—'
    stamp = datetime.fromisoformat(value)
    if len(value) == 10:
        return stamp.strftime('%d/%m/%Y')
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=incidents.VIETNAM)
    return stamp.astimezone(incidents.VIETNAM).strftime('%d/%m/%Y %H:%M')


def time_tag(value):
    return f'<time datetime="{escape(value)}">{time_text(value)}</time>' if value else '—'


def overdue(row, now):
    return bool(row['state'] in ('assignment', 'processing') and row['due']
                and datetime.fromisoformat(row['due']) < now)


def display_name(row, key):
    return row.get(f'{key}_name') or row[key] or '—'


def badge(state, late=False):
    tone = 'risk' if late else 'good' if state == 'complete' else 'pending'
    label = 'Quá hạn' if late else incidents.STATES[state]
    return f'<span class="quality-badge quality-{tone}">{escape(label)}</span>'


def list_item(row, now):
    kind = incidents.KINDS.get(row['kind'], 'Chưa chọn loại hồ sơ')
    sender = display_name(row, 'creator')
    excerpt = ' '.join(row['description'].split())
    if len(excerpt) > 160:
        excerpt = excerpt[:157].rstrip() + '…'
    deadline = f'<small>Hạn {time_tag(row["due"])}</small>' if row['due'] else ''
    late = overdue(row, now)
    status = badge(row['state']) + (badge(row['state'], late=True) if late else '')
    return f"""<a class="quality-lot-row" href="{incidents.URL}/{row['id']}">
<span><small>{incidents.code(row['id'])} · {escape(kind)} · {escape(sender)}</small><strong>{escape(excerpt or kind)}</strong></span>
<span class="quality-lot-status">{status}{deadline}</span></a>"""


def index(rows, user, *, query=None):
    query = query or {}
    phrase = query.get('q', [''])[0][:120].strip()
    kind = query.get('kind', [''])[0]
    state = query.get('state', [''])[0]
    kind = kind if kind in incidents.KINDS else ''
    state = state if state in incidents.STATES else ''
    words = search_text(phrase).split()
    now = datetime.now(incidents.VIETNAM)
    matching = []
    for entry in rows:
        row = dict(entry)
        if (kind and row['kind'] != kind) or (state and row['state'] != state):
            continue
        searchable = search_text(' '.join((
            incidents.code(row['id']), row['description'], incidents.KINDS.get(row['kind'], 'Chưa chọn loại hồ sơ'),
            display_name(row, 'creator'), display_name(row, 'owner'),
        )))
        if all(word in searchable for word in words):
            matching.append(row)
    matching.sort(key=lambda row: (not bool(incidents.actions(user, row)), not overdue(row, now), -row['id']))
    listing = ''.join(list_item(row, now) for row in matching)
    empty = 'Không có hồ sơ phù hợp.' if phrase or kind or state else 'Chưa có hồ sơ chất lượng.'
    result = listing or f'<p class="quality-empty">{empty}</p>'
    kind_filter = select('kind', 'Loại hồ sơ', incidents.KINDS.items(), kind, 'Tất cả loại')
    state_filter = select('state', 'Trạng thái', incidents.STATES.items(), state, 'Tất cả trạng thái')
    return f"""<header class="quality-hero"><h1>{incidents.TITLE}</h1>
<p>Tiếp nhận sự cố, sai lệch, khiếu nại và đề nghị thay đổi để QA theo dõi xử lý.</p></header>
<section class="panel quality-list"><div class="panel-heading"><h2>Hồ sơ chất lượng</h2>
<a class="button" href="{incidents.URL}/new">Tạo hồ sơ</a></div>
<form class="quality-filters" action="{incidents.URL}" method="get" role="search" aria-label="Tìm hồ sơ chất lượng">
<label>Tìm hồ sơ<input type="search" name="q" maxlength="120" value="{escape(phrase)}"
placeholder="Mã, nội dung hoặc người xử lý"></label>{kind_filter}{state_filter}<button>Lọc</button></form>
{result}</section>"""


def error_notice(error):
    return f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''


def action_form(path, csrf, action, label, body='', *, row=None, multipart=False):
    revision = hidden('revision', row['revision']) if row else ''
    encoding = ' enctype="multipart/form-data"' if multipart else ''
    return (f'<form class="quality-action-form" method="post" action="{path}"{encoding}>{hidden("csrf", csrf)}'
            f'{revision}{hidden("action", action)}{body}<button>{escape(label)}</button></form>')


def file_list(path, files, *, editing=False, values=None):
    items = []
    for key, name in files:
        links = attachment_links(f'{path}/files/{key}', name)
        remove = ''
        if editing:
            field = f'remove_file_{key}'
            checked = ' checked' if (values or {}).get(field) == '1' else ''
            remove = (f'<label class="quote-check"><input type="checkbox" name="{field}" value="1"{checked}'
                      f' aria-label="Xóa tệp {escape(name)}"> Xóa khi lưu</label>')
        items.append(f'<li>{links}{remove}</li>')
    return f'<ul class="document-file-list">{"".join(items)}</ul>' if items else ''


def draft_editor(csrf, row, values):
    path = f'{incidents.URL}/{row["id"]}' if row else f'{incidents.URL}/new'
    type_control = select('kind', 'Loại hồ sơ', incidents.KINDS.items(), values.get('kind', ''),
                          'Chọn loại hồ sơ')
    body = type_control + text_area('description', 'Nội dung', values.get('description', ''), limit=4000, required=False,
                                    hint='Ghi rõ việc đã xảy ra, thời điểm và thông tin liên quan.')
    if row and row['files']:
        body += file_list(path, row['files'], editing=True, values=values)
        body += '<small>Để thay tệp, đánh dấu tệp cũ cần xóa và chọn tệp mới trước khi lưu.</small>'
    body += batch_upload('Tệp minh chứng', removable=True)
    return action_form(path, csrf, 'save_draft', 'Lưu nháp và kiểm tra', body, row=row, multipart=True)


def form(csrf, user, row=None, *, values=None, error=''):
    return f"""<a class="back-link" href="{incidents.URL}">← Hồ sơ chất lượng</a>
<header class="page-intro"><h1>Tạo hồ sơ chất lượng</h1></header>
{error_notice(error)}<section class="panel"><h2>Thông tin tiếp nhận</h2>
{draft_editor(csrf, row, values or row or {})}</section>"""


def progression(state):
    position = tuple(STEPS).index(state)
    items = []
    for offset, label in enumerate(STEPS.values()):
        marker = (' aria-current="step"' if offset == position else
                  ' class="document-step-done"' if offset < position else '')
        items.append(f'<li{marker}>{label}</li>')
    return f'<ol class="document-steps" aria-label="Các bước xử lý">{"".join(items)}</ol>'


def draft_actions(csrf, row, path, values):
    ready = bool(row['kind'] and row['description'])
    editing = values.get('action') == 'save_draft'
    opened = ' open' if editing or not ready else ''
    send_form = (action_form(
        path, csrf, 'submit', 'Gửi QA',
        '<p>QA có 3 giờ để phân công. Ban Giám đốc nhận thông báo theo dõi.</p>', row=row,
    ) if ready else '<p>Chọn loại hồ sơ và nhập nội dung trước khi gửi QA.</p>')
    return f"""<section class="panel quality-action document-action-panel"><h2>Gửi hồ sơ</h2>{send_form}
<details class="action-panel"{opened}><summary>Sửa nội dung và tệp đính kèm</summary>
{draft_editor(csrf, row, values if editing else row)}</details></section>"""


def child_panel(db, user, children, workplace_department):
    items = []
    for task in children:
        title = f'Công việc #{task["id"]}'
        state = task['status']
        readable = (state != 'removed' and (workplace_department is None or workplace_department)
                    and task_list(db, workplace_department, task['id'], actor=user[0]))
        task_link = f'<a href="/workplace/{task["id"]}">{title}</a>' if readable else title
        owner = escape(display_name(dict(task), 'owner'))
        department = escape(DEPARTMENTS.get(task['department'], task['department']))
        report = (f'<div><strong>Báo cáo</strong><p class="record-text">{escape(task["report"])}</p></div>'
                  if task['report'] else '')
        tone = 'good' if state == 'complete' else 'risk' if state in ('closed', 'removed') else 'pending'
        items.append(f"""<li><strong>{task_link}</strong>
<small>{department} · {owner} · Hạn {time_tag(task['due'])}</small>
<div><span class="quality-badge quality-{tone}">{TASK_LABELS[state]}</span></div>
<p class="record-text">{escape(task['description'])}</p>{report}</li>""")
    return ('<section class="panel"><h2>Công việc phối hợp</h2>'
            + (f'<ul class="quality-linked-lots">{"".join(items)}</ul>' if items else '<p>Chưa có việc phối hợp.</p>')
            + '</section>')


def processing_controls(db, row, path, csrf, values, children):
    current_tasks = [task for task in children if task['status'] != 'superseded']
    finished = sum(task['status'] == 'complete' for task in current_tasks)
    if finished == len(current_tasks):
        body = text_area('summary', 'Kết quả xử lý và hồ sơ giấy', values.get('summary', ''), limit=4000)
        review = action_form(path, csrf, 'submit_review', 'Trình Trưởng phòng QA', body, row=row)
    else:
        review = (f'<p>{finished}/{len(current_tasks)} việc phối hợp đã hoàn tất. '
                  'Tổng hợp hồ sơ sau khi tất cả việc phối hợp hoàn tất.</p>')

    people = [(username, f'{name or username} · {DEPARTMENTS.get(department, department)}')
              for username, name, department in incidents.department_leads(db) if username != row['owner']]
    if not people:
        return review + '<p>Chưa có trưởng bộ phận có quyền nhận việc trên Bàn làm việc.</p>'
    retry = values.get('action') == 'add_task'
    fields = values if retry else {}
    body = select('assignee', 'Trưởng bộ phận phụ trách', people, fields.get('assignee', ''),
                  'Chọn người phụ trách', required=True)
    replacements = [(task['id'], f'#{task["id"]} · {DEPARTMENTS.get(task["department"], task["department"])}')
                    for task in children
                    if task['status'] in ('closed', 'removed')]
    if replacements:
        body += select('replaces', 'Thay thế công việc đã dừng', replacements, fields.get('replaces', ''),
                       'Tạo công việc mới')
    body += (text_area('task_description', 'Nội dung yêu cầu', fields.get('task_description', ''), limit=4000)
             + text_input('task_due', 'Hạn hoàn thành', fields.get('task_due', ''), kind='date'))
    task_form = action_form(path, csrf, 'add_task', 'Giao việc phối hợp', body, row=row)
    is_open = ' open' if retry else ''
    return (review + f'<details class="action-panel"{is_open}><summary>Giao việc phối hợp</summary>'
            f'{task_form}</details>')


def active_controls(db, user, row, csrf, path, values, children):
    allowed = incidents.actions(user, row)
    if 'submit' in allowed:
        return draft_actions(csrf, row, path, values)
    if 'assign' in allowed:
        people = [(username, name or username) for username, name in incidents.qa_people(db)]
        body = select('assignee', 'Nhân viên QA xử lý', people, values.get('assignee', ''),
                      'Chọn người xử lý', required=True)
        body += '<p>Hạn xử lý được tính thêm 1 ngày kể từ lúc phân công.</p>'
        content = (action_form(path, csrf, 'assign', 'Phân công', body, row=row) if people else
                   '<p>Chưa có tài khoản QA có thể tiếp nhận hồ sơ.</p>')
    elif row['state'] == 'processing' and allowed:
        content = (processing_controls(db, row, path, csrf, values, children)
                   if 'add_task' in allowed else '')
        if 'reassign' in allowed:
            people = [(username, name) for username, name in incidents.qa_people(db) if username != row['owner']]
            if people:
                selection = values.get('assignee', '') if values.get('action') == 'reassign' else ''
                body = select('assignee', 'Nhân viên QA tiếp quản', people, selection,
                              'Chọn người tiếp quản', required=True)
                body += '<p>Người tiếp quản xem các việc đã giao và có 1 ngày để xử lý kể từ lúc nhận phân công.</p>'
                handover = action_form(path, csrf, 'reassign', 'Chuyển người xử lý', body, row=row)
                opened = ' open' if values.get('action') == 'reassign' else ''
                content += (f'<details class="action-panel"{opened}><summary>Chuyển người xử lý</summary>'
                            f'{handover}</details>')
            elif not content:
                content = '<p>Chưa có tài khoản QA khác có thể tiếp quản hồ sơ.</p>'
    elif 'approve_qa' in allowed or 'approve_final' in allowed:
        action = 'approve_qa' if 'approve_qa' in allowed else 'approve_final'
        label = 'Duyệt và chuyển Ban Giám đốc' if action == 'approve_qa' else 'Phê duyệt cuối'
        note = text_area('note', 'Ghi chú phê duyệt', values.get('note', ''), required=False, limit=2000)
        if action == 'approve_qa':
            people = [(username, name or username) for username, name in incidents.qa_people(db)]
            follow = values.get('action') == 'follow_up'
            extra = select('assignee', 'QA theo dõi', people, values.get('assignee', row['owner']),
                           'Chọn nhân viên QA', required=True)
            extra += text_input('follow_due', 'Ngày đánh giá lại', values.get('follow_due', ''), kind='date')
            extra += text_area('note', 'Kết quả chưa đạt và yêu cầu kiểm tra lại',
                               values.get('note', '') if follow else '', required=True, limit=2000)
            content = (f'<details{" open" if follow else ""}><summary>CAPA chưa hiệu quả · Theo dõi tiếp</summary>'
                       + action_form(path, csrf, 'follow_up', 'Giao theo dõi tiếp', extra, row=row) + '</details>')
            assessment = select('effect', 'Kết quả hành động khắc phục, phòng ngừa (CAPA)',
                                [('effective', 'Có hiệu quả'), ('na', 'Không áp dụng')],
                                values.get('effect', ''), 'Chọn kết quả', required=True)
            assessment += text_area('note', 'Bằng chứng hiệu quả hoặc lý do không áp dụng',
                                    '' if follow else values.get('note', ''), required=True, limit=2000)
            content += action_form(path, csrf, action, label, assessment, row=row)
        else:
            content = action_form(path, csrf, action, label, note, row=row)
    else:
        return ''
    return f'<section class="panel quality-action document-action-panel"><h2>Xử lý hồ sơ</h2>{content}</section>'


def timeline(db, identity):
    items = []
    for entry in incidents.history(db, identity):
        event = dict(entry)
        actor = escape(display_name(event, 'actor'))
        action = escape(incidents.ACTIONS.get(event['action'], event['action']))
        note = f'<p class="record-text">{escape(event["note"])}</p>' if event['note'] else ''
        due = f' · Hạn {time_tag(event["due"])}' if event.get('due') else ''
        items.append(f'<li><strong>{action}</strong><small>{actor} · {time_tag(event["happened"])}{due}</small>{note}</li>')
    return f'<section class="panel"><h2>Lịch sử xử lý</h2><ol class="quality-timeline">{"".join(items)}</ol></section>'


def detail(db, user, row, csrf, *, values=None, error='', workplace_department=()):
    row = dict(row)
    values = values or {}
    identity = row['id']
    state = row['state']
    row['files'] = incidents.attached_files(db, identity)
    path = f'{incidents.URL}/{identity}'
    children = incidents.children(db, identity) if state != 'draft' else ()
    department = DEPARTMENTS.get(row['department'], 'Chưa phân phòng')
    facts = (fact('Người lập', escape(display_name(row, 'creator')))
             + fact('Phòng lập', escape(department))
             + fact('QA phụ trách', escape(display_name(row, 'owner'))))
    if row['due']:
        late = overdue(row, datetime.now(incidents.VIETNAM))
        deadline = time_tag(row['due']) + (' ' + badge(state, late=True) if late else '')
        facts += fact('Hạn xử lý', deadline)
    summary = (f'<section class="panel"><h2>Tổng hợp của QA</h2><p class="record-text">{escape(row["summary"])}</p></section>'
               if row['summary'] else '')
    content_title = 'Kiểm tra nội dung đã lưu' if state == 'draft' else 'Nội dung tiếp nhận'
    description = escape(row['description']) or 'Chưa nhập nội dung.'
    children_html = (child_panel(db, user, children, workplace_department)
                     if state not in ('draft', 'assignment') else '')
    documents = file_list(path, row['files'])
    evidence = f'<section class="panel"><h2>Tệp minh chứng</h2>{documents}</section>' if documents else ''
    controls = active_controls(db, user, row, csrf, path, values, children)
    history = timeline(db, identity)
    if incidents.qa_member(user) or user[4]=='management':
        affected = db.execute("""SELECT q.id,coalesce(l.lot,q.lot_code) FROM incident_lots x
                    JOIN quality_lots q ON q.id=x.lot LEFT JOIN material_lots l ON l.id=q.material_lot_id
                    WHERE x.incident=? ORDER BY q.id""",(identity,)).fetchall()
        if affected:
            history = ('<section class="panel"><h2>Lô liên quan</h2>' +
                       ''.join(f'<p><a href="/factory-controls?tab=trace&amp;lot={lot}">{escape(code)}</a></p>'
                               for lot,code in affected) + '</section>') + history
    return f"""<div class="document-submissions-page"><a class="back-link" href="{incidents.URL}">← Hồ sơ chất lượng</a>
<header class="quality-hero"><div class="quality-hero-top"><span>{incidents.code(identity)}</span>{badge(state)}</div>
<h1>{escape(incidents.KINDS.get(row['kind'], 'Chưa chọn loại hồ sơ'))}</h1>{progression(state)}</header>
{error_notice(error)}
<dl class="profile-fields">{facts}</dl>
<div class="quality-detail-grid"><div>
<section class="panel"><h2>{content_title}</h2><p class="record-text">{description}</p></section>
{evidence}{children_html}{summary}</div><div>{controls}{history}</div></div></div>"""


def notice_panel(notices, csrf):
    rows = ''.join(
        f'<form class="quality-notice" action="/notifications/quality-incident" method="post">{hidden("csrf", csrf)}'
        f'{hidden("event", event)}<button class="work-row"><span>{incidents.code(identity)}</span><strong>{escape(label)}</strong>'
        f'<span>{time_tag(stamp)}</span></button></form>'
        for event, identity, label, stamp in notices
    )
    return f'<section class="panel"><h2>{incidents.TITLE}</h2>{rows}</section>' if rows else ''
