from datetime import date
from html import escape

from auth import DEPARTMENTS, is_ceo
from crm import search_text
import document_submissions as submissions
from discussion_views import discussion_time
from file_views import attachment_links, batch_upload
from legal_documents import LEGAL_URL
from products import today
from quotation_views import text_area, text_input


URL = submissions.URL


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(str(value))}">'


def select(name, label, options, current='', placeholder='Chọn', *, required=False, contract_only=()):
    choices = ''.join(
        f'<option value="{escape(str(key))}"{" selected" if str(key) == str(current) else ""}'
        f'{" data-contract-only" if key in contract_only else ""}>{escape(text)}</option>'
        for key, text in options
    )
    return f'<label>{label}<select name="{name}"{" required" if required else ""}><option value="">{placeholder}</option>{choices}</select></label>'


def name_options(people):
    return [(user[0], f'{user[3] or user[0]} · {DEPARTMENTS.get(user[4], user[0])}') for user in people]


def editable_files(db, row, path, values):
    files = []
    for key, name in db.execute("""SELECT id,name FROM document_submission_files
            WHERE submission=? AND version=? AND signed=0 ORDER BY id""", (row['id'], row['version'])):
        control = f'{submissions.REMOVE_FILE_PREFIX}{key}'
        checked = ' checked' if values.get(control) == '1' else ''
        links = attachment_links(f'{path}/files/{key}', name)
        files.append(f'<li>{links}<label class="quote-check">'
                     f'<input type="checkbox" name="{control}" value="1"{checked} aria-label="Bỏ tệp {escape(name)}"> '
                     'Bỏ khỏi phiên bản này</label></li>')
    mode = hidden(submissions.MANAGE_ATTACHMENTS, '1')
    if not files:
        return mode
    return (f'{mode}<h3>Tệp đang có</h3><ul class="document-file-list">{"".join(files)}</ul>'
            '<small class="document-field-note">Đánh dấu tệp cần bỏ rồi chọn tệp thay thế nếu có.</small>')


