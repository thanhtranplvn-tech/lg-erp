import json
from html import escape

from file_views import attachment_links
from supplier_payments import (ACTIONS, CHANGE_STATES, POST_URL, STATES, URL, actions_for, has_payment_reviewer,
                               obligation_summary, payment_rows, pending_change, proposal_check, read_id)


def money(value):
    return f'{value:,}'.replace(',', '.') + ' ₫'


def amount_fields(values):
    amount = escape(str(values.get('amount', '')))
    due = escape(values.get('due', ''))
    reason = escape(values.get('reason', ''))
    return f'''<div class="profile-fields">
<label>Số tiền đề nghị (đồng)<input name="amount" value="{amount}" inputmode="numeric" required maxlength="14"></label>
<label>Hạn thanh toán<input name="due" type="date" value="{due}" required></label></div>
<label>Nội dung thanh toán<textarea name="reason" maxlength="1500" required>{reason}</textarea></label>'''


def payment_form(db, csrf, values):
    links = {key: read_id(values.get(key, '')) for key in ('obligation', 'budget', 'procurement')}
    obligation = links['obligation']
    source = db.execute("""SELECT supplier,route FROM procurement_requests WHERE id=? AND state<>'draft'""",
                        (links['procurement'],)).fetchone() if links['procurement'] else None
    if source and source[1] == 'direct':
        raise ValueError('Khoản chi trực tiếp được xác nhận trên chính hồ sơ đề xuất.')
    hidden = ''.join(f'<input type="hidden" name="{key}" value="{value}">' for key, value in links.items() if value)
    if obligation:
        row = db.execute("""SELECT s.name,o.doc_ref,o.total FROM supplier_obligations o JOIN suppliers s ON s.id=o.supplier
                            WHERE o.id=?""", (obligation,)).fetchone()
        if not row:
            raise ValueError('Không tìm thấy chứng từ cần thanh toán.')
        name, doc, total = row
        paid, reserved = obligation_summary(db, obligation)
        fields = (f'<p><strong>{escape(name)}</strong> · {escape(doc)}</p>'
                  f'<p>Giá trị {money(total)} · Đã chi {money(paid)} · Còn được đề nghị {money(total - reserved)}</p>')
    else:
        supplier = read_id(values.get('supplier', ''))
        if source and not supplier:
            supplier = source[0]
        suppliers = db.execute("""SELECT s.id,s.name FROM suppliers s WHERE (? IS NULL OR EXISTS(
                SELECT 1 FROM purchase_budget_suppliers bs WHERE bs.budget_id=? AND bs.supplier_ref=s.id))
                ORDER BY s.name,s.id""", (links['budget'], links['budget'])).fetchall()
        options = ''.join(f'<option value="{identity}"{" selected" if identity == supplier else ""}>'
                          f'NCC-{identity:06d} · {escape(name)}</option>' for identity,name in suppliers)
        fields = f'''<label>Nhà cung cấp<select name="supplier" required><option value="">Chọn nhà cung cấp</option>{options}</select></label>
<div class="profile-fields">
<label>Số hóa đơn / mã chứng từ<input name="doc_ref" value="{escape(values.get('doc_ref',''))}" maxlength="120" required></label>
<label>Tổng giá trị chứng từ sau VAT (đồng)<input name="total" value="{escape(values.get('total',''))}" inputmode="numeric" maxlength="14" required></label>
</div>'''
    return f'''<header class="page-intro"><a class="back-link" href="{URL}">← Đề nghị thanh toán NCC</a><h1>Lập đề nghị thanh toán</h1></header>
<section class="panel"><form method="post" action="{POST_URL}/new" enctype="multipart/form-data">{hidden}
<input type="hidden" name="csrf" value="{csrf}">{fields}{amount_fields(values)}
<label>Hóa đơn hoặc chứng từ đính kèm (tối đa 10 MB)<input type="file" name="attachment"></label>
<button name="action" value="submit">Gửi đề nghị</button></form></section>'''


