from html import escape

from file_views import attachment_links
from supplier_payments import ACTIONS, POST_URL, STATES, URL, actions_for, has_payment_reviewer, obligation_summary, payment_rows, read_id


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


def payment_detail(db, scope, row, csrf, draft=None):
    draft = draft or {}
    identity = row['id']
    paid, reserved = obligation_summary(db, row['obligation'])
    actions = actions_for(scope, row)
    controls = ''
    if actions:
        if 'resubmit' in actions:
            fields = amount_fields({**dict(row), **draft})
        elif 'pay' in actions:
            fields = (f'<label>Ngày thanh toán<input name="paid_on" type="date" value="{escape(draft.get("paid_on",""))}" required></label>'
                      f'<label>Mã giao dịch / số phiếu chi<input name="payment_ref" value="{escape(draft.get("payment_ref",""))}" maxlength="120" required></label>')
        else:
            fields = ''
        buttons = ' '.join(f'<button name="action" value="{action}">{ACTIONS[action]}</button>' for action in actions)
        controls = f'''<section class="panel"><h2>Xử lý đề nghị</h2>
<form method="post" action="{POST_URL}/{identity}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{row['revision']}">{fields}
<label>Ghi chú (bắt buộc khi trả lại hoặc từ chối)<textarea name="note" maxlength="1500">{escape(draft.get('note',''))}</textarea></label>
<label>Tệp chứng từ (tối đa 10 MB)<input type="file" name="attachment"></label>
<div class="filters">{buttons}</div></form></section>'''
    documents, history = [], []
    for event, actor, action, note, name, stamp in db.execute(
            'SELECT id,actor,action,note,name,created FROM supplier_payment_events WHERE request=? ORDER BY id DESC', (identity,)):
        label = f'{ACTIONS[action]} · {escape(actor)}'
        file_reference = ''
        if name:
            anchor = f'payment-attachment-{event}'
            links = attachment_links(f'{URL}/{identity}/files/{event}', name)
            documents.append(f'<li id="{anchor}">{links}<small>{label}</small></li>')
            file_reference = f'<a href="#{anchor}">Chứng từ của bước này</a>'
        history.append(f'<li><strong>{label}</strong><small> · {stamp} UTC</small>'
                       f'<p class="record-text">{escape(note)}</p>{file_reference}</li>')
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
<section class="panel"><h2>Chứng từ đính kèm</h2>{attachments}</section>
{controls}<section class="panel"><h2>Lịch sử xử lý</h2><ol>{''.join(history)}</ol></section>'''


def notice_panel(rows, csrf):
    entries = ''.join(f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                      f'<input type="hidden" name="payment_event" value="{event}"><button class="notice-open" name="action" value="open_payment">'
                      f'TT-{identity:06d} · {escape(name)}</button><small>{STATES[state]}</small></form></li>'
                      for event, identity, name, state in rows[:50])
    return f'<section class="panel"><h2>Thanh toán nhà cung cấp</h2><ul>{entries}</ul></section>' if entries else ''