def document_form(db, user, csrf, path, department, values, access, row=None, *, origin=''):
    people = submissions.people(db)
    eligible = [person for person in people if submissions.can_choose_reviewer(person, department, 'contract')]
    reviewers = name_options(eligible)
    contract_only = {person[0] for person in eligible if not submissions.can_choose_reviewer(person, department, 'document')}
    signers = name_options(person for person in people if submissions.can_choose_signer(person))
    kind = values.get('kind', 'document')
    routing_hint = ''
    if row:
        reviewer_available = any(key == row['reviewer'] and (kind in submissions.CONTRACTS or key not in contract_only)
                                 for key, _ in reviewers)
        signer_available = any(key == row['signer'] for key, _ in signers)
        if (row['reviewer'] and not reviewer_available) or (row['signer'] and not signer_available):
            routing_hint = '<p class="document-field-note">Kiểm tra và chọn lại người duyệt hoặc người ký đã lưu trước khi trình.</p>'
    open_legal = any(values.get(key) for key in ('number', 'effective', 'expires'))
    partner = text_input('partner', 'Đối tác hoặc bên ký', values.get('partner', ''),
                         limit=submissions.PARTNER_LIMIT, required=kind in submissions.CONTRACTS,
                         hint='Bắt buộc khi trình hợp đồng hoặc phụ lục.')
    legal = submissions.legal_choices(db, access)
    link = select('legal', 'Tài liệu tham chiếu từ Hồ sơ pháp lý', legal.items(), values.get('legal') or '',
                  'Chọn nếu có') if legal else ''
    procurement = submissions.procurement_choices(db, user[0])
    source = select('procurement', 'Đề xuất mua/sửa liên quan', procurement.items(), values.get('procurement') or '',
                    'Chọn nếu có') if procurement else ''
    revision = hidden('revision', row['revision']) if row else ''
    draft = '<button name="action" value="save" class="secondary" formnovalidate>Lưu nháp</button>' if not row or row['state'] == 'draft' else ''
    files = editable_files(db, row, path, values) if row else ''
    source_origin = hidden('origin', origin) if origin == 'sales' else ''
    submit_label = 'Trình duyệt để ký' if kind in submissions.CONTRACTS else 'Trình hồ sơ'
    if row and row['state'] == 'returned':
        submit_label = 'Trình lại hồ sơ'
    return f"""<form action="{path}" method="post" enctype="multipart/form-data" class="document-submit-form" data-document-form>
{hidden('csrf', csrf)}{revision}{source_origin}
<section class="panel document-form-section" aria-labelledby="document-form-basics">
<h2 class="document-section-heading" id="document-form-basics">Thông tin hồ sơ</h2>
<div class="profile-fields document-form-grid">{select('kind', 'Loại hồ sơ', submissions.KINDS.items(), kind, required=True)}
{text_input('due', 'Hạn cần xử lý', values.get('due', ''), kind='date', required=False)}</div>
<div class="profile-fields document-form-grid">
{text_input('title', 'Tên hồ sơ', values.get('title', ''))}{partner}</div>
{text_area('description', 'Nội dung và đề nghị xử lý', values.get('description', ''), limit=3500, required=False)}
<small class="document-field-note">Khi trình, ghi rõ nội dung cần duyệt hoặc nội dung cần ký.</small></section>
<section class="panel document-form-section" aria-labelledby="document-form-recipients">
<h2 class="document-section-heading" id="document-form-recipients">Người duyệt và người ký</h2>
<div class="profile-fields document-form-grid">
{select('reviewer', 'Người duyệt', reviewers, values.get('reviewer', ''), 'Chọn người duyệt', contract_only=contract_only)}
{select('signer', 'Người ký', signers, values.get('signer', ''), 'Chọn nếu cần ký')}</div>
{routing_hint}<small class="document-field-note">Chọn quản lý có quyền duyệt hồ sơ. Hợp đồng và phụ lục cần chọn người ký.</small></section>
<details class="panel document-form-section document-form-reference"{' open' if open_legal else ''}>
<summary>Số văn bản và hiệu lực</summary>
<div class="profile-fields document-form-grid">
{text_input('number', 'Số hợp đồng hoặc văn bản', values.get('number', ''), limit=100, required=False)}
{text_input('effective', 'Ngày hiệu lực', values.get('effective', ''), kind='date', required=False)}
{text_input('expires', 'Ngày hết hiệu lực', values.get('expires', ''), kind='date', required=False)}</div>
</details>
<section class="panel document-form-section" aria-labelledby="document-form-files">
<h2 class="document-section-heading" id="document-form-files">Tài liệu đính kèm</h2>
{files}{batch_upload('Thêm tệp hồ sơ', removable=True)}
<small class="document-field-note">Đính kèm ít nhất một tệp khi trình hồ sơ.</small>{link}{source}</section>
<div class="document-form-footer">{draft}<button name="action" value="submit">{submit_label}</button></div></form>
<script src="/document-submission.js" defer></script>"""


def new_page(db, user, csrf, values, access, *, origin=''):
    back_url, back_label = ('/module/sales', 'Kinh doanh') if origin == 'sales' else (URL, 'Hồ sơ tôi trình')
    title = 'Trình ký hồ sơ kinh doanh' if origin == 'sales' else 'Trình hồ sơ mới'
    return (f'<div class="document-submissions-page document-submissions-new">'
            f'<header class="page-intro document-page-heading"><a class="back-link" href="{back_url}">← {back_label}</a>'
            f'<h1>{title}</h1></header>'
            f'{document_form(db, user, csrf, URL + "/new", user[4], values, access, origin=origin)}</div>')


def row_markup(href, code, title, state):
    return (f'<a class="document-list-row" href="{escape(href)}"><span class="document-row-primary">'
            f'<small class="document-row-code">{escape(code)}</small><strong>{escape(title)}</strong></span>'
            f'<span class="document-row-meta"><small>{escape(state)}</small></span></a>')


