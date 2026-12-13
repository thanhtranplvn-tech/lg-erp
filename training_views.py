from datetime import date
from html import escape

from auth import DEPARTMENTS
from drive_links import presentation, viewer
from file_views import attachment_links, batch_upload
from meeting_views import date_label, location_label
from quotation_views import text_area, text_input
from training import (
    MATERIAL_FORMATS, NOTICES, OUTCOMES, RESPONSES, STATES, URL, active_people, can_manage,
    invitees, local_now, material_rows, notices, training_rows, upcoming_sessions,
)


WEEKDAYS = ('Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ nhật')


def hidden(key, value):
    return f'<input type="hidden" name="{key}" value="{escape(str(value))}">'


def department_name(key):
    return 'Toàn công ty' if key == 'all' else DEPARTMENTS[key]


def department_picker(keys, selected):
    options = ''.join(f'<option value="{key}"{" selected" if key == selected else ""}>{department_name(key)}</option>'
                      for key in keys)
    return f'<label>Phạm vi<select name="department" required>{options}</select></label>'


def form(path, csrf, action, fields, caption, *, revision=None, multipart=False):
    encoding = ' enctype="multipart/form-data"' if multipart else ''
    guard = hidden('revision', revision) if revision is not None else ''
    return (f'<form action="{path}" method="post"{encoding}>{hidden("csrf", csrf)}{hidden("action", action)}{guard}'
            f'{fields}<button>{caption}</button></form>')


def details(title, content, *, opened=False):
    return f'<details class="action-panel"{" open" if opened else ""}><summary>{title}</summary>{content}</details>'


def briefing_fields(values):
    return (text_input('title','Chủ đề đào tạo', values.get('title',''), limit=160)
            + text_area('agenda','Nội dung và mục tiêu', values.get('agenda',''), limit=2500))


def link_field(values):
    return (text_input('reference_url','Liên kết tài liệu đọc trước', values.get('reference_url',''), kind='url', limit=500, required=False)
            + '<small>Dán link Google Slides hoặc tệp Google Drive để trình chiếu tại đây. Cấp quyền xem cho người học trên Google.</small>')


def training_upload(label):
    return batch_upload(label, extensions=MATERIAL_FORMATS)


def proposal_fields(values):
    return (briefing_fields(values)
            + text_input('suggested_date','Ngày đề xuất (nếu có)', values.get('suggested_date',''), kind='date', required=False)
            + link_field(values) + training_upload('Slide hoặc tài liệu chuyên môn'))


def session_fields(values):
    return (briefing_fields(values) + '<div class="profile-fields">'
            + text_input('trainer','Người đào tạo', values.get('trainer',''), limit=150, required=False)
            + text_input('location','Địa điểm hoặc link học trực tuyến', values.get('location',''), limit=400)
            + text_input('start','Bắt đầu · Giờ Việt Nam', values.get('start',''), kind='datetime-local')
            + text_input('end','Kết thúc · Giờ Việt Nam', values.get('end',''), kind='datetime-local')
            + '</div>' + link_field(values))


