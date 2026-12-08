from html import escape

from auth import DEPARTMENTS, is_ceo
import document_submissions as submissions
from file_views import attachment_links, batch_upload
from legal_documents import LEGAL_URL
from quotation_views import text_area, text_input


URL = submissions.URL


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(str(value))}">'


def select(name, label, options, current='', placeholder='Chọn', *, required=False):
    choices = ''.join(
        f'<option value="{escape(str(key))}"{" selected" if str(key) == str(current) else ""}>{escape(text)}</option>'
        for key, text in options
    )
    return f'<label>{label}<select name="{name}"{" required" if required else ""}><option value="">{placeholder}</option>{choices}</select></label>'


def name_options(people):
    return [(user[0], f'{user[3] or user[0]} · {DEPARTMENTS.get(user[4], user[0])}') for user in people]


def document_form(db, user, csrf, path, department, values, access, row=None):
    people = submissions.people(db)
    reviewers = name_options(person for person in people if submissions.can_review(person, department, 'contract'))
    signers = name_options(person for person in people if submissions.can_sign(person))
    kind = values.get('kind', 'document')
    open_legal = kind in submissions.CONTRACTS or values.get('legal') or values.get('partner')
    legal = submissions.legal_choices(db, access)
    link = select('legal', 'Tài liệu tham chiếu từ Hồ sơ pháp lý', legal.items(), values.get('legal') or '',
                  'Chọn nếu có') if legal else ''
    procurement = submissions.procurement_choices(db, user[0])
    source = select('procurement', 'Đề xuất mua/sửa liên quan', procurement.items(), values.get('procurement') or '',
                    'Chọn nếu có') if procurement else ''
    revision = hidden('revision', row['revision']) if row else ''
    draft = '<button name="action" value="save" class="secondary">Lưu nháp</button>' if not row or row['state'] == 'draft' else ''
    retained = '<p class="subtle">Để trống mục tệp để dùng tài liệu của phiên bản trước.</p>' if row else ''
    return f"""<form action="{path}" method="post" enctype="multipart/form-data" class="document-submit-form">
{hidden('csrf', csrf)}{revision}
<div class="profile-fields">{select('kind', 'Loại hồ sơ', submissions.KINDS.items(), kind, required=True)}
{text_input('title', 'Tên hồ sơ', values.get('title', ''))}
{text_input('due', 'Hạn cần xử lý', values.get('due', ''), kind='date', required=False)}</div>
{text_area('description', 'Nội dung và đề nghị xử lý', values.get('description', ''), limit=3500, required=False)}
<div class="profile-fields">
{select('reviewer', 'Người duyệt', reviewers, values.get('reviewer', ''), 'Chọn người duyệt')}
{select('signer', 'Người ký', signers, values.get('signer', ''), 'Chọn nếu cần ký')}</div>
<small class="subtle">Với hợp đồng hoặc phụ lục, nhập tên đối tác và chọn người ký. Có thể mời RA rà soát hồ sơ.</small>
<details class="action-panel"{' open' if open_legal else ''}><summary>Đối tác, số văn bản và hiệu lực</summary>
<div class="profile-fields">{text_input('partner', 'Đối tác hoặc bên ký', values.get('partner', ''), limit=180, required=False)}
{text_input('number', 'Số hợp đồng hoặc văn bản', values.get('number', ''), limit=100, required=False)}
{text_input('effective', 'Ngày hiệu lực', values.get('effective', ''), kind='date', required=False)}
{text_input('expires', 'Ngày hết hiệu lực', values.get('expires', ''), kind='date', required=False)}</div>{link}</details>
{source}{batch_upload('Tệp hồ sơ')}{retained}<div class="filters">
<button name="action" value="submit">Trình hồ sơ</button>{draft}</div></form>"""


def new_page(db, user, csrf, values, access):
    return (f'<header class="page-intro"><a href="{URL}">← Hồ sơ tôi trình</a><h1>Trình hồ sơ</h1></header>'
            f'<section class="panel">{document_form(db, user, csrf, URL + "/new", user[4], values, access)}</section>')


def row_markup(href, code, title, state):
    return (f'<a class="work-row" href="{escape(href)}"><span>{escape(code)}</span>'
            f'<strong>{escape(title)}</strong><span>{escape(state)}</span></a>')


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
        UNION ALL SELECT '/account/salary-advances','Ứng lương','Đề xuất ứng lương của tôi ('||count(*)||')','Nhân sự'
        FROM salary_advances WHERE applicant=:actor HAVING count(*)>0
    """, dict(actor=actor)).fetchall()


def index(db, user, box, access):
    box = box if box in ('mine', 'review', 'overview') else 'mine'
    oversight = user[1] == 'admin' or is_ceo(user)
    tabs = [('mine', 'Hồ sơ tôi trình'), ('review', 'Chờ tôi duyệt/ký')]
    if oversight:
        tabs.append(('overview', 'Theo dõi hồ sơ'))
    current = ' aria-current="page"'
    links = ''.join(f'<a class="tag" href="{URL}?box={key}"{current if key == box else ""}>{label}</a>'
                    for key, label in tabs)
    available = [
        row for row in submissions.rows(db, user)
        if (box == 'review' and set(submissions.actions(row, user)) & {'review', 'sign'})
        or (box == 'overview' and oversight) or (box == 'mine' and row['author'] == user[0])
    ]
    content = ''.join(row_markup(f'{URL}/{row["id"]}', f'HS-{row["id"]:06d}', row['title'], submissions.STATES[row['state']])
                      for row in available)
    related = ''.join(row_markup(*row) for row in own_requests(db, user[0])) if box == 'mine' else ''
    library = f'<a href="{LEGAL_URL}">Hồ sơ pháp lý</a>' if access else ''
    more = f'<section class="panel"><h2>Hồ sơ từ phân hệ khác</h2>{related}</section>' if related else ''
    return f"""<header class="page-intro"><h1>Trình hồ sơ</h1><div class="filters">
