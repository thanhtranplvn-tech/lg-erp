from html import escape
from secrets import token_hex

import delivery_requests as requests
import delivery_control
import quality
from auth import DEPARTMENTS
from deliveries import ACTIONS, URL, actions, available, rows, state_label
from products import today
from so_tracking import financials
from workplace import TASK_STATES
from workplace_views import assignee_picker, department_select, participants_picker


def money(amount):
    return f'{amount:,}'.replace(',', '.') + ' đ'


def day(value):
    return '/'.join(value.split('-')[::-1])


def delivery_header(history):
    archive = '<a href="/module/delivery">Lịch sử giao hàng →</a>' if history else ''
    return f'<header class="page-intro dispatch-heading"><h1>Điều phối giao hàng</h1>{archive}</header>'


def request_panel(db, actor, teams, can_create):
    cards = ''.join(
        f'<a class="delivery-card" href="/workplace/{task}"><strong>{escape(title)}</strong>'
        f'<span>{escape(owner or DEPARTMENTS[team])}</span><span>{day(due)}</span>'
        f'<b>{TASK_STATES[state]}</b></a>'
        for task, title, due, state, owner, team in requests.active(db, actor, teams))
    create = (f'<a class="button" href="{requests.URL}">+ Tạo yêu cầu giao nhận</a>'
              if can_create else '')
    if not cards and not create:
        return ''
    return f"""<section class="panel delivery-start"><h2>Giao nhận và phối hợp</h2>
<p>Nhận nguyên liệu, bao bì hoặc chuyển mẫu. Không cần lô sản xuất và không thay đổi tồn kho.</p>
{create}
{cards}
<a href="/workplace/sent">Xem các việc tôi đã giao</a></section>"""


def request_form(db, actor, scope, csrf, fields, error, back):
    def value(key):
        return escape(fields.get(key, ''))
    kind = fields.get('kind', 'materials')
    choices = ''.join(f'<option value="{key}"{" selected" if key == kind else ""}>{label}</option>'
                      for key, label in requests.KINDS.items())
    team = fields.get('department', 'planning')
    primary = assignee_picker(db, scope, selected=(fields.get('assignee', ''), team),
                              label='Người phụ trách chính', excluded=(actor,))
    selected = [(key.partition('_')[2], '', key.partition('_')[0], 0, 0)
                for key, flag in fields.items() if key.startswith(('collaborator_', 'watcher_')) and flag == '1']
    people = participants_picker(db, scope, participants=selected, excluded=(actor,), creating=True)
    notice = f'<p role="alert" class="alert">{escape(error)} Nếu có tệp, vui lòng chọn lại.</p>' if error else ''
    source = (f'<p>Đã lấy thông tin từ HS-{value("record").zfill(4)}. Kiểm tra lại loại yêu cầu, hạn và người nhận.</p>'
              if fields.get('record') else '')
    token = token_hex(16)
    return f"""<header class="page-intro"><a class="back-link" href="{back}">← Giao hàng</a>
<h1>Tạo yêu cầu giao nhận</h1><p>Không cần lô sản xuất. Để xuất thành phẩm, lập phiếu giao theo lô đã xuất xưởng.</p></header>
{notice}<form class="receiving-form" method="post" action="{requests.URL}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="token" value="{token}">
<input type="hidden" name="record" value="{value('record')}">
<section class="panel"><h2>1. Thông tin giao nhận</h2>{source}
<div class="receiving-grid"><label>Loại yêu cầu<select name="kind">{choices}</select></label>
<label>Hạn xử lý<input type="date" required name="due" value="{value('due')}"></label></div>
<label>Hàng hóa / nội dung cần xử lý<input required name="title" maxlength="180" placeholder="VD: Nhận nguyên liệu ALA và Green Coffee" value="{value('title')}"></label>
<div class="receiving-grid">
<label>Khách hàng / dự án<input name="project" maxlength="120" value="{value('project')}"></label>
<label>Số lượng và đơn vị<input name="quantity" maxlength="200" placeholder="VD: 2 kiện, mỗi kiện 5 kg" value="{value('quantity')}"></label>
<label>Địa điểm<input name="location" maxlength="240" value="{value('location')}"></label>
<label>Người liên hệ và điện thoại<input name="contact" maxlength="160" value="{value('contact')}"></label></div>
<label>Ghi chú<textarea name="description" rows="3" maxlength="3000" placeholder="Giờ hẹn, số lô hoặc lưu ý khi nhận">{value('description')}</textarea></label>
<label>Tài liệu kèm theo (nếu có, tối đa 10 MB)<input type="file" name="attachment"></label></section>
<section class="panel"><h2>2. Gửi đến</h2>
<div class="receiving-grid"><label>Phòng tiếp nhận<select name="department" required>{department_select(selected=team)}</select></label>
{primary}</div>
<p class="subtle">{'Chọn người phụ trách để báo trực tiếp. ' if primary else ''}Khi chưa chỉ định người, các thành viên có quyền nhận việc trong phòng sẽ nhận thông báo.</p>
{people}<div class="recipient-summary" role="status" hidden></div><button>Gửi yêu cầu và thông báo</button></section></form>
<script defer src="/workplace-assignment.js"></script>"""