def payment_index(db, scope, query):
    selected = query.get('state', [''])[0]
    search = query.get('q', [''])[0].strip()[:120]
    choices = ''.join(f'<option value="{state}"{" selected" if state == selected else ""}>{label}</option>' for state,label in STATES.items())
    rows = []
    for row in payment_rows(db):
        title = f'{row["supplier_name"]} · {row["doc_ref"]}'
        code = f'TT-{row["id"]:06d}'
        if (selected in STATES and selected != row['state']) or (search and search.casefold() not in f'{code} {title}'.casefold()):
            continue
        rows.append(f'<a class="work-row" href="{URL}/{row["id"]}"><span>{code}</span><strong>{escape(title)}</strong>'
                    f'<span>{money(row["amount"])} · {STATES[row["state"]]} · Hạn {row["due"]}</span></a>')
    new = f'<p><a class="crm-list-link" href="{URL}/new">+ Lập đề nghị thanh toán</a></p>' if scope['finance'] else ''
    return f'''<header class="page-intro"><h1>Đề nghị thanh toán NCC</h1>{new}</header>
<section class="panel"><form class="directory-filter" method="get" action="{URL}">
<label>Tìm mã, nhà cung cấp hoặc chứng từ<input name="q" value="{escape(search)}"></label>
<label>Trạng thái<select name="state"><option value="">Tất cả</option>{choices}</select></label><button>Lọc</button></form>
{''.join(rows) or '<p>Chưa có đề nghị phù hợp.</p>'}</section>'''


def payment_version(title, values):
    day = '/'.join(reversed(values['due'].split('-')))
    return (f'<div><h3>{title}</h3><strong>{money(values["amount"])}</strong> · Hạn {escape(day)}'
            f'<p class="record-text">{escape(values["reason"])}</p></div>')


def audit_details(before, after, proposal):
    if not after:
        return ''
    old = json.loads(before) if before else None
    current = json.loads(after)
    status = STATES[current['state']]
    if old:
        status = f'{STATES[old["state"]]} → {status}'
    versions = payment_version('Trước khi xử lý', old) if old else ''
    versions += payment_version('Đề xuất', json.loads(proposal)) if proposal else payment_version('Sau khi xử lý', current)
    source = current.get('approved_source')
    approval = ''
    if source:
        ceiling = source['estimate'] + (source['vat'] or 0)
        approval = (f'<p>DX-{source["id"]:06d} · NCC-{source["supplier"]:06d} · '
                    f'Dự toán gồm VAT tại thời điểm duyệt chi {money(ceiling)}</p>')
    return (f'<details><summary>Phiên bản {current["revision"] + 1} · {status}</summary>'
            f'<p>{escape(current["supplier_name"])} · {escape(current["doc_ref"])} · {money(current["total"])}</p>'
            f'{approval}<div class="payment-versions">{versions}</div></details>')


def action_form(row, csrf, draft, actions, fields='', note_label='Ghi chú', required=False):
    buttons = ''.join(f'<button name="action" value="{action}">{ACTIONS[action]}</button>' for action in actions)
    return f"""<form method="post" action="{POST_URL}/{row['id']}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{row['revision']}">{fields}
<label>{note_label}<textarea name="note" maxlength="1500"{' required' if required else ''}>{escape(draft.get('note',''))}</textarea></label>
<label>Tệp chứng từ (tối đa 10 MB)<input type="file" name="attachment"></label>
<div class="filters">{buttons}</div></form>"""


def change_panel(db, row, csrf, draft, actions, is_head):
    if row['state'] in CHANGE_STATES:
        original, requested, note = pending_change(db, row)
        versions = payment_version('Đang ghi nhận', original)
        if requested:
            versions += payment_version('Đề xuất sửa', requested)
        else:
            versions += '<div><h3>Đề xuất xóa</h3>Ngừng chi đợt này. Giữ lịch sử và chứng từ.</div>'
        return f"""<section class="panel payment-changes"><h2>{STATES[row['state']]}</h2>
<p class="subtle">Tạm khóa chi · {escape(row['last_actor'])} đề nghị thay đổi</p>
<p class="record-text"><strong>Lý do</strong> · {escape(note)}</p><div class="payment-versions">{versions}</div></section>"""
    if 'edit' not in actions:
        return ''
    content = ''
    for action, title, help_text in (
            ('edit', 'Sửa khoản chi', 'Trưởng phòng duyệt sửa, sau đó Tổng giám đốc duyệt chi lại.'),
            ('void', 'Xóa khoản chi', 'Sau khi Trưởng phòng duyệt xóa, đợt này ngừng thanh toán. Lịch sử và tệp vẫn được lưu.')):
        opened = draft.get('action') == action
        values = draft if opened else {}
        fields = amount_fields({**dict(row), **values}) if action == 'edit' else ''
        form = action_form(row, csrf, values, (action,), fields, 'Lý do đề nghị (bắt buộc)', True)
        content += (f'<details class="payment-{action}"{" open" if opened else ""}><summary>{title}</summary>'
                    f'<p class="subtle">{help_text}</p>{form}</details>')
    warning = ' Cần Trưởng phòng KT–NS khác duyệt nếu anh/chị tự đề nghị.' if is_head else ''
    return (f'<section id="payment-changes" class="panel payment-changes"><h2>Điều chỉnh khoản chi</h2>'
            f'<p class="subtle">Tạm khóa chi khi gửi đề nghị. Chỉ áp dụng cho đợt TT-{row["id"]:06d}.{warning}</p>{content}</section>')