def own_requests(db, actor):
    return db.execute("""
        SELECT '/quotations/'||q.id,printf('BG-%06d',q.id),v.product,'Báo giá' FROM quotations q
        JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version WHERE q.requester=:actor
        UNION ALL SELECT '/procurement-requests/'||id,'Mua/sửa',title,'Đề xuất mua/sửa'
        FROM procurement_requests WHERE author=:actor
        UNION ALL SELECT '/supplier-payments/'||id,printf('TT-%06d',id),'Đề nghị thanh toán NCC','Thanh toán NCC'
        FROM supplier_payment_requests WHERE creator=:actor
        UNION ALL SELECT '/records/research-requests/'||id,'Nghiên cứu',product,'Yêu cầu nghiên cứu'
        FROM research_intakes WHERE author=:actor
        UNION ALL SELECT '/leave','Nghỉ phép','Đơn nghỉ phép của tôi ('||count(*)||')','Nhân sự'
        FROM leave_requests WHERE applicant=:actor HAVING count(*)>0
    """, dict(actor=actor)).fetchall()


ACTIVE_HANDLERS = {'review': 'reviewer', 'returned': 'author', 'signing': 'signer'}


def document_row(row, code, kind, person, overdue):
    state = row['state']
    due = row['due']
    deadline = (f'<span class="document-row-due">Hạn <time datetime="{due}">'
                f'{date.fromisoformat(due):%d/%m/%Y}</time></span>') if due else ''
    late = '<span class="document-overdue">Quá hạn</span>' if overdue else ''
    owner_label = 'Đang xử lý' if state in ACTIVE_HANDLERS else 'Người trình'
    return f"""<a class="document-list-row" href="{URL}/{row['id']}">
<span class="document-row-primary"><small class="document-row-code">{code}</small>
<strong>{escape(row['title'])}</strong><small>{escape(kind)}</small></span>
<span class="document-row-meta"><span class="document-state" data-state="{state}">{submissions.STATES[state]}</span>{late}
<small class="document-row-owner">{owner_label} · {escape(person or 'Chưa phân công')}</small>{deadline}</span></a>"""


def index(db, user, box, access, *, query=None):
    query = query or {}
    oversight = user[1] == 'admin' or is_ceo(user)
    tabs = {'mine': 'Hồ sơ tôi trình', 'review': 'Chờ tôi duyệt/ký'}
    if submissions.can_sign(user):
        tabs['approved_content'] = 'Đã duyệt nội dung'
    if oversight:
        tabs['overview'] = 'Theo dõi hồ sơ'
    box = box if box in tabs else 'mine'
    rows = list(submissions.rows(db, user))
    boxes = {'mine': [row for row in rows if row['author'] == user[0]],
             'review': [row for row in rows if set(submissions.actions(row, user)) & {'review', 'sign'}]}
    if 'approved_content' in tabs:
        boxes['approved_content'] = [row for row in rows if 'attach_signed' in submissions.actions(row, user)]
    if oversight:
        boxes['overview'] = rows
    current = ' aria-current="page"'
    links = ''.join(f'<a href="{URL}?box={key}"{current if key == box else ""}>{label}'
                    f' <span class="document-tab-count">{len(boxes[key])}</span></a>' for key, label in tabs.items())

    phrase = query.get('q', [''])[0][:120].strip()
    terms = search_text(phrase).split()
    status = query.get('status', [''])[0]
    options = {**submissions.STATES, 'overdue': 'Quá hạn'}
    status = status if status in options else ''
    filtered = bool(terms or status)
    reset = f'<a href="{URL}?box={box}">Xóa bộ lọc</a>' if filtered else ''
    filters = f"""<form id="document-filters" class="document-list-filters" method="get"
action="{URL}#document-filters" role="search" aria-label="Tìm hồ sơ">
{hidden('box', box)}<label>Tìm hồ sơ<input type="search" name="q" maxlength="120" value="{escape(phrase)}"
placeholder="Tên hồ sơ, mã hoặc người xử lý"></label>
{select('status', 'Trạng thái', options.items(), status, 'Tất cả trạng thái')}
<div class="document-filter-actions"><button>Lọc</button>{reset}</div></form>"""
    content = []
    names = {person[0]: person[3] or person[0] for person in submissions.people(db)} if boxes[box] else {}
    current_day = today()
    for row in boxes[box]:
        state = row['state']
        overdue = bool(state in ACTIVE_HANDLERS and row['due'] and row['due'] < current_day)
        if status and status != state and not (status == 'overdue' and overdue):
            continue
        code = f'HS-{row["id"]:06d}'
        kind = submissions.KINDS[row['kind']]
        handle = row[ACTIVE_HANDLERS.get(state, 'author')]
        person = names.get(handle, handle)
        if terms:
            searchable = search_text(' '.join((code, row['title'], kind, handle, person)))
            if not all(term in searchable for term in terms):
                continue
        content.append(document_row(row, code, kind, person, overdue))
    empty = 'Không tìm thấy hồ sơ phù hợp với bộ lọc.' if filtered else 'Chưa có hồ sơ trong danh sách này.'
    listing = ''.join(content) or f'<p class="document-list-empty">{empty}</p>'
    related = own_requests(db, user[0]) if box == 'mine' else ()
    more = (f'<details class="panel document-related"><summary>Hồ sơ từ phân hệ khác ({len(related)})</summary>'
            f'<div class="document-list">{"".join(row_markup(*row) for row in related)}</div></details>') if related else ''
    library = f'<a href="{LEGAL_URL}">Hồ sơ pháp lý</a>' if access else ''
    return f"""<div class="document-submissions-page document-submissions-index">
<header class="page-intro document-page-heading"><h1>Trình hồ sơ</h1><div class="document-page-actions">
<a class="button" href="{URL}/new">Trình hồ sơ mới</a><a href="{URL}/new?kind=contract">Trình hợp đồng</a>{library}</div></header>
<nav class="document-tabs" aria-label="Danh sách hồ sơ trình">{links}</nav>{filters}
<section class="document-list" aria-label="{tabs[box]}">{listing}</section>{more}</div>"""


