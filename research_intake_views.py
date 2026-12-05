from html import escape

from file_views import attachment_links, batch_upload
from quotation_views import text_input
from research_intakes import (
    ACTIONS, FUNDING, MAX_PRODUCTS, STATES, URL, can_create, crm_choices, intake_actions,
    intake_products, intake_rows, product_fields,
)
from workplace import TASK_STATES


def contract_fields(values, *, required):
    return (
        '<div class="profile-fields">'
        + text_input('contract_ref', 'Số hợp đồng nghiên cứu', values.get('contract_ref', ''), limit=120, required=required)
        + text_input('signed_on', 'Ngày ký', values.get('signed_on', ''), kind='date', required=required)
        + '</div>'
    )


def product_editor(products):
    def line(number, product='', dosage=''):
        suffix = f'_{number}' if number > 1 else ''
        return f"""<fieldset class="research-product-line" data-research-product>
<legend>Sản phẩm {number}</legend><div class="profile-fields">
{text_input('product' + suffix, 'Tên sản phẩm', product, limit=150)}
{text_input('dosage' + suffix, 'Dạng bào chế', dosage, limit=120)}</div>
<button type="button" data-remove-product hidden>Xóa dòng</button></fieldset>"""

    rows = ''.join(line(index, product, dosage) for index, (product, dosage) in enumerate(products, 1))
    return f"""<div class="research-product-editor" data-research-products="{MAX_PRODUCTS}">
<div data-product-lines>{rows}</div><template>{line(2)}</template>
<button type="button" data-add-product hidden>+ Thêm sản phẩm</button></div>
<script defer src="/research-products.js"></script>"""


def product_list(db, row):
    entries = ''.join(f'<li><strong>{escape(product)}</strong><span>{escape(dosage)}</span></li>'
                      for product, dosage in intake_products(db, row))
    return f'<h3>Sản phẩm và dạng bào chế</h3><ul class="research-product-list">{entries}</ul>'


def intake_form(db, scope, csrf, values):
    selected = str(values.get('customer_id', '') or '')
    customers = ''.join(f'<option value="{identity}"{" selected" if str(identity) == selected else ""}>'
                        f'KH-{identity:06d} · {escape(name)}</option>' for identity, name in crm_choices(db, scope))
    opportunity = values.get('opportunity_id', '')
    linked = f'<input type="hidden" name="opportunity_id" value="{escape(str(opportunity))}">' if opportunity else ''
    signed = values.get('contract_status') == 'signed'
    return f"""<header class="page-intro"><a class="back-link" href="/crm#customer-list">← Khách hàng và CRM</a>
<h1>Tạo yêu cầu nghiên cứu sản phẩm</h1></header>
<section class="panel"><form method="post" action="{URL}/new" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="create">{linked}
<label>Khách hàng từ CRM<select name="customer_id" required><option value="">Chọn khách hàng</option>{customers}</select></label>
{product_editor(product_fields(values))}
{text_input('due', 'Hạn phản hồi', values.get('due',''), kind='date')}
<label>Đề bài và kết quả cần bàn giao<textarea name="description" maxlength="2000" rows="4" required>{escape(values.get('description',''))}</textarea></label>
<label>Tình trạng hợp đồng nghiên cứu<select name="contract_status">
<option value="unsigned">Chưa ký</option><option value="signed"{" selected" if signed else ""}>Đã ký</option></select></label>
{contract_fields(values, required=False)}
{batch_upload('Hợp đồng hoặc tài liệu nghiên cứu')}
<button>Lưu yêu cầu</button></form></section>"""


def intake_index(db, scope, customer=None):
    records = []
    for row in intake_rows(db, scope, customer=customer):
        code = f'NC-{row["id"]:06d}'
        products = f'{row["extra_products"] + 1} sản phẩm' if row['extra_products'] else escape(row['dosage'])
        records.append(f'<a class="work-row" href="{URL}/{row["id"]}"><span>{code}</span>'
                       f'<strong>{escape(row["product"])}</strong><span>{escape(row["customer"])} · '
                       f'{products} · {STATES[row["state"]]}</span></a>')
    create = f'<a class="crm-list-link" href="{URL}/new">+ Tạo yêu cầu nghiên cứu</a>' if can_create(scope) else ''
    return f"""<header class="page-intro"><div class="section-lead"><h1>Yêu cầu nghiên cứu sản phẩm</h1>{create}</div></header>
<section class="panel">{''.join(records) or '<p>Chưa có yêu cầu phù hợp.</p>'}</section>"""