def proposal_panel(row, check):
    if not check:
        return ''
    problem = check['problem']
    warning = f'<p class="alert" role="alert">{escape(problem)}</p>' if problem else ''
    totals = ''
    if 'ceiling' in check:
        supplier = check['source']['supplier']
        payee = f'NCC-{supplier:06d}' if supplier else 'Chưa chọn'
        remaining = check['available'] - check['amount']
        current = 'Số tiền đề xuất sửa' if row['state'] == 'edit_review' else 'Đợt này'
        items = (
            ('Mức duyệt gồm VAT', check['ceiling']),
            ('Đã chi các đợt khác', check['paid']),
            ('Đã duyệt chờ chi các đợt khác', check['committed']),
            ('Đã vượt trước đợt này' if check['available'] < 0 else 'Còn trước đợt này', abs(check['available'])),
            (current, check['amount']),
            ('Vượt mức duyệt' if remaining < 0 else 'Còn sau đợt này', abs(remaining)),
        )
        totals = (f'<p>Nhà cung cấp trên phiếu · NCC-{row["supplier"]:06d} · Trên đề xuất · {payee}</p>'
                  '<dl class="profile-fields">'
                  + ''.join(f'<div><dt>{label}</dt><dd>{money(value)}</dd></div>' for label, value in items)
                  + '</dl>')
    return f'''<section class="panel"><h2>Đối chiếu toàn bộ đề xuất DX-{row['procurement']:06d}</h2>
{warning}{totals}</section>'''