def audience_picker(db, department, values, *, organizer, excluded=(), can_change_scope=False):
    company = department == 'all'
    individual = values.get('company_selected') == '1'
    invite_team = values.get('entire_department') == '1'
    choosing = not company or individual
    options = []
    for username, (label, person) in active_people(db).items():
        if username == organizer or username in excluded:
            continue
        learner = company or department in person.teams
        eligible = choosing and (learner or person.can_schedule) and not (not company and invite_team and learner)
        key = ('attendee_' if learner else 'guest_') + username
        teams = ','.join(person.teams)
        metadata = ' · '.join(part for part in ('@' + username, ' / '.join(DEPARTMENTS[team] for team in person.teams)) if part)
        options.append(f"""<label data-training-person data-username="{escape(username)}" data-teams="{teams}"
 data-lead="{int(person.can_schedule)}"{' hidden' if not eligible else ''}>
<input type="checkbox" name="{escape(key)}" value="1"{' checked' if values.get(key) == '1' else ''}{' disabled' if not eligible else ''}>
<span><strong>{escape(label)}</strong><small>{escape(metadata)}<span data-training-observer{' hidden' if learner else ''}> · Dự thính</span></small></span>
</label>""")
    find_company = ('<button type="button" class="training-find-company" data-training-find-company hidden>'
                    'Tìm người toàn công ty</button>') if can_change_scope else ''
    return f"""<fieldset data-training-audience><legend>Người tham gia</legend>
<label data-company-choice{' hidden' if not company else ''}><input type="checkbox" name="company_selected" value="1"{' checked' if individual else ''}{' disabled' if not company else ''}> Chọn từng người</label>
<label data-entire-team{' hidden' if company else ''}><input type="checkbox" name="entire_department" value="1"{' checked' if invite_team else ''}{' disabled' if company else ''}> Mời cả phòng</label>
<p class="training-audience-status" data-company-audience{' hidden' if choosing else ''}>Mời tất cả nhân viên đang hoạt động.</p>
<div class="training-choices" data-training-choices{' hidden' if not choosing else ''}>
<label class="training-search" hidden>Tìm người<input type="search" data-training-search placeholder="Gõ tên hoặc @tên đăng nhập" autocomplete="off"></label>
{find_company}
<p class="training-audience-status" data-training-status role="status" hidden></p>
<div class="training-roster">{''.join(options)}</div>
<p class="training-audience-status" data-training-empty hidden></p>
</div></fieldset><script defer src="/training-audience.js"></script>"""


def new_page(db, scope, csrf, kind, values, source=None):
    if kind == 'propose':
        selected = values.get('department', scope.proposal_teams[0])
        fields = department_picker(scope.proposal_teams, selected) + proposal_fields(values)
        action = form(f'{URL}/propose', csrf, 'propose', fields, 'Gửi đề xuất', multipart=True)
        heading = 'Đề xuất bồi dưỡng chuyên môn'
    else:
        if not scope.can_schedule:
            raise PermissionError
        teams = (*scope.schedule_teams, 'all')
        if source:
            if source['kind'] != 'proposal' or not can_manage(scope, source):
                raise PermissionError
            if source['state'] != 'pending':
                raise ValueError('Đề xuất này không còn chờ xếp lịch.')
            teams = (source['department'], 'all')
            topic = f'<p>Từ đề xuất <a href="{URL}/{source["id"]}">{escape(source["title"])}</a>. Tài liệu của đề xuất sẽ xuất hiện trong lịch đào tạo.</p>'
            values = dict(dict(source), **values)
            if source['suggested_date'] and not values.get('start'):
                values['start'] = source['suggested_date'] + 'T09:00'
                values['end'] = source['suggested_date'] + 'T10:00'
            fields = hidden('proposal_id', source['id']) + topic
        else:
            fields = ''
            if not values and scope.company_management:
                values = {'department': 'all', 'company_selected': '1'}
        department = values.get('department')
        department = department if department in teams else teams[0]
        fields += department_picker(teams, department) + session_fields(values)
        fields += audience_picker(db, department, values, organizer=scope.actor, can_change_scope=True)
        fields += training_upload('Slide và tài liệu đọc trước')
        action = form(f'{URL}/new', csrf, 'schedule', fields, 'Tạo lịch và gửi lời mời', multipart=True)
        heading = 'Lên lịch đào tạo'
    return f'<header class="page-intro"><a href="{URL}">← Lịch đào tạo</a><h1>{heading}</h1></header><section class="panel">{action}</section>'


def schedule_entry(record):
    response = f' · {RESPONSES[record["my_response"]]}' if record['my_response'] and record['state'] == 'scheduled' else ''
    status = 'Đã qua giờ đào tạo' if record['state'] == 'scheduled' and record['end'] < local_now() else STATES[record['state']]
    return (f'<a class="work-row" href="{URL}/{record["id"]}"><span>{date_label(record["start"])}</span>'
            f'<strong>{escape(record["title"])}</strong><span>{department_name(record["department"])} · {status}{response}</span></a>')