def action_controls(db, row, csrf, path, allowed, values):
    forms = []
    retry = values.get('action')
    for action in allowed:
        primary = action in ('review', 'approve_content')
        required = action in ('return', 'reject', 'assign')
        label = 'Lý do hoặc ghi chú' if required else 'Ghi chú (nếu có)'
        note = text_area('note', label, values.get('note', '') if retry == action else '', limit=2000, required=required)
        fields = ''
        if action == 'approve_content':
            fields = ('<p class="document-approval-hint">Duyệt và thông báo cho người trình ngay. '
                      'Không cần tải tệp. Hồ sơ sẽ ghi “Đã duyệt nội dung · Chưa có bản ký”.</p>')
        elif action in ('sign', 'attach_signed'):
            fields = '<label>Bản đã ký · tối đa 10 MB<input name="attachment" type="file" required></label>'
        elif action == 'assign':
            review = row['state'] == 'review'
            current = row['reviewer'] if review else row['signer']
            choices = name_options(person for person in submissions.people(db)
                                   if person[0] != current and (submissions.can_choose_reviewer(person, row['department'], row['kind'])
                                                                if review else submissions.can_choose_signer(person)))
            selected = values.get('assignee', '') if retry == action else ''
            fields = select('assignee', 'Người xử lý mới', choices, selected, required=True)
        elif action == 'review' and row['signer']:
            fields = '<p class="document-field-note">Sau khi được duyệt, hồ sơ chuyển đến người ký.</p>'
        classes = 'action-panel' if primary else 'action-panel document-secondary-action'
        expanded = ' open' if retry == action or (not retry and (primary or action == 'attach_signed')) else ''
        button = '<button>' if primary else '<button class="secondary">'
        title = {'approve_content':'Duyệt nội dung · Không cần tải tệp', 'sign':'Duyệt kèm bản đã ký'}.get(action,submissions.EVENTS[action])
        forms.append(f"""<details class="{classes}"{expanded}>
<summary>{title}</summary><form method="post" action="{path}" enctype="multipart/form-data">
{hidden('csrf', csrf)}{hidden('revision', row['revision'])}{hidden('action', action)}{fields}{note}
{button}{submissions.EVENTS[action]}</button></form></details>""")
    return (f'<section class="panel document-action-panel" id="document-actions"><h2 class="document-section-heading">'
            f'Xử lý hồ sơ</h2>{"".join(forms)}</section>') if forms else ''


