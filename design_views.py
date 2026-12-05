from html import escape

from auth import DEPARTMENTS
from design_requests import (
    ACTION_LABELS, CATEGORIES, DESIGN_URL, PRIORITIES, STATES, TEXT_FIELDS, TYPES,
    UNREAD_NOTICE, assigned_reviewers, can_review, directory, pending_review, visible_designs,
)
from quotation_views import text_area, text_input


def choices(label, name, options, value='', *, empty=''):
    prompt = f'<option value="">{empty}</option>' if empty else ''
    items = ''.join(f'<option value="{escape(str(key))}"{" selected" if str(key) == str(value) else ""}>{escape(text)}</option>'
                    for key, text in options.items())
    return f'<label>{label}<select name="{name}" required>{prompt}{items}</select></label>'


def fields_for(keys, values):
    return ''.join(
        text_area(key, TEXT_FIELDS[key][0], values.get(key, ''), limit=TEXT_FIELDS[key][1], required=False)
        if key == 'label_copy' else
        text_input(key, TEXT_FIELDS[key][0], values.get(key, ''), limit=TEXT_FIELDS[key][1], required=False)
        for key in keys
    )


def design_form(db, scope, csrf, values):
    types = TYPES if scope['customer'] else {'internal': TYPES['internal']}
    clients = ''
    if scope['customer']:
        names = {identity: f'KH-{identity:06d} · {name}' for identity, name in db.execute(
            'SELECT id,name FROM customers ORDER BY name,id'
        )}
        clients = f"""<fieldset data-design-kind="customer"><legend>Khách hàng và dự án</legend>
<div class="profile-fields">
{choices('Khách hàng từ CRM', 'customer_id', names, values.get('customer_id',''), empty='Chọn khách hàng')}
{choices('Kinh doanh phụ trách', 'sales', directory(db,'sales'), values.get('sales',scope['actor']), empty='Chọn nhân viên')}
{text_input('plan_id','Mã số kế hoạch sản xuất',values.get('plan_id',''),limit=18,required=False)}
{text_input('customer_due','Ngày cần khách chốt',values.get('customer_due',''),kind='date',required=False)}</div></fieldset>"""
    package = fields_for(('package_level', 'dimensions', 'label_copy', 'ra_ref'), values)
    return f"""<header class="page-intro"><a class="back-link" href="/module/design">← Yêu cầu thiết kế</a>
<h1>Tạo yêu cầu thiết kế</h1><p>Chọn loại và hạng mục để nhập thông tin phù hợp.</p></header>
<section class="panel"><form method="post" action="{DESIGN_URL}/new" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}">
<div class="profile-fields">
{choices('Loại yêu cầu','kind',types,values.get('kind','internal'))}
{choices('Hạng mục','category',CATEGORIES,values.get('category',''),empty='Chọn hạng mục')}
{choices('Mức ưu tiên','priority',PRIORITIES,values.get('priority','normal'))}
{text_input('due','Hạn cần',values.get('due',''),kind='date')}</div>
{text_input('title','Tên yêu cầu',values.get('title',''),limit=180)}
{text_area('description','Mô tả yêu cầu',values.get('description',''),limit=3000)}
<div class="profile-fields">{fields_for(('purpose','project','product'),values)}</div>
<div data-design-kind="internal">{fields_for(('channel',),values)}</div>{clients}
<fieldset data-design-category="packaging"><legend>Bao bì và nhãn</legend>
<div class="profile-fields">{package}
{text_input('print_due','Ngày bàn giao file in',values.get('print_due',''),kind='date',required=False)}</div></fieldset>
<label>Tệp tham chiếu (tối đa 10 MB)<input type="file" name="attachment"></label>
<button>Gửi yêu cầu</button></form></section><script defer src="/design-requests.js"></script>"""


def review_label(db, step):
    if not step:
        return '—'
    if not step['reviewer']:
        return 'RA'
    person = db.execute("SELECT COALESCE(NULLIF(full_name,''), username) FROM users WHERE username=?",
                        (step['reviewer'],)).fetchone()
    label = {'ra': 'RA', 'customer': 'Kinh doanh xác nhận khách hàng', 'internal': 'Người yêu cầu'}.get(step['kind'])
    name = person[0] if person else step['reviewer']
    return f'{label} · {name}' if label else name