<a class="button" href="{URL}/new">Trình hồ sơ mới</a><a href="{URL}/new?kind=contract">Trình hợp đồng</a>{library}</div></header>
<nav class="filters" aria-label="Danh sách hồ sơ trình">{links}</nav>
<section class="panel">{content or '<p>Chưa có hồ sơ trong danh sách này.</p>'}</section>{more}"""


def action_controls(db, user, row, csrf, path, access, values):
    allowed = submissions.actions(row, user)
    if set(allowed) & {'save', 'submit'}:
        return f'<section class="panel"><h2>Bổ sung hồ sơ</h2>{document_form(db, user, csrf, path, row["department"], values, access, row)}</section>'
    forms = []
    for action in allowed:
        note = text_area('note', 'Lý do hoặc ghi chú', limit=2000, required=action in ('return', 'reject', 'assign'))
        fields = ''
        if action == 'sign':
            fields = '<label>Bản đã ký · tối đa 10 MB<input name="attachment" type="file" required></label>'
        elif action == 'assign':
            review = row['state'] == 'review'
            choices = name_options(person for person in submissions.people(db)
                                   if (submissions.can_review(person, row['department'], row['kind']) if review else submissions.can_sign(person)))
            fields = select('assignee', 'Người xử lý mới', choices, required=True)
        forms.append(f"""<details class="action-panel"{' open' if action in ('review', 'sign') else ''}>
<summary>{submissions.EVENTS[action]}</summary><form method="post" action="{path}" enctype="multipart/form-data">
{hidden('csrf', csrf)}{hidden('revision', row['revision'])}{hidden('action', action)}{fields}{note}
<button>{submissions.EVENTS[action]}</button></form></details>""")
    return f'<section class="panel"><h2>Xử lý hồ sơ</h2>{"".join(forms)}</section>' if forms else ''


def detail(db, user, row, csrf, access, values=None):
    identity = row['id']
    path = f'{URL}/{identity}'
    values = dict(row) if values is None else values
    department = DEPARTMENTS.get(row['department'], 'Chưa phân phòng')
    names = {person[0]: person[3] or person[0] for person in submissions.people(db)}
    display = lambda username: names.get(username, username)
    legal_title = submissions.legal_choices(db, access).get(row['legal'])
    source = f'<a href="{LEGAL_URL}/{row["legal"]}">{escape(legal_title)}</a>' if legal_title else ''
    if row['procurement']:
        source += f' <a href="/procurement-requests/{row["procurement"]}">Đề xuất mua/sửa liên quan</a>'
    facts = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in (
        ('Loại hồ sơ', submissions.KINDS[row['kind']]), ('Người trình', display(row['author'])), ('Phòng ban', department),
        ('Người duyệt', display(row['reviewer'])), ('Người ký', display(row['signer'])), ('Hạn xử lý', row['due']),
        ('Đối tác', row['partner']), ('Số hợp đồng hoặc văn bản', row['number']),
        ('Ngày hiệu lực', row['effective']), ('Ngày hết hiệu lực', row['expires']),
    ) if value)
    files = ''.join(f'<li><strong>{"Bản đã ký" if signed else f"Phiên bản {version}"}</strong>{attachment_links(path + f"/files/{key}", name)}</li>'
                    for key, version, name, signed in db.execute("""SELECT id,version,name,signed FROM document_submission_files
                        WHERE submission=? ORDER BY signed DESC,version DESC,id""", (identity,)))
    history = ''.join(f'<li><strong>{submissions.EVENTS[action]} · {escape(display(actor))}</strong>'
                      f'<small>Phiên bản {version} · {stamp} UTC</small><p class="record-text">{escape(note)}</p></li>'
                      for version, actor, action, note, stamp in db.execute("""SELECT version,actor,action,note,created_at
                          FROM document_submission_events WHERE submission=? ORDER BY id DESC""", (identity,)))
    return f"""<header class="page-intro"><a href="{URL}">← Hồ sơ trình</a>
<h1>HS-{identity:06d} · {escape(row['title'])}</h1><p>Phiên bản {row['version']} · {submissions.STATES[row['state']]}</p></header>
<section class="panel"><dl class="profile-fields">{facts}</dl><p class="record-text">{escape(row['description'])}</p>{source}</section>
{action_controls(db, user, row, csrf, path, access, values)}
<section class="panel"><h2>Tệp hồ sơ</h2>{f'<ul>{files}</ul>' if files else '<p>Chưa có tệp.</p>'}</section>
<section class="panel"><details class="action-panel"><summary>Lịch sử xử lý</summary><ul>{history}</ul></details></section>"""


def notice_panel(db, user, csrf):
    items = ''.join(f'<li><form method="post" action="/notifications">{hidden("csrf", csrf)}'
                    f'{hidden("document_event", event)}<button class="notice-open" name="action" value="open_document">'
                    f'{submissions.EVENTS[action]} · {escape(title)}</button></form></li>'
                    for event, _, title, action in submissions.notices(db, user))
    return f'<section class="panel"><h2>Hồ sơ trình</h2><ul>{items}</ul></section>' if items else ''