def task_context(db, task, allowed):
    row = db.execute('SELECT kind, source_record FROM delivery_requests WHERE task_id=?', (task,)).fetchone()
    if not row:
        return ''
    kind, record = row
    links = '<a href="/deliveries">Điều phối giao hàng</a>' if 'delivery-approval' in allowed else ''
    if record and 'delivery' in allowed:
        links += f' <a href="/records/delivery/{record}">HS-{record:04d}</a>'
    return f'<p class="delivery-note">{requests.KINDS[kind]} · Việc này không tự nhập hoặc xuất kho. {links}</p>'


def index(db, scope, requests_panel='', *, history=False):
    waiting, others, closed = [], [], []
    for r in rows(db, scope):
        verify = 'verify_receipt' in actions(scope,r)
        target = closed if r['state'] in ('done','cancelled','recovered') and not verify else waiting if actions(scope, r) else others
        target.append(f'<a class="delivery-card" href="{URL}/{r["id"]}"><strong>GH-{r["id"]:06d} · '
                      f'{escape(r["customer"])}</strong><span>{escape(r["product"])} · {escape(r["lot_code"])}'
                      f' · {r["quantity"]} {escape(r["unit"])}</span><span>{day(r["due"])}</span>'
                      f'<b>{ACTIONS["verify_receipt"] if verify else state_label(r)}</b></a>')
    create = ''
    if scope['sales']:
        lots = ''.join(f'<a class="delivery-card" href="{URL}/new/{lot}"><strong>{escape(customer)}</strong>'
                       f'<span>{escape(product)} · {escape(code)}</span><span>Còn {qty} {escape(unit)}</span>'
                       '<b>+ Lập phiếu giao</b></a>' for lot, customer, product, code, unit, qty in available(db, scope))
        create = ('<section class="panel" id="delivery-lots"><h2>Giao thành phẩm theo lô</h2>' +
                  (lots or '<p>Chưa có lô mới đủ điều kiện giao. Chỉ hiện lô đã được QA duyệt xuất xưởng, còn hạn, '
                   'còn số lượng và chưa có phiếu giao đang mở. Kiểm tra người phụ trách khách trên CRM '
                   'nếu lô đã sẵn sàng.</p>') + '</section>')
    else:
        create = ('<section class="panel"><h2>Giao thành phẩm theo lô</h2>'
                  '<p>Kinh doanh phụ trách khách lập phiếu giao thành phẩm sau khi QA duyệt xuất xưởng.</p></section>')
    monitoring = (f'<section class="panel"><h2>Đang theo dõi · {len(others)}</h2>{"".join(others)}</section>'
                  if others else '')
    inbox = (f'<section class="panel"><h2>Chờ tôi xử lý · {len(waiting)}</h2>{"".join(waiting)}</section>'
             if waiting else '')
    return f"""{delivery_header(history)}{inbox}
<div class="delivery-choices">{requests_panel}{create}</div>
{monitoring}
<details class="panel"><summary>Đã kết thúc · {len(closed)}</summary>{''.join(closed)}</details>"""