def design_index(db, scope):
    cards = []
    for request in visible_designs(db, scope):
        identity = request['id']
        step = pending_review(db, request) if request['state'] == 'review' else None
        owner = request['owner_name'] or 'Chưa phân công'
        business = request['customer'] or DEPARTMENTS.get(request['department'], 'Nội bộ')
        wait = f'<small>Chờ {escape(review_label(db, step))}</small>' if step else ''
        cards.append(f"""<a class="work-row" href="{DESIGN_URL}/{identity}">
<span>TK-{identity:06d}</span><strong>{escape(request['title'])}<small>{escape(business)} · {escape(owner)}</small></strong>
<span>{STATES[request['state']]} · {escape(request['due'])}{wait}</span></a>""")
    previous = ''
    if scope['design']:
        rows = ''.join(f'<li><a href="/records/design/{identity}">{escape(title)}</a></li>'
                       for identity, title in db.execute(
                           "SELECT id,title FROM work_records WHERE module='design' ORDER BY id DESC"
                       ))
        if rows:
            previous = f'<details class="panel"><summary>Hồ sơ thiết kế đã có</summary><ul>{rows}</ul></details>'
    return f"""<header class="operations-heading"><div><h1>Thiết kế bao bì</h1>
<p>Yêu cầu nội bộ và thiết kế cho khách hàng.</p></div>
<a class="planning-primary" href="{DESIGN_URL}/new">Tạo yêu cầu thiết kế</a></header>
<section class="panel"><div class="panel-heading"><h2>Yêu cầu thiết kế</h2><span class="tag">{len(cards)} yêu cầu</span></div>
{''.join(cards) or '<p>Chưa có yêu cầu thiết kế.</p>'}</section>{previous}"""


def design_notice_inbox(db, scope, csrf):
    entries = ''.join(
        f'<li><strong>TK-{identity:06d} · {escape(title)}</strong><span>Chờ duyệt phiên bản V{version}</span>'
        '<form method="post" action="/notifications/design">'
        f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="event" value="{event}">'
        '<button class="notice-open">Mở yêu cầu</button></form></li>'
        for event, identity, title, version in db.execute(
            'SELECT e.id,d.id,d.title,d.version ' + UNREAD_NOTICE + ' ORDER BY e.id DESC', scope,
        )
    )
    return f'<section class="panel"><h2>Thiết kế chờ duyệt</h2><ul>{entries}</ul></section>' if entries else ''