def intake_controls(db, scope, row, csrf, values):
    forms = []
    for action in intake_actions(scope, row):
        fields = ''
        encoding = ''
        draft = values if values.get('action') == action else {}
        if action == 'edit_products':
            fields = product_editor(product_fields(draft) if draft else intake_products(db, row))
        elif action == 'sign':
            fields = contract_fields(draft, required=True) + batch_upload('Hợp đồng nghiên cứu')
            encoding = ' enctype="multipart/form-data"'
        elif action == 'confirm_payment':
            fields = text_input('receipt', 'Mã giao dịch hoặc số phiếu thu', draft.get('receipt',''), limit=120)
        else:
            label = 'Lý do xin hỗ trợ' if action == 'request_support' else 'Ghi chú của Tổng giám đốc'
            required = ' required' if action != 'approve_support' else ''
            fields = f'<label>{label}<textarea name="note" maxlength="1500" rows="3"{required}>{escape(draft.get("note",""))}</textarea></label>'
        forms.append(f"""<details class="action-panel"{' open' if draft else ''}><summary>{ACTIONS[action]}</summary>
<form action="{URL}/{row['id']}" method="post"{encoding}>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="{action}">
<input type="hidden" name="revision" value="{row['revision']}">{fields}<button>{ACTIONS[action]}</button></form></details>""")
    return f'<section class="panel"><h2>Xử lý yêu cầu</h2>{"".join(forms)}</section>' if forms else ''


def intake_detail(db, scope, row, csrf, values):
    identity = row['id']
    code = f'NC-{identity:06d}'
    documents = ''.join(f'<li>{attachment_links(f"{URL}/{identity}/files/{file_id}", name)}</li>'
                        for file_id, name in db.execute(
                            'SELECT id,name FROM research_intake_files WHERE request_id=? ORDER BY id', (identity,)))
    show_private = scope['finance'] or scope['ceo'] or scope['admin'] or (
        scope['sales'] and scope['actor'] in (row['author'], row['owner']))
    history = ''.join(
        f'<li><strong>{ACTIONS[action]} · {escape(actor)}</strong><small> · {stamp} UTC</small>'
        f'{f"<p class=record-text>{escape(note)}</p>" if show_private and note else ""}</li>'
        for actor, action, note, stamp in db.execute(
            'SELECT actor,action,note,created_at FROM research_intake_events WHERE request_id=? ORDER BY id DESC', (identity,))
    )
    progress = ''
    if row['task_id']:
        state = 'closed' if row['closed_without_completion'] else row['task_status']
        link = (f' · <a href="/workplace/{row["task_id"]}">Theo dõi tiến độ R&amp;D</a>'
                if scope['admin'] or (scope['rnd'] and scope['workplace']) else '')
        progress = f'<p>{TASK_STATES.get(state, "Chờ tiếp nhận")} · {row["progress"] or 0}%{link}</p>'
    contract = f'{escape(row["contract_ref"])} · {row["signed_on"]}' if row['signed_on'] else 'Chưa ký'
    return f"""<header class="page-intro"><a class="back-link" href="{URL}">← Yêu cầu nghiên cứu</a>
<h1>{code} · {escape(row['product'])}</h1><p>{STATES[row['state']]}</p></header>
<section class="panel"><h2>Thông tin nghiên cứu</h2>
<dl class="profile-fields">
<div><dt>Khách hàng CRM</dt><dd>KH-{row['customer_id']:06d} · {escape(row['customer'])}</dd></div>
<div><dt>Hợp đồng nghiên cứu</dt><dd>{contract}</dd></div>
<div><dt>Phí nghiên cứu</dt><dd>{FUNDING[row['funding']]}</dd></div>
<div><dt>Hạn phản hồi</dt><dd>{row['due']}</dd></div>
<div><dt>Người lập</dt><dd>{escape(row['author'])}</dd></div></dl>
{product_list(db, row)}<p class="record-text">{escape(row['description'])}</p>{progress}
{f'<h3>Tài liệu đính kèm</h3><ul>{documents}</ul>' if documents else ''}</section>
{intake_controls(db, scope, row, csrf, values)}<section class="panel"><h2>Lịch sử xử lý</h2><ol>{history}</ol></section>"""


def intake_notice_panel(rows, csrf):
    labels = {'payment': ACTIONS['confirm_payment'], 'support': ACTIONS['approve_support'],
              'released': STATES['released']}
    entries = ''.join(f"""<li><form method="post" action="/notifications">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="intake_event" value="{event}">
<button class="notice-open" name="action" value="open_intake">NC-{identity:06d} · {escape(product)}</button>
<small>{labels[state]}</small></form></li>""" for event, identity, product, state in rows)
    return f'<section class="panel"><h2>Yêu cầu nghiên cứu từ CRM</h2><ul>{entries}</ul></section>' if entries else ''