def controls(path, csrf, action, row, fields):
    def entry(key, label, *, kind='text', default='', extra='', limit=120):
        raw = fields.get(key, row.get(key, default))
        value = escape(str(raw if raw is not None else ''))
        return (f'<label>{label}<input type="{kind}" name="{key}" value="{value}" maxlength="{limit}" '
                f'required {extra}></label>')
    body = ''
    if action in ('create', 'resubmit'):
        body = (entry('quantity','Số lượng giao',kind='number',extra='min="1" step="1"') +
                entry('due','Ngày giao dự kiến',kind='date',extra=f'min="{today()}"') +
                entry('recipient','Người nhận') + entry('phone','Điện thoại',kind='tel',limit=40) +
                entry('address','Địa chỉ giao hàng',limit=500))
    if action in ('finance', 'reconcile'):
        readonly = 'readonly' if action == 'reconcile' else ''
        terms = fields.get('terms', row.get('terms'))
        body = (entry('contract','Số hợp đồng',extra=readonly) +
                entry('amount','Giá trị hợp đồng (đ)',extra='inputmode="numeric" '+readonly) +
                entry('paid','Lũy kế đã thu của hợp đồng (đ)',extra='inputmode="numeric"') +
                entry('overdue','Nợ cũ quá hạn ngoài hợp đồng (đ)',extra='inputmode="numeric"') +
                '<label>Điều kiện thanh toán<select name="terms" required><option value="">Chọn kết quả</option>'
                + ''.join(f'<option value="{k}"{" selected" if k == terms else ""}>{text}</option>'
                          for k,text in (('ok','Đạt điều kiện'),('exception','Chưa đạt điều kiện'))) + '</select></label>'
                '<small>Nhập lũy kế theo chứng từ, kể cả khi giao nhiều đợt. Không cộng lại các kỳ trước.</small>')
    if action == 'ship':
        body = entry('dispatch_ref','Số phiếu xuất kho') + '<small>Xuất đúng lô và số lượng đã duyệt trên phiếu.</small>'
    if action == 'handover':
        body = ('<label>Số biên bản<input name="proof_ref" maxlength="160"></label>'
                '<label>Hoặc đính kèm biên bản · tối đa 10 MB<input type="file" name="attachment"></label>')
    if action == 'recover':
        choices = ''.join(f'<option value="{kind}"{" selected" if fields.get("recovery_kind")==kind else ""}>{name}</option>'
                          for kind,name in delivery_control.RECOVERY_KINDS.items())
        body = ('<label>Nguồn hàng thu hồi<select required name="recovery_kind">'
                '<option value="">Chọn nguồn</option>' + choices + '</select></label>' +
                entry('recovered_on','Ngày Kho thực nhận lại',kind='date',
                      extra=f'min="{row["dispatched_on"]}" max="{today()}"') +
                entry('recovery_quantity','Số lượng đã nhận lại',kind='number',
                      extra=f'min="1" max="{delivery_control.outside_warehouse(row)}"') +
                entry('recovery_ref','Số biên bản thu hồi') +
                '<small>Ghi riêng từng chứng từ. Hàng thu hồi cần cách ly và làm thủ tục nhập kho riêng. '
                'Kế toán sẽ đối chiếu lại trước khi QA chốt.</small>')
    if action == 'resolve_qa':
        body = '<p>Đã đối chiếu đủ số lượng. Ghi căn cứ xử lý và số chứng từ trước khi kết thúc phiếu.</p>'
    if action in ('confirm','verify_receipt'):
        remaining = delivery_control.pending(row)
        default = '' if row.get('qa_pending') else remaining
        body = (entry('received_on','Ngày khách thực nhận',kind='date',
                      extra=f'min="{row["dispatched_on"]}" max="{today()}"') +
                entry('received_quantity','Thực nhận lần này',kind='number',default=default,extra=f'min="1" max="{remaining}"') +
                entry('receipt_ref','Mã chứng từ nhận hàng',default=row['proof_ref'] if not row['received'] else '') +
                '<small>Nhận thiếu thì ghi số thực nhận và lý do. Phần còn lại tiếp tục chờ xác nhận.</small>')
    qa_pending = row.get('qa_pending')
    required = delivery_control.requires_note(action, qa_pending)
    title = ACTIONS[action]
    if qa_pending:
        body += f'<input type="hidden" name="qa_revision" value="{row["current_revision"]}">'
        if action == 'handover':
            title = 'Ghi biên bản đã bàn giao thực tế'
        if action in ('handover','confirm'):
            body = '<p>Chỉ ghi sự việc đã xảy ra theo chứng từ. Phiếu vẫn chờ QA đối chiếu.</p>' + body
    upload = ' enctype="multipart/form-data"' if action == 'handover' else ''
    form = f"""<form method="post" action="{path}"{upload}><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="revision" value="{row.get('revision', 0)}"><input type="hidden" name="action" value="{action}">
<div class="profile-fields">{body}</div><label>{'Lý do bắt buộc' if required else 'Ghi chú (nếu có)'}
<textarea rows="2" name="note" maxlength="1500"{' required' if required else ''}>{escape(fields.get('note',''))}</textarea></label>
<button>{title}</button></form>"""
    if action in ('hold','return','cancel','recover'):
        return f'<details class="action-panel"{" open" if fields else ""}><summary>{title}</summary>{form}</details>'
    return form