def training_index(db, scope):
    proposals, schedule, history = [], [], []
    now = local_now()
    for record in training_rows(db, scope):
        if record['kind'] == 'session':
            target = schedule if record['state'] == 'scheduled' and record['end'] > now else history
            target.append(schedule_entry(record))
        else:
            proposals.append(f'<a class="work-row" href="{URL}/{record["id"]}"><span>{department_name(record["department"])}</span>'
                             f'<strong>{escape(record["title"])}</strong><span>{STATES[record["state"]]}</span></a>')
    create = f'<a class="button" href="{URL}/new">Lên lịch đào tạo</a>' if scope.can_schedule else ''
    previous = details(f'Đã qua hoặc đã hủy ({len(history)})', ''.join(reversed(history))) if history else ''
    return (f'<header class="page-intro"><h1>Lịch đào tạo</h1><div class="filters">{create}'
            f'<a href="{URL}/propose">Đề xuất bồi dưỡng</a></div></header>'
            f'<section class="panel"><h2>Lịch sắp tới</h2>{"".join(schedule) or "<p>Chưa có buổi đào tạo sắp tới.</p>"}{previous}</section>'
            f'<section class="panel"><h2>Đề xuất chuyên môn</h2>{"".join(proposals) or "<p>Chưa có đề xuất.</p>"}</section>')


def my_calendar(db, scope):
    entries = ''.join(schedule_entry(record) for record in training_rows(db, scope, calendar=True))
    return f'<section class="panel"><h2>Đào tạo sắp tới</h2>{entries}</section>' if entries else ''


def dashboard_calendar(db, scope, now):
    current = date.fromisoformat(now[:10])
    entries = ''.join(
        f'<li><a class="dashboard-training-session" href="{URL}/{record["id"]}">'
        f'<strong>{escape(record["title"])}</strong><small><time datetime="{escape(record["start"])}">'
        f'{date_label(record["start"])}</time> · {department_name(record["department"])}</small></a></li>'
        for record in upcoming_sessions(db, scope, now, limit=3)
    )
    agenda = (f'<ul role="list">{entries}</ul>' if entries else
              '<p class="dashboard-training-empty">Chưa có buổi đào tạo sắp tới.</p>')
    return f"""<section class="panel dashboard-training" id="dashboard-training" aria-labelledby="dashboard-training-title">
<div class="dashboard-training-today"><span>{WEEKDAYS[current.weekday()]}</span>
<time datetime="{current}"><strong>{current.day:02d}</strong><span>{current:%m/%Y}</span></time></div>
<div><div class="panel-heading"><h2 id="dashboard-training-title">Lịch đào tạo</h2>
<a href="{URL}" aria-label="Xem lịch đào tạo">Xem lịch <span aria-hidden="true">→</span></a></div>{agenda}</div></section>"""


def notice_panel(db, scope, csrf):
    items = ''.join(f'<li><form action="{URL}/{identity}" method="post">{hidden("csrf", csrf)}'
                    f'<button class="notice-open" name="action" value="read">{NOTICES[action]} · {escape(title)}</button></form></li>'
                    for identity, action, title in notices(db, scope))
    return f'<section class="panel"><h2>Lịch đào tạo</h2><ul>{items}</ul></section>' if items else ''


def material_panel(db, record):
    record_id = record['id']
    items = ''.join(f'<li>{attachment_links(f"{URL}/{record_id}/files/{identity}", name)}</li>'
                    for identity, name in material_rows(db, record))
    link = record['reference_url']
    slides = presentation(link) or presentation(record['location'])
    external = viewer(slides, record['title']) if slides else ''
    if link and (not slides or link != slides.url):
        external += f'<p><a href="{escape(link)}" target="_blank" rel="noopener noreferrer">Mở liên kết tài liệu</a></p>'
    return (f'<section class="panel" id="training-materials"><h2>Tài liệu đọc trước</h2>{external}'
            + (f'<ul>{items}</ul>' if items else '' if external else '<p>Chưa có tài liệu đính kèm.</p>') + '</section>')