def payment_detail(db, scope, row, csrf, draft=None):
    if not draft or draft.get('revision') != str(row['revision']):
        draft = {}
    identity = row['id']
    paid, reserved = obligation_summary(db, row['obligation'])
    actions = actions_for(scope, row)
    check = proposal_check(db, row) if row['state'] in ('hr', 'ceo', 'approved', 'edit_review') else None
    blocked = ('approve', 'pay') if check and check['problem'] else ('reopen',)
    changes = change_panel(db, row, csrf, draft, actions, scope['head'])
    actions = tuple(key for key in actions if key not in ('edit', 'void', *blocked))
    controls = ''
    if actions:
        values = draft if draft.get('action') in actions else {}
        fields = ''
        label = 'Ghi chú'
        if 'resubmit' in actions:
            fields = amount_fields({**dict(row), **values})
        elif 'pay' in actions:
            fields = (f'<label>Ngày thanh toán<input name="paid_on" type="date" value="{escape(values.get("paid_on",""))}" required></label>'
                      f'<label>Mã giao dịch / số phiếu chi<input name="payment_ref" value="{escape(values.get("payment_ref",""))}" maxlength="120" required></label>')
        elif 'withdraw_change' in actions:
            label = 'Lý do rút đề nghị (bắt buộc)'
        elif 'reopen' in actions:
            label = 'Lý do trình duyệt lại (bắt buộc)'
        else:
            label = 'Ghi chú (bắt buộc khi trả lại hoặc không duyệt)'
        if check and ('approve' in actions or 'pay' in actions):
            fields += f'<input type="hidden" name="proposal_basis" value="{check["basis"]}">'
        form = action_form(row, csrf, values, actions, fields, label, 'withdraw_change' in actions or 'reopen' in actions)
        if 'withdraw_change' in actions:
            form = (f'<details{" open" if values else ""}><summary>Rút đề nghị thay đổi</summary>'
                    f'<p class="subtle">Khôi phục trạng thái trước khi gửi đề nghị.</p>{form}</details>')
        controls = f'<section class="panel payment-actions"><h2>Xử lý đề nghị</h2>{form}</section>'
    documents, history = [], []
    for event, actor, action, note, name, stamp, before, after, proposal in db.execute(
            """SELECT e.id,e.actor,e.action,e.note,e.name,strftime('%d/%m/%Y %H:%M:%S',e.created,'+7 hours'),
                      a.before_json,a.after_json,a.proposal_json
               FROM supplier_payment_events e LEFT JOIN supplier_payment_audits a ON a.event=e.id
               WHERE e.request=? ORDER BY e.id DESC""", (identity,)):
        label = f'{ACTIONS[action]} · {escape(actor)}'
        file_reference = ''
        if name:
            anchor = f'payment-attachment-{event}'
            links = attachment_links(f'{URL}/{identity}/files/{event}', name)
            documents.append(f'<li id="{anchor}">{links}<small>{label}</small></li>')
            file_reference = f'<a href="#{anchor}">Chứng từ của bước này</a>'
        history.append(f'<li><strong>{label}</strong><small> · {stamp} (giờ Việt Nam)</small>'
                       f'<p class="record-text">{escape(note)}</p>{file_reference}{audit_details(before, after, proposal)}</li>')
    attachments = f'<ul>{"".join(documents)}</ul>' if documents else '<p>Chưa có tệp đính kèm.</p>'
    installments = ''.join(f'<li><a href="{URL}/{number}">TT-{number:06d}</a> · {money(amount)} · {STATES[state]}</li>'
                           for number,amount,state in db.execute('SELECT id,amount,state FROM supplier_payment_requests WHERE obligation=? ORDER BY id',
                                                                (row['obligation'],)))
    new = (f'<p><a class="crm-list-link" href="{URL}/new?obligation={row["obligation"]}">+ Đề nghị chi đợt tiếp</a></p>'
           if scope['finance'] and row['total'] > reserved else '')
    budget = f'<a href="/purchase-budgets/{row["budget"]}">Dự chi DC-{row["budget"]:06d}</a>' if row['budget'] else ''
    procurement = f'<a href="/procurement-requests/{row["procurement"]}">Đề xuất mua/sửa DX-{row["procurement"]:06d}</a>' if row['procurement'] else ''
    payment = f'<p>Đã chi ngày {row["paid_on"]} · {escape(row["payment_ref"])}</p>' if row['paid_on'] else ''
    review_notice = '' if has_payment_reviewer(db, row) else (
        '<p class="alert" role="status">Chưa có tài khoản đang hoạt động đủ điều kiện duyệt bước này. '
        'Liên hệ quản trị viên ERP để kiểm tra phòng ban và chức danh người duyệt.</p>'
    )
    return f'''<header class="page-intro"><a class="back-link" href="{URL}">← Đề nghị thanh toán NCC</a>
<h1>TT-{identity:06d} · {escape(row['supplier_name'])}</h1><p>{STATES[row['state']]}</p></header>
{review_notice}
<section class="panel"><h2>Chứng từ {escape(row['doc_ref'])}</h2>
<p>Người lập {escape(row['creator'])} · Hạn thanh toán {row['due']}</p>
<p class="record-text">{escape(row['reason'])}</p>{payment}<p>{budget} {procurement}</p>
<dl class="profile-fields"><div><dt>Đề nghị đợt này</dt><dd>{money(row['amount'])}</dd></div>
<div><dt>Giá trị chứng từ sau VAT</dt><dd>{money(row['total'])}</dd></div><div><dt>Đã chi</dt><dd>{money(paid)}</dd></div>
<div><dt>Còn phải trả</dt><dd>{money(row['total'] - paid)}</dd></div>
<div><dt>Còn được đề nghị chi</dt><dd>{money(row['total'] - reserved)}</dd></div></dl>
<h3>Các đợt thanh toán</h3><ul>{installments}</ul>{new}</section>
{proposal_panel(row, check)}
<section class="panel"><h2>Chứng từ đính kèm</h2>{attachments}</section>
{changes}{controls}<section class="panel payment-history"><h2>Lịch sử xử lý</h2><ol>{''.join(history)}</ol></section>'''


def notice_panel(rows, csrf):
    entries = ''.join(f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                      f'<input type="hidden" name="payment_event" value="{event}"><button class="notice-open" name="action" value="open_payment">'
                      f'TT-{identity:06d} · {escape(name)}</button><small>{STATES[state]}</small></form></li>'
                      for event, identity, name, state in rows[:50])
    return f'<section class="panel"><h2>Thanh toán nhà cung cấp</h2><ul>{entries}</ul></section>' if entries else ''