def page(db, scope, new, identity, csrf, fields, error):
    if not identity:
        return index(db, scope)
    history = summary = ''
    if new:
        lot = next((item for item in available(db, scope) if str(item[0]) == identity), None)
        if not lot:
            raise LookupError
        _, customer, product, code, unit, available_qty = lot
        r, choices, title, path = {}, ('create',), 'Đề nghị giao hàng', f'{URL}/new/{identity}'
        quantity = f'Còn {available_qty} {escape(unit)}'
    else:
        match = rows(db, scope, identity).fetchone()
        if not match:
            raise LookupError
        r = dict(match)
        choices = actions(scope, r)
        customer, product, code = r['customer'], r['product'], r['lot_code']
        title, path = f'GH-{r["id"]:06d} · {state_label(r)}', f'{URL}/{identity}'
        quantity = f'{r["quantity"]} {escape(r["unit"])} · Hẹn giao {day(r["due"])}'
        summary = (f'<section class="panel"><h2>Thông tin giao hàng</h2><p>{escape(r["recipient"])} · '
                   f'{escape(r["phone"])} · {escape(r["address"])}</p><p>Lệnh {escape(r["code"])}'
                   f' · Hạn dùng {day(r["expiry"])} · Người lập {escape(r["author"])}</p>')
        if r['reference']:
            summary += '<p>Phiếu xuất ' + escape(r['reference']) + '</p>'
            summary += (f'<p>Đã xuất {r["quantity"]} · Khách đã nhận {r["received"]} · '
                        f'Chờ xác nhận {delivery_control.pending(r)} {escape(r["unit"])}</p>')
            if r['qa_pending'] or r['state'] == 'recovered':
                summary += (f'<p>Chặn trước khi giao {r["intercepted"]} · Thu hồi từ khách {r["recalled"]} · '
                            f'Khách còn giữ {r["received"]-r["recalled"]} {escape(r["unit"])}</p>')
            if r['qa_pending']:
                if r['status'] == 'rejected':
                    message = f'Dừng giao. Lô bị loại. Cần thu hồi thêm {delivery_control.outside_warehouse(r)} {escape(r["unit"])}.'
                elif r['status'] == 'released':
                    message = 'QA đã duyệt lại lô. Hoàn tất đối chiếu và trình QA chốt phiếu.'
                else:
                    message = f'Dừng giao. {quality.STATES[r["status"]][0]}. Liên hệ người vận chuyển và QA.'
                summary += f'<p role="alert" class="alert">{message}</p>'
        elif r['status'] != 'released' or r['expiry'] < today() or r['current_revision'] != r['lot_revision']:
            summary += '<p class="alert">Lô cần QA kiểm tra lại trước khi xuất.</p>'
        elif r['state'] in ('finance', 'director', 'warehouse'):
            summary += '<span class="tag">QA đã xác nhận lô</span>'
        if scope['qa'] or scope['warehouse'] or scope['admin']:
            summary += f'<a href="/records/quality-lots/{r["lot"]}">Mở hồ sơ lô</a>'
        summary += '</section>'
        finance = scope['finance'] or scope['director'] or scope['admin']
        if finance and r['po_id']:
            ledger = financials(db, r['po_id'])
            amount = ledger['total']
            seen = money(amount) if amount is not None else 'Chưa chốt'
            summary += (f'<section class="panel"><strong>Đơn bán hàng SO-{r["po_id"]:06d}</strong>'
                        f'<p>Giá trị {seen} · Thu lũy kế {money(ledger["received"])} (đã gồm cọc)</p>')
            if r['amount'] and ((amount is not None and amount != r['amount']) or r['paid'] != ledger['received']):
                summary += '<p class="alert">Số liệu phiếu khác sổ đơn hàng. Kế toán cần đối chiếu lại phạm vi và chứng từ.</p>'
            summary += '</section>'
            if 'finance' in choices:
                r['amount'] = amount
                r['paid'] = ledger['received']
        if r['amount'] and finance and 'finance' not in choices:
            facts = (('Giá trị hợp đồng',r['amount']),('Đã thu',r['paid']),('Còn phải thu',r['amount']-r['paid']),
                     ('Nợ cũ quá hạn',r['overdue']))
            values = ''.join(f'<div>{label}<strong>{money(v)}</strong></div>' for label,v in facts)
            risks = []
            if r['terms'] != 'ok':
                risks.append('Chưa đạt điều kiện thanh toán.')
            if r['overdue']:
                risks.append('Còn nợ cũ quá hạn.')
            risk = '<p class="alert">' + ' '.join(risks) + '</p>' if risks else '<p>Đạt điều kiện thanh toán.</p>'
            summary += (f'<section class="panel"><h2>Hợp đồng {escape(r["contract"])}</h2>'
                        f'<div class="delivery-facts">{values}</div>{risk}</section>')
        steps = []
        for eid, who, act, note, filename, stamp in db.execute("""SELECT id,actor,action,note,filename,
                datetime(stamp,'+7 hours') FROM delivery_history WHERE delivery=? ORDER BY id DESC""", (identity,)):
            if not finance and act in ('finance','reconcile','except'):
                note = ''
            link = f'<a href="{path}/proof/{eid}">{escape(filename)}</a>' if filename else ''
            detail = f'<p class="record-text">{escape(note)}</p>' if note else ''
            steps.append(f'<li><strong>{ACTIONS[act]} · {escape(who)}</strong>'
                         f'<small> · {day(stamp[:10])} {stamp[11:16]}</small>{detail}{link}</li>')
        history = '<section class="panel"><h2>Lịch sử xử lý</h2><ol>' + ''.join(steps) + '</ol></section>'
    forms = ''.join(controls(path, csrf, action, r, fields if fields.get('action') == action else {}) for action in choices)
    if forms:
        forms = '<section class="panel delivery-actions"><h2>Xử lý phiếu</h2>' + forms + '</section>'
    warning = f'<p role="alert" class="alert">{escape(error)}</p>' if error else ''
    return f"""<a class="back-link" href="{URL}">← Điều phối giao hàng</a>{warning}
<header class="page-intro"><h1>{title}</h1><strong>{escape(customer)} · {escape(product)}</strong>
<p>Lô {escape(code)} · {quantity}</p></header>{summary}{forms}{history}"""