def proposal_detail(db, scope, record, csrf, values):
    identity = record['id']
    path = f'{URL}/{identity}'
    controls = ''
    if record['state'] == 'pending' and can_manage(scope, record):
        note = text_area('note','Nội dung cần bổ sung', values.get('note',''), limit=1000)
        returned = form(path, csrf, 'return', note, 'Gửi yêu cầu bổ sung', revision=record['revision'])
        controls = (f'<section class="panel"><div class="filters"><a class="button" href="{URL}/new?proposal={identity}">Lên lịch từ đề xuất</a></div>'
                    + details('Yêu cầu bổ sung', returned, opened=values.get('action') == 'return') + '</section>')
    elif record['state'] == 'returned' and record['author'] == scope.actor:
        fields = proposal_fields(dict(dict(record), **values))
        controls = '<section class="panel">' + details('Chỉnh sửa và gửi lại', form(path, csrf, 'resubmit', fields, 'Gửi lại đề xuất',
                    revision=record['revision'], multipart=True), opened=values.get('action') == 'resubmit') + '</section>'
    elif record['state'] == 'converted':
        link = db.execute('SELECT id FROM training_records WHERE source_id=?', (identity,)).fetchone()
        if link and training_rows(db, scope, link[0]).fetchone():
            controls = f'<p><a class="button" href="{URL}/{link[0]}">Xem buổi đào tạo</a></p>'
    date = f'<p>Ngày đề xuất · {escape(record["suggested_date"])}</p>' if record['suggested_date'] else ''
    note = f'<p class="record-text"><strong>Yêu cầu bổ sung</strong> {escape(record["note"])}</p>' if record['state'] == 'returned' else ''
    return (f'<section class="panel"><p>Người đề xuất · {escape(record["author_name"] or record["author"])}</p>{date}'
            f'<p class="record-text">{escape(record["agenda"])}</p>{note}</section>' + material_panel(db, record) + controls)


def assessment_panel(db, scope, record, people, csrf, values):
    manager = can_manage(scope, record)
    path = f'{URL}/{record["id"]}'
    controls = ''
    names = {key: name for key, name, _, _ in people}
    if manager:
        draft = values if values.get('action') == 'assess' else {}
        options = ''.join(f'<option value="{escape(key)}"{" selected" if draft.get("student") == key else ""}>'
                          f'{escape(name)} · {"Dự thính" if role == "observer" else "Người học"}</option>'
                          for key, name, role, _ in people)
        results = ''.join(f'<option value="{key}"{" selected" if draft.get("result") == key else ""}>{label}</option>'
                          for key, label in OUTCOMES.items())
        body = (f'<label>Nhân viên<select name="student" required><option value="">Chọn người</option>{options}</select></label>'
                f'<label>Kết quả<select name="result" required><option value="">Chọn kết quả</option>{results}</select></label>'
                + text_input('evidence', 'Căn cứ điểm danh, đánh giá hoặc lý do sửa', draft.get('evidence', ''), limit=500))
        controls = form(path, csrf, 'assess', body, 'Lưu kết quả', revision=record['revision'])
    entries = []
    seen = set()
    for key, result, note, actor, stamp in db.execute("""
            SELECT username,result,note,actor,logged_at FROM training_assessments
            WHERE record_id=? AND (? OR username=?) ORDER BY id DESC""", (record['id'], manager, scope.actor)):
        label = 'Bản trước' if key in seen else 'Hiện tại'
        seen.add(key)
        entries.append(f'<li><strong>{escape(names[key])} · {OUTCOMES[result]}</strong>'
                       f'<p>{escape(note)}</p><small>{label} · {escape(actor)} · {escape(stamp)} UTC</small></li>')
    if not controls and not entries:
        return ''
    return ('<section class="panel"><h2>Điểm danh và đánh giá</h2>'
            + controls + '<ul>' + ''.join(entries) + '</ul></section>')