def document_steps(row):
    state = row['state']
    if state == 'rejected':
        return ''
    steps = ['Trình hồ sơ', 'Duyệt']
    if state == 'content_approved':
        steps.append('Duyệt nội dung')
    elif row['signer']:
        steps.append('Ký')
    steps.append('Hoàn tất')
    if state == 'returned':
        steps[0] = 'Bổ sung và trình lại'
    current = {'review': 1, 'signing': 2, 'approved': len(steps) - 1, 'signed': len(steps) - 1,
               'content_approved': len(steps) - 1}.get(state, 0)
    items = []
    for i, label in enumerate(steps):
        marker = ' aria-current="step"' if i == current else ' class="document-step-done"' if i < current else ''
        items.append(f'<li{marker}>{label}</li>')
    return f'<ol class="document-steps" aria-label="Các bước xử lý hồ sơ">{"".join(items)}</ol>'


def document_files(db, row, path):
    files, older = [], []
    for key, version, name, signed in submissions.visible_files(db, row):
        url = f'{path}/files/{key}'
        description = 'Bản đã ký' if signed else f'Phiên bản {version}'
        name = escape(name)
        group = files if signed or version == row['version'] else older
        group.append(f'''<li><div><strong>{name}</strong><small>{description}</small></div>
<div class="attachment-links"><a href="{url}?preview=1" aria-label="Xem trước {name}">Xem trước</a>
<a href="{url}" aria-label="Tải xuống {name}" download>Tải xuống</a></div></li>''')
    content = f'<ul class="document-file-list">{"".join(files)}</ul>' if files else '<p class="subtle">Phiên bản hiện tại chưa có tệp.</p>'
    if older:
        content += (f'<details class="action-panel"><summary>Tệp phiên bản cũ ({len(older)})</summary>'
                    f'<ul class="document-file-list">{"".join(older)}</ul></details>')
    return f'<section class="panel" id="document-files"><h2 class="document-section-heading">Tệp hồ sơ</h2>{content}</section>'