def design_detail(db, scope, request, csrf):
    identity, state, version = request['id'], request['state'], request['version']
    path = f'{DESIGN_URL}/{identity}'
    hidden = (f'<input type="hidden" name="csrf" value="{csrf}">'
              f'<input type="hidden" name="revision" value="{request["revision"]}">')

    def form(action, contents='', *, multipart=False):
        encoding = ' enctype="multipart/form-data"' if multipart else ''
        return (f'<form method="post" action="{path}"{encoding}>{hidden}{contents}'
                f'<button name="action" value="{action}">{ACTION_LABELS[action]}</button></form>')

    step = pending_review(db, request) if state == 'review' else None
    reviewers = assigned_reviewers(db, identity)
    editable = scope['design'] and state in ('waiting', 'doing', 'changes')
    configuration = []
    for actor, name, *_ in reviewers:
        selection = f'<input type="hidden" name="reviewer" value="{escape(actor)}">'
        remove = form('remove_reviewer', selection) if editable else ''
        configuration.append(f'<li>{escape(name)}{remove}</li>')
    approval = ''
    if can_review(scope, step):
        note = '<label>Phản hồi / Ghi chú<textarea name="note" rows="3" maxlength="2000"></textarea></label>'
        approval = (f'<section class="panel"><h2>Duyệt phiên bản V{version}</h2>'
                    + ('<p>Ghi nhận xác nhận của khách hàng trước khi duyệt.</p>' if step['kind'] == 'customer' else '')
                    + f'<form method="post" action="{path}">{hidden}{note}<div class="filters">'
                      '<button name="action" value="approve">Duyệt phiên bản</button>'
                      '<button name="action" value="changes">Yêu cầu chỉnh sửa</button></div></form></section>')
    work = ''
    if editable:
        staff = directory(db, 'design')
        staff.setdefault(scope['actor'], directory(db).get(scope['actor'], scope['actor']))
        work = form('assign', choices('Người phụ trách','owner',staff,request['owner'],empty='Chọn nhân viên'))
        candidates = {actor: f'{name} · {actor}' if name != actor else name for actor, name in directory(db).items()
                      if actor not in {request['owner'], *(item[0] for item in reviewers)}}
        work += form('add_reviewer', choices('Chọn đích danh người duyệt','reviewer',candidates,empty='Chọn người duyệt')) if candidates else ''
        if request['owner']:
            work += form('version', '<label>Tệp thiết kế (tối đa 10 MB)<input type="file" name="attachment" required></label>'
                         + text_area('note','Mô tả phiên bản',required=False),multipart=True)
    elif scope['design'] and state == 'approved':
        work = form('hand', text_area('note', 'Ghi chú bàn giao', required=False))
    spec = ''
    if (scope['design'] or request['requester'] == scope['actor']) and state in ('waiting','doing','changes'):
        opts = fields_for(TEXT_FIELDS, dict(request)) if request['category'] == 'packaging' else (
            fields_for(('purpose','project','product','channel'), dict(request))
        )
        if request['category'] == 'packaging':
            opts += text_input('print_due','Ngày bàn giao file in',request['print_due'],kind='date',required=False)
        spec = f'<details><summary>Bổ sung thông số</summary>{form("brief", f"<div class=profile-fields>{opts}</div>")}</details>'
    details = ''.join(f'<div><dt>{label}</dt><dd class="record-text">{escape(str(value))}</dd></div>'
                      for label, value in [
                          ('Khách hàng / Phòng ban', request['customer'] or DEPARTMENTS.get(request['department'], 'Nội bộ')),
                          ('Người yêu cầu', request['requester_name']), ('Người phụ trách', request['owner_name']),
                          ('Hạn cần',request['due']), ('Mức ưu tiên',PRIORITIES[request['priority']]),
                          ('Kinh doanh phụ trách', directory(db,'sales').get(request['sales'],request['sales'])),
                          ('Ngày cần khách chốt',request['customer_due']),('Ngày bàn giao file in',request['print_due']),
                          ('Kế hoạch sản xuất', f'KHSX-{request["plan_id"]:06d}' if request['plan_id'] else ''),
                          *((label, request[key]) for key, (label, _) in TEXT_FIELDS.items()),
                      ] if value)
    reference = f'<a href="{path}/files/0">{escape(request["reference_name"])}</a>' if request['reference_name'] else ''
    versions = ''.join(
        f'<li><strong>V{number} · <a href="{path}/files/{number}">{escape(filename)}</a></strong>'
        f'<small>{escape(author)} · {escape(created)}</small><p class="record-text">{escape(note)}</p></li>'
        for number, filename, author, note, created in db.execute("""
            SELECT number,filename,author,note,created_at FROM design_versions WHERE request_id=? ORDER BY number DESC
        """, (identity,))
    )
    events = ''.join(
        f'<li><strong>{ACTION_LABELS[action]}{f" · V{number}" if number else ""} · {escape(actor)}</strong>'
        f'<small>{escape(created)}</small><p class="record-text">{escape(note)}</p></li>'
        for number, actor, action, note, created in db.execute("""
            SELECT version,actor,action,note,created_at FROM design_events WHERE request_id=? ORDER BY id DESC
        """, (identity,))
    )
    comments = form('comment', text_area('note','Góp ý')) if state != 'handed' else ''
    queue = f'<p>Đang chờ {escape(review_label(db,step))} duyệt V{version}.</p>' if step else ''
    workflow = (f'<section class="panel"><h2>Người duyệt bổ sung và xử lý</h2><ul>{"".join(configuration)}</ul>{work}</section>'
                if configuration or work else '')
    return f"""<header class="page-intro"><a class="back-link" href="/module/design">← Yêu cầu thiết kế</a>
<h1>TK-{identity:06d} · {escape(request['title'])}</h1>
<p>{TYPES[request['kind']]} · {CATEGORIES[request['category']]} · {STATES[state]}</p></header>
<section class="panel"><h2>Thông tin yêu cầu</h2>{queue}<dl class="profile-fields">{details}</dl>
<p class="record-text">{escape(request['description'])}</p>{reference}{spec}</section>
{approval}{workflow}<section class="panel"><h2>Phiên bản thiết kế</h2><ul>{versions or '<li>Chưa có phiên bản.</li>'}</ul></section>
<section class="panel"><h2>Góp ý và lịch sử</h2>{comments}<ul>{events}</ul></section>"""