def session_detail(db, scope, record, csrf, values):
    identity, revision = record['id'], record['revision']
    path = f'{URL}/{identity}'
    people = invitees(db, identity)
    upcoming = record['state'] == 'scheduled' and record['end'] > local_now()
    controls = ''
    if record['my_role'] and upcoming:
        role = 'Người học' if record['my_role'] == 'learner' else 'Dự thính'
        controls = f'<section class="panel training-response"><h2>Lời mời của tôi</h2><p>{role} · {RESPONSES[record["my_response"]]}</p><div class="filters">' + ''.join(
            form(path, csrf, action, '', label, revision=revision) for action, label in
            (('accept','Xác nhận tham gia'), ('decline','Không tham gia')) if record['my_response'] != action) + '</div></section>'
    management = ''
    if can_manage(scope, record) and record['state'] == 'scheduled':
        options = details('Bổ sung tài liệu đọc trước', form(path, csrf, 'materials', training_upload('Tệp đính kèm'),
                          'Lưu tài liệu', revision=revision, multipart=True), opened=values.get('action') == 'materials')
        if upcoming:
            edit = dict(record) if values.get('action') != 'edit' else values
            options += details('Chỉnh lịch', form(path, csrf, 'edit', session_fields(edit), 'Lưu chỉnh sửa', revision=revision),
                               opened=values.get('action') == 'edit')
            excluded = {name for name, *_ in people}
            department = record['department']
            invite_values = dict(values, company_selected='1') if department == 'all' and values.get('action') != 'invite' else values
            fields = hidden('department', department) + audience_picker(db, department, invite_values,
                                                                         organizer=record['author'], excluded=excluded)
            options += details('Mời thêm người', form(path, csrf, 'invite', fields, 'Gửi lời mời', revision=revision), opened=values.get('action') == 'invite')
            options += details('Hủy lịch', form(path, csrf, 'cancel', text_area('note','Lý do hủy', values.get('note',''), limit=1000),
                               'Xác nhận hủy lịch', revision=revision), opened=values.get('action') == 'cancel')
        management = f'<section class="panel"><h2>Quản lý buổi đào tạo</h2>{options}</section>'
    if record['state'] == 'scheduled' and not upcoming:
        controls += assessment_panel(db, scope, record, people, csrf, values)
    groups = []
    for role, label in (('learner','Người học'), ('observer','Dự thính')):
        people_in_group = [(name, response) for _, name, kind, response in people if kind == role]
        if people_in_group:
            entries = ''.join(f'<li>{escape(name)} · {RESPONSES[response]}</li>' for name, response in people_in_group)
            groups.append(details(f'{label} ({len(people_in_group)})', f'<ul>{entries}</ul>'))
    trainer = f'<div><dt>Người đào tạo</dt><dd>{escape(record["trainer"])}</dd></div>' if record['trainer'] else ''
    note = f'<p class="record-text"><strong>Lý do hủy</strong> {escape(record["note"])}</p>' if record['state'] == 'cancelled' else ''
    location = location_label(record["location"])
    if presentation(record['location']) and (record['reference_url'] == record['location'] or not presentation(record['reference_url'])):
        location = '<a href="#training-materials">Xem bài trình chiếu</a>'
    return (f'<section class="panel"><h2>Thông tin buổi học</h2><dl class="training-facts"><div><dt>Bắt đầu</dt><dd>{date_label(record["start"])}</dd></div>'
            f'<div><dt>Kết thúc</dt><dd>{date_label(record["end"])}</dd></div><div><dt>Địa điểm</dt><dd>{location}</dd></div>'
            f'{trainer}</dl><p class="record-text">{escape(record["agenda"])}</p>{note}</section>'
            + controls + material_panel(db, record)
            + f'<section class="panel"><h2>Người tham gia ({len(people)})</h2>{"".join(groups)}</section>' + management)


def training_detail(db, scope, record, csrf, values):
    content = proposal_detail if record['kind'] == 'proposal' else session_detail
    return (f'<header class="page-intro"><a href="{URL}">← Lịch đào tạo</a><h1>{escape(record["title"])}</h1>'
            f'<p>{department_name(record["department"])} · {STATES[record["state"]]}</p></header>' + content(db, scope, record, csrf, values))