def detail(db, user, row, csrf, access, values=None):
    identity = row['id']
    path = f'{URL}/{identity}'
    values = values or {}
    if user[0] == row['author']:
        box, back = 'mine', 'Hồ sơ tôi trình'
    elif 'attach_signed' in submissions.actions(row, user):
        box, back = 'approved_content', 'Đã duyệt nội dung'
    elif user[0] in (row['reviewer'], row['signer']):
        box, back = 'review', 'Chờ tôi duyệt/ký'
    else:
        box, back = 'overview', 'Theo dõi hồ sơ'
    department = DEPARTMENTS.get(row['department'], 'Chưa phân phòng')
    names = {person[0]: person[3] or person[0] for person in submissions.people(db)}
    display = lambda username: names.get(username, username)
    legal_title = submissions.legal_choices(db, access).get(row['legal'])
    source = f'<a href="{LEGAL_URL}/{row["legal"]}">{escape(legal_title)}</a>' if legal_title else ''
    if row['procurement']:
        source += f' <a href="/procurement-requests/{row["procurement"]}">Đề xuất mua/sửa liên quan</a>'
    facts = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in (
        ('Loại hồ sơ', submissions.KINDS[row['kind']]), ('Người trình', display(row['author'])), ('Phòng ban', department),
        ('Người duyệt', display(row['reviewer'])), ('Người ký', display(row['signer'])),
        ('Đối tác', row['partner']), ('Số hợp đồng hoặc văn bản', row['number']),
        ('Ngày hiệu lực', date.fromisoformat(row['effective']).strftime('%d/%m/%Y') if row['effective'] else ''),
        ('Ngày hết hiệu lực', date.fromisoformat(row['expires']).strftime('%d/%m/%Y') if row['expires'] else ''),
    ) if value)
    events = db.execute("""SELECT version,actor,action,note,created_at FROM document_submission_events
                         WHERE submission=? ORDER BY id DESC""", (identity,)).fetchall()
    history = []
    for version, actor, action, note, stamp in events:
        message = f'<p class="record-text">{escape(note)}</p>' if note else ''
        history.append(f'<li><strong>{submissions.EVENTS[action]} · {escape(display(actor))}</strong>'
                       f'<small>Phiên bản {version} · {discussion_time(stamp)}</small>{message}</li>')
    state = row['state']
    problem = {'returned': ('return', 'Nội dung cần bổ sung'), 'rejected': ('reject', 'Lý do từ chối')}.get(state)
    reason = ''
    if problem:
        note = next((note for _, _, action, note, _ in events if action == problem[0]), '')
        if note:
            reason = f'<section class="document-return-note"><h2>{problem[1]}</h2><p class="record-text">{escape(note)}</p></section>'
    owner = ACTIVE_HANDLERS.get(state)
    next_person = display(row[owner]) if owner else ''
    next_markup = f'<div><dt>Đang chờ</dt><dd>{escape(next_person)}</dd></div>' if next_person else ''
    due = row['due']
    late = due and owner and due < today()
    overdue = ' class="document-overdue"' if late else ''
    due_label = 'Hạn xử lý · Quá hạn' if late else 'Hạn xử lý'
    deadline = f'<div{overdue}><dt>{due_label}</dt><dd>{date.fromisoformat(due):%d/%m/%Y}</dd></div>' if due else ''
    labels = f'<dl class="document-heading-facts">{next_markup}{deadline}</dl>' if next_markup or deadline else ''
    allowed = submissions.actions(row, user)
    editing = 'submit' in allowed
    edit = ' document-detail-edit' if editing else ''
    description = f'<p class="record-text">{escape(row["description"])}</p>' if row['description'] else ''
    references = f'<div class="document-source-links">{source}</div>' if source else ''
    summary = (f'<section class="panel document-detail-summary"><h2 class="document-section-heading">Thông tin hồ sơ</h2>'
               f'{description}<dl class="profile-fields document-fact-list">{facts}</dl>{references}</section>')
    sidebar = document_files(db, row, path)
    if editing:
        heading = 'Bổ sung hồ sơ' if state == 'returned' else 'Chỉnh bản nháp'
        editor = values if values.get('action') in ('save', 'submit') else dict(row)
        summary = (f'<section class="document-editor" id="document-actions"><h2 class="document-section-heading">{heading}</h2>'
                   f'{document_form(db, user, csrf, path, row["department"], editor, access, row)}</section>' + summary)
    else:
        sidebar = action_controls(db, row, csrf, path, allowed, values) + sidebar
    next_action = next((label for key, label in (
        ('submit', 'Cập nhật hồ sơ'), ('review', 'Xem và duyệt'),
        ('approve_content', 'Duyệt nội dung hoặc ký' if 'sign' in allowed else 'Duyệt nội dung'),
        ('sign', 'Xác nhận đã ký'), ('attach_signed', 'Bổ sung bản đã ký'),
        ('assign', 'Đổi người xử lý')) if key in allowed), 'Xử lý hồ sơ')
    action_link = f'<a class="button" href="#document-actions">{next_action}</a>' if allowed else ''
    return f"""<div class="document-submissions-page document-submissions-detail{edit}">
<header class="page-intro document-page-heading"><a class="back-link" href="{URL}?box={box}">← {back}</a>
<p>HS-{identity:06d} · Phiên bản {row['version']}</p><h1>{escape(row['title'])}</h1>
<span class="document-state" data-state="{state}">{submissions.STATES[state]}</span>{labels}
<div class="document-page-actions">{action_link}<a class="button secondary" href="#document-files">Xem tệp hồ sơ</a></div></header>
{document_steps(row)}{reason}
<div class="document-detail-layout"><div class="document-detail-main">{summary}</div>
<aside class="document-detail-sidebar" aria-label="Thao tác và tệp hồ sơ">{sidebar}</aside></div>
<details class="panel document-history"><summary>Lịch sử xử lý ({len(events)})</summary><ul>{''.join(history)}</ul></details></div>"""


def notice_panel(db, user, csrf):
    items = ''.join(f'<li><form method="post" action="/notifications">{hidden("csrf", csrf)}'
                    f'{hidden("document_event", event)}<button class="notice-open" name="action" value="open_document">'
                    f'{submissions.EVENTS[action]} · {escape(title)}</button></form></li>'
                    for event, _, title, action in submissions.notices(db, user))
    return f'<section class="panel"><h2>Hồ sơ trình</h2><ul>{items}</ul></section>' if items else ''
