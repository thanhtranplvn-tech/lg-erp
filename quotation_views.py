from html import escape
from sales_care_views import due_input

import quote_demo
import quote_intake
import quotation_drafts
import quotation_margin_views
from quote_intake_views import COMMON_HINTS, display_date, editor as intake_editor, product_editor, summary as intake_summary
from file_views import attachment_links, batch_upload
from manufacturing_orders import PO_URL, quote_order_products
from quotation_costing import LABOR_LIBRARY_URL, LIBRARY_URL, get_estimate, money, tier_profit
from quotation_cost_views import cost_summary
from quotation_register_views import register
from quotations import (
    ACTIONS, STATES, approval_pdf_visible, can_adjust_margins, costing_available, finance_enabled, finance_reviewers, finance_version_visible, quote_actions,
    quote_details_visible, quote_expired, repeat_allowed, result_visible, sales_recipients, signed_files, signing_accounts, state_label,
)
from workplace import direct_recipients


SIGNING_HISTORY = {
    'submit_final': 'KT–NS duyệt và trình ký',
    'approve_final': 'Xác nhận đã ký',
    'return_final': 'Trả KHVT – Kho chỉnh sửa',
}


def field_hint(key, hint):
    if not hint:
        return '', ''
    hint_id = f'quote-hint-{key}'
    return (f' aria-describedby="{hint_id}"',
            f'<small class="quote-request-hint" id="{hint_id}">{escape(hint)}</small>')


def quote_field(label, control, guide=''):
    field = f'<label>{label}{control}</label>'
    return f'<div class="quote-request-field">{field}{guide}</div>' if guide else field


def text_input(key, label, value='', *, kind='text', limit=160, required=True, hint=''):
    description, guide = field_hint(key, hint)
    return quote_field(label, f'<input type="{kind}" name="{key}" value="{escape(value)}" '
                       f'maxlength="{limit}"{" required" if required else ""}{description}>', guide)


def text_area(key, label, value='', *, limit=2000, required=True, hint=''):
    description, guide = field_hint(key, hint)
    return quote_field(label, f'<textarea name="{key}" maxlength="{limit}"'
                       f'{" required" if required else ""}{description}>{escape(value)}</textarea>', guide)


def saved_attachment_editor(values, files, title, base, *, first_at_base=False):
    rows = []
    for ordinal, name in files:
        path = base if first_at_base and ordinal == 1 else f'{base}/{ordinal}'
        field_name = f'{quotation_drafts.FILE_REMOVE_PREFIX}{ordinal}'
        checked = ' checked' if values.get(field_name) == '1' else ''
        rows.append(f'<li>{attachment_links(path, name)}<label class="quote-check">'
                    f'<input type="checkbox" name="{field_name}" value="1"{checked} data-quote-file="{escape(name)}" '
                    f'aria-label="Bỏ tệp {escape(name)}"> '
                    'Bỏ tệp này</label></li>')
    mode = f'<input type="hidden" name="{quotation_drafts.FILE_EDIT_FIELD}" value="1">'
    if not rows:
        return mode
    return (f'{mode}<h3>{title}</h3><ul class="quote-saved-files">{"".join(rows)}</ul>'
            '<p class="subtle">Đánh dấu tệp cần bỏ, rồi chọn tệp mới nếu cần. Thay đổi được áp dụng khi lưu hoặc gửi phiếu.</p>')


def specification_fields(db, values, *, signing=False, structured=False, customer='', contact='', saved_files=''):
    market = (f'<details class="action-panel"><summary>Căn cứ giá hoặc so sánh thị trường</summary>'
              + text_area('market_comparison', 'Thông tin đã có', values.get('market_comparison', ''), limit=3000, required=False,
                          hint='Ví dụ khách đã có báo giá cho quy cách 20 gói/hộp và muốn so sánh.' if structured else '')
              + '</details>') if signing else ''
    legacy = (
        text_input('product', 'Sản phẩm', values.get('product', ''), hint='Ví dụ Bột dinh dưỡng vị vani.' if structured else '')
        + text_area('specification', 'Quy cách và yêu cầu', values.get('specification', ''),
                    hint='Ví dụ gói 2,5 g, 20 gói/hộp, khách cấp hộp giấy.' if structured else '')
        + text_input('quantity', 'Số lượng nhập dạng chữ hoặc ghi chú thêm', values.get('quantity', ''), limit=100, required=False,
                     hint='Ví dụ báo giá theo hai mức 1.000 hộp và 3.000 hộp.' if structured else '')
        + intake_editor(values, external_contact=structured)
    )
    if signing:
        start = values.get('intake_mode') != 'legacy' and (
            bool(values.get('quotation_products')) or (structured and not values.get('specification')))
        card = ' class="quote-request-card"' if structured else ''
        switch = '<button type="button" class="secondary" data-request-switch hidden>Nhập theo quy cách</button>'
        legacy = (f'<section{card} data-request-editor data-start-products="{str(start).lower()}">'
                  f'<input type="hidden" name="intake_mode" data-request-mode value="{"structured" if start else "legacy"}">'
                  f'{"" if structured else switch}{product_editor(db, values, external_contact=structured)}'
                  f'<fieldset data-request-legacy>{legacy}</fieldset>{switch if structured else ""}</section>')
    due = text_input('due', 'Hạn khách cần báo giá', values.get('due', ''), kind='date',
                     hint='Ví dụ 18/12/2026. Đây là hạn gửi báo giá cho khách.' if structured else '')
    upload = batch_upload('Tài liệu yêu cầu', removable=True, max_size=quote_intake.REQUEST_FILE_LIMIT,
                          max_total=quote_intake.REQUEST_BATCH_LIMIT)
    if structured:
        return (f'<section class="quote-request-card"><h2>Khách hàng và hạn báo giá</h2>'
                f'<div class="quote-request-fields">{customer}{due}{contact}</div></section>{legacy}'
                f'<section class="quote-request-card"><h2>Tài liệu và giá tham khảo</h2><div data-saved-attachments>{saved_files}</div>{upload}'
                '<small class="quote-request-hint">Ví dụ ảnh mẫu sản phẩm, bản vẽ bao bì hoặc quy cách khách đã gửi.</small>'
                f'{market}</section>')
    return f'<div class="profile-fields">{due}{market}</div>{legacy}{saved_files}{upload}'


def crm_contact_details(db):
    return {identity: (name or '', ' · '.join(value for value in (phone, email) if value))
            for identity, name, phone, email in db.execute('''
                SELECT c.id, person.name, c.phone, c.email
                FROM customers c LEFT JOIN (
                    SELECT customer_id, MIN(TRIM(contact)) AS name
                    FROM crm_source_rows WHERE TRIM(contact) <> ''
                    GROUP BY customer_id
                    HAVING COUNT(DISTINCT TRIM(contact) COLLATE NOCASE) = 1 AND LENGTH(name) <= ?
                ) person ON person.customer_id = c.id
            ''', (quote_intake.CONTACT_LIMIT,))}


def quote_form(db, csrf, values, *, attachments=(), can_view_crm=False):
    linked = ''
    selected = str(values.get('customer_id') or '')
    customer_field = ''
    contacts = crm_contact_details(db) if can_view_crm else {}

    def contact_attributes(identity):
        name, channels = contacts.get(identity, ('', ''))
        if not (name or channels):
            return ''
        return f' data-crm-contact="{escape(name)}" data-crm-channels="{escape(channels)}"'

    if values.get('opportunity_id'):
        customer = db.execute("""
            SELECT c.id,c.name FROM opportunities o JOIN customers c ON c.id=o.customer_id WHERE o.id=?
        """, (values['opportunity_id'],)).fetchone()
        linked = f'<input type="hidden" name="opportunity_id" value="{escape(values["opportunity_id"])}">'
        if customer:
            identity, name = customer
            selected = str(identity)
            customer_field = (f'<div class="quote-request-field"><strong>Khách hàng từ CRM</strong>'
                              f'<div>KH-{identity:06d} · {escape(name)}</div>'
                              '<small class="quote-request-hint">Lấy từ cơ hội CRM đã chọn.</small>'
                              f'<input type="hidden" name="customer_id" value="{identity}"></div>')
    if not customer_field:
        options = ''.join(
            f'<option value="{identity}"{" selected" if str(identity) == selected else ""}{contact_attributes(identity)}>'
            f'KH-{identity:06d} · {escape(name)}</option>'
            for identity, name in db.execute('SELECT id,name FROM customers ORDER BY name,id')
        )
        description, guide = field_hint('customer_id', 'Ví dụ tìm theo mã KH-000123 hoặc tên công ty.')
        customer_field = quote_field('Mã khách hàng từ CRM', f'<select name="customer_id" required{description}>'
                                     f'<option value="">Chọn mã và tên khách hàng</option>{options}</select>', guide)
    selected_id = int(selected) if len(selected) <= 18 and selected.isascii() and selected.isdecimal() else None
    name, channels = contacts.get(selected_id, ('', ''))
    contact_value = escape(values.get('intake_contact', name))
    _, guide = field_hint('intake_contact', COMMON_HINTS['intake_contact'])
    channel_text = escape(f'Liên hệ lưu trong CRM: {channels}') if channels else ''
    contact_field = (f'<div class="quote-request-field quote-request-contact"><label>{quote_intake.CONTACT_LABEL}'
                     f'<input name="intake_contact" value="{contact_value}" maxlength="{quote_intake.CONTACT_LIMIT}" '
                     'aria-describedby="quote-hint-intake_contact quote-crm-channels"></label>'
                     f'{guide}<small id="quote-crm-channels" class="quote-request-hint" aria-live="polite"'
                     f'{" hidden" if not channels else ""}>{channel_text}</small></div>')
    draft = values.get('draft_id', '')
    revision = values.get('draft_revision', '')
    title = 'Sửa bản nháp báo giá' if draft else 'Tạo yêu cầu báo giá'
    saved_files = saved_attachment_editor(values, attachments, 'Tệp trong bản nháp',
                                          f'/quotations/drafts/{draft}/files')
    return f"""<div class="quote-request-page"><a class="back-link" href="/quotations">← Yêu cầu báo giá</a>
<header class="quote-request-header"><h1>{title}</h1>
<p>Chọn khách từ CRM và nhập quy cách từng sản phẩm để KHVT – Kho tính giá.</p></header>
<form class="quote-request-form" data-quote-request-form method="post" action="/quotations/new" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}">{linked}
<input type="hidden" name="draft_id" value="{escape(draft)}"><input type="hidden" name="draft_revision" value="{escape(revision)}">
{specification_fields(db, values, signing=True, structured=True, customer=customer_field, contact=contact_field, saved_files=saved_files)}
<footer class="quote-request-toolbar"><p>ERP tự cấp mã BG khi lưu yêu cầu gửi sang KHVT – Kho.</p>
<div class="quote-request-toolbar-buttons"><button name="action" value="send_request">Gửi KHVT – Kho</button>
<button class="secondary" name="action" value="save_draft" formnovalidate>Lưu nháp</button></div></footer></form></div>"""


def quote_index(db, role, *, user=None, csrf='', query=None, settings_open=False):
    new = '<a class="button" href="/quotations/new">Tạo yêu cầu báo giá</a>' if role in ('sales', 'admin') else ''
    library = (f'<a href="{LIBRARY_URL}">Danh mục giá vật tư</a>'
               f'<a href="{LABOR_LIBRARY_URL}">Bảng chi phí gia công</a>') if role in ('planning', 'admin') else ''
    sample = f'<a href="{quote_demo.URL}">Ví dụ đã điền</a>' if user and quote_demo.allowed(user) else ''
    links = f'<nav class="quote-register-tools" aria-label="Công cụ báo giá">{library}{sample}</nav>' if library or sample else ''
    drafts = ''
    if new and user:
        draft_links = ''.join(f'<li><a href="/quotations/new?draft={identity}">{escape(title)}</a></li>'
                              for identity, title, _ in quotation_drafts.recent(db, user[0]))
        if draft_links:
            drafts = f'<details class="panel quote-fold"><summary>Bản nháp của tôi</summary><ul>{draft_links}</ul></details>'
    settings = ''
    if role == 'admin' and csrf:
        enabled = finance_enabled(db)
        status = 'Đang áp dụng' if enabled else 'Chưa kích hoạt'
        label = 'Tắt áp dụng cho phiên bản hồ sơ cũ' if enabled else 'Bật cho phiên bản hồ sơ cũ'
        settings = f'''<details class="panel quote-fold"{" open" if settings_open else ""}><summary>Cấu hình KT–NS đối với hồ sơ cũ · {status}</summary>
<p>Báo giá mới qua KHVT – Kho, KT–NS và người ký được chỉ định. Cấp quyền tại <a href="/account/approve">Quản lý thành viên</a>.</p>
<form method="post" action="/quotations/finance-settings">
<input type="hidden" name="csrf" value="{csrf}"><button name="enabled" value="{0 if enabled else 1}">{label}</button></form></details>'''
    return (f'<div class="quote-register"><header class="order-banner quote-register-heading"><h1>Yêu cầu báo giá</h1>{new}</header>'
            f'{links}{drafts}{register(db, role, user, query or {})}{settings}</div>')


def quote_dashboard(db):
    rows = db.execute("""
        SELECT q.id,q.state,v.product,v.due,t.owner FROM quotations q
        JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
        JOIN workplace_tasks t ON t.id=q.id
        WHERE q.state<>'sent' ORDER BY v.due,q.id DESC LIMIT 3
    """)
    links = ''.join(
        f'<li><a href="/quotations/{identity}">{escape(product)}</a>'
        f'<small>{STATES[state]} · {escape(owner or "Chưa phân công")} · Hạn {due}</small></li>'
        for identity, state, product, due, owner in rows
    )
    return f"""<section class="panel"><div class="panel-heading"><h2>Yêu cầu báo giá</h2>
<a href="/quotations">Xem tất cả</a></div>
{f'<ul>{links}</ul>' if links else '<p>Không có yêu cầu đang xử lý.</p>'}</section>"""


def quote_overview(db, quote, primary):
    owner, requester = quote['owner'], quote['requester']
    names = dict(db.execute('SELECT username,full_name FROM users WHERE username IN (?,?)', (owner, requester)))
    deadline = display_date(quote['due'])
    return f"""<header class="panel quote-overview">
<div class="quote-overview-head">
<div><div class="quote-overview-meta">
<strong>BG-{quote['id']:06d}</strong><span>Phiên bản {quote['version']}</span>
<span class="quote-status">{escape(state_label(quote))}</span></div>
<h1>{escape(quote['customer'])}</h1></div>{primary}</div>
<dl class="quote-overview-facts">
<div><dt>Hạn báo giá</dt><dd><time datetime="{escape(quote['due'])}">{escape(deadline)}</time></dd></div>
<div><dt>Người xử lý</dt><dd>{escape(names.get(owner) or owner or 'Chưa phân công')}</dd></div>
<div><dt>Người gửi</dt><dd>{escape(names.get(requester) or requester)}</dd></div>
<div><dt>Khách hàng</dt><dd>KH-{quote['customer_id']:06d}</dd></div></dl></header>"""


def quote_pdf_actions(path, *, download=False):
    download_link = f'<a class="button secondary" href="{path}" download>Tải PDF</a>' if download else ''
    return (f'<div class="quote-decision-actions"><a class="button" href="{path}?viewer=1">'
            f'Xem thư báo giá PDF</a>{download_link}</div>')


def manual_decision(quote, actions, hidden, preview, values):
    path = f'/quotations/{quote["id"]}'
    retry = values.get('action')
    approved = quote['state'] == 'content_approved'
    parts = [f'<section class="panel quote-decision manual-decision"><h2>'
             f'{"Đã duyệt nội dung" if approved else "Duyệt báo giá"} · Phiên bản {quote["version"]}</h2>', preview]
    if approved:
        parts.append('<p class="document-approval-hint">Đã chuyển thông báo cho Kinh doanh. Chưa có bản được phép gửi khách.</p>')
    if 'approve_content' in actions or 'publish_existing' in actions:
        action = 'publish_existing' if approved else 'approve_content'
        label = 'Cho phép gửi PDF này' if approved else 'Duyệt và chuyển Kinh doanh'
        share = ''
        if quote['existing_pdf']:
            share = (f'<label class="quote-check"><input type="checkbox" name="share_pdf" value="yes"'
                     f'{" required" if approved else ""}>Tôi đã kiểm tra PDF này, xác nhận không có dữ liệu nội bộ '
                     'và cho phép Kinh doanh gửi khách.</label>')
        if not approved:
            parts.append('<p class="document-approval-hint"><strong>Duyệt nội dung · Không cần tải tệp</strong><br>'
                         'Kinh doanh nhận thông báo và ghi chú. Bảng tính vẫn được giữ nội bộ. '
                         'Hồ sơ chưa có bản ký.</p>')
        note = text_area('note','Ghi chú bàn giao (nếu có)',values.get('note','') if retry==action else '',
                         limit=4000,required=False)
        parts.append(f'<form method="post" action="{path}">{hidden}{note}{share}'
                     f'<button name="action" value="{action}">{label}</button></form>')
    if 'approve_final' in actions or 'attach_signed' in actions:
        action = 'attach_signed' if approved else 'approve_final'
        title = 'Bổ sung bản đã ký' if approved else 'Duyệt kèm bản đã ký'
        note = text_area('note','Ghi chú bàn giao (nếu có)',values.get('note','') if retry==action else '',
                         limit=4000,required=False)
        parts.append(f"""<details class="manual-alternative"{' open' if retry==action else ''}><summary>{title}</summary>
<form method="post" action="{path}" enctype="multipart/form-data">{hidden}
<label>Bản đã ký gửi khách · PDF, JPG hoặc PNG · Tối đa 10 MB
<input type="file" name="attachment" accept=".pdf,.jpg,.jpeg,.png" required></label>{note}
<button name="action" value="{action}">Xác nhận đã ký và chuyển Kinh doanh</button></form></details>""")
    if 'return_final' in actions or 'request_pdf' in actions:
        action = 'request_pdf' if approved else 'return_final'
        title = ACTIONS[action] if approved else 'Trả KHVT – Kho chỉnh sửa'
        note = text_area('note','Nội dung đề nghị',values.get('note','') if retry==action else '',limit=4000)
        parts.append(f'<details class="manual-alternative"{" open" if retry==action else ""}><summary>{title}</summary>'
                     f'<form method="post" action="{path}">{hidden}{note}'
                     f'<button class="{"secondary" if approved else "quote-decline"}" name="action" value="{action}">{title}</button></form></details>')
    return ''.join(parts) + '</section>'


def quote_detail(db, quote, user, role, csrf, values=None, *, order_scope=None, already_sent=False):
    if not quote_details_visible(quote, user, role):
        message = 'Liên hệ người gửi hoặc người xử lý nếu anh/chị cần phối hợp.'
        if role == 'management' and quote['state'] == 'final_review':
            message = ('Hồ sơ đang chờ người ký được chỉ định.' if quote['signature_required'] else
                       'Tài khoản cần quyền Duyệt cuối báo giá (Tổng giám đốc) để quyết định.')
        return (f'<div class="quote-detail"><a class="back-link" href="/quotations">← Yêu cầu báo giá</a>'
                f'{quote_overview(db, quote, "")}<section class="panel"><h2>Chỉ xem tiến độ</h2>'
                f'<p>Chi tiết và tài liệu chỉ dành cho người phụ trách và các bộ phận xử lý phiếu. {message}</p>'
                '</section></div>')
    identity = quote['id']
    values = values or {}
    controls = []
    available_actions = quote_actions(quote, user)
    signing = quote['signature_required']
    costed = quote['costed']
    costing = costing_available(quote, user)
    product_pricing = 'return' in available_actions and 'products' in (quote_intake.load(db, identity, quote['version']) or {})
    file_submission = product_pricing and costing
    primary = (f'<a class="button" href="/quotations/{identity}/costing">Tính giá và xuất PDF mẫu Life Gift</a>' if costing else '')
    if repeat_allowed(quote, user) and role in ('sales', 'admin'):
        primary += f'<a class="button secondary" href="/quotations/new?source={identity}">Tạo yêu cầu đặt lại</a>'
    version = quote['version']
    expiry = quote['valid_until']
    expired = quote_expired(expiry)
    send_check = ('<p class="subtle">Đối chiếu email, Zalo và đúng phiên bản để tránh gửi trùng. '
                  'Chỉ xác nhận khi đã gửi khách. Nút này ghi nhận trên ERP, không gửi thư.</p>')
    validity = ''
    if quote['state'] in ('final_review', 'content_approved', 'final_approved', 'sales_hold', 'sent'):
        if expired:
            guidance = ('Mở “Tạo phiên bản mới” để trình duyệt lại.' if 'revise' in available_actions
                        else 'Cần trình duyệt lại trước khi gửi khách.')
            if quote['state'] == 'sent':
                guidance += ' Chỉ lập đơn theo giá cũ nếu có căn cứ khách đã chấp nhận đúng hạn.'
            validity = (f'<p class="alert" role="status"><strong>Báo giá đã hết hiệu lực ngày '
                        f'{escape(display_date(expiry))}.</strong> {guidance}</p>')
        elif expiry:
            validity = f'<p><strong>Báo giá có hiệu lực đến hết ngày {escape(display_date(expiry))}.</strong></p>'
        else:
            validity = '<p class="subtle">ERP chưa ghi ngày hết hiệu lực. Kiểm tra thời hạn trong tệp báo giá.</p>'
    if order_scope and role in ('sales', 'admin') and quote['state'] == 'sent':
        try:
            quote_order_products(db, order_scope, quote, version)
        except (PermissionError, ValueError):
            pass
        else:
            order_label = 'Nhập đơn khách đã chốt đúng hạn' if expired else 'Khách đồng ý · Lập đơn bán hàng'
            primary += f'<a class="button" href="{PO_URL}/new?quote={identity}&amp;version={version}">{order_label}</a>'
    cost_versions = dict(db.execute('SELECT version,filename FROM quotation_cost_estimates WHERE quotation_id=?', (identity,)))
    signatures = {number: (name, actor, stamp) for number, name, actor, stamp in signed_files(db, identity, user, role)}
    approvals = {v:(actor,stamp,shared) for v,actor,stamp,shared in db.execute(
        'SELECT version,approver,approved_at,published_pdf FROM quotation_content_approvals WHERE quotation_id=?',
        (identity,))}
    signed_pdf = version in signatures and signatures[version][0].lower().endswith('.pdf')
    pdf_path = f'/quotations/{identity}/signed-files/{version}'
    customer_pdf = signed_pdf and 'sent' in available_actions
    decision_fields = (f'<input type="hidden" name="csrf" value="{csrf}">'
                       f'<input type="hidden" name="revision" value="{quote["revision"]}">')
    result_preview = ''
    if ('approve_final' in available_actions or 'attach_signed' in available_actions) and not costed:
        result = db.execute("""SELECT result_name FROM quotation_versions
                               WHERE quotation_id=? AND version=? AND result_data IS NOT NULL""",
                            (identity, version)).fetchone()
        if result and result[0]:
            path = f'/quotations/{identity}/result-files/{version}'
            result_preview = (quote_pdf_actions(path) if result[0].lower().endswith('.pdf')
                              else attachment_links(path, result[0]))
    finance = {row[0]: row[1:] for row in db.execute("""
        SELECT version,reviewer,decision,note,feedback_name,decided_at,prices,internal_cost,valid_until,lead_time,result_name
        FROM quotation_finance_reviews WHERE quotation_id=?
    """, (identity,))}
    return_note = ''
    if 'return' in available_actions:
        if quote['finance_decision'] == 'returned':
            feedback = finance[quote['version']][2]
            return_note = f'<p class="alert"><strong>KT–NS yêu cầu chỉnh sửa</strong><br>{escape(feedback)}</p>'
        elif signing and quote['finance_decision'] == 'approved':
            feedback = db.execute("""SELECT note,action FROM workplace_events WHERE task_id=? AND action IN ('return_final','request_pdf')
                                    ORDER BY id DESC LIMIT 1""", (identity,)).fetchone()
            if feedback:
                title = 'Kinh doanh cần bản gửi khách' if feedback[1]=='request_pdf' else 'Người ký yêu cầu chỉnh sửa'
                return_note = f'<p class="alert"><strong>{title}</strong><br>{escape(feedback[0])}</p>'
    decision = ''
    published_pdf = signed_pdf and quote['state'] in ('final_approved', 'sent')
    if published_pdf:
        filename, signer, signed_at = signatures[version]
        hold = ''
        if 'hold' in available_actions:
            hold_note = values.get('note', '') if values.get('action') == 'hold' else ''
            hold = f"""<details class="action-panel"{' open' if values.get('action') == 'hold' else ''}>
<summary>Giữ lại và báo sai sót</summary><form method="post" action="/quotations/{identity}">
{decision_fields}{text_area('note', 'Sai sót cần kiểm tra', hold_note, limit=4000)}
<button class="quote-decline" name="action" value="hold">Gửi báo sai sót</button></form></details>"""
        send_form = (f'<form method="post" action="/quotations/{identity}">{decision_fields}{send_check}'
                     f'{text_input("channel", "Kênh đã gửi (nếu có)", values.get("channel", ""), limit=100, required=False)}'
                     f'{due_input(values.get("care_due", ""))}'
                     '<button class="secondary" name="action" value="sent">Xác nhận đã gửi khách</button></form>'
                     if customer_pdf and not expired else '')
        decision = f"""<section class="panel quote-decision">
<h2>Thư báo giá gửi khách</h2>
<p class="subtle">PDF đã duyệt{" · Chưa ký" if quote["published_pdf"] else ""} · Phiên bản {version} · {escape(signer)} · {signed_at} UTC</p>
<p class="record-text">{escape(filename)}</p>
{quote_pdf_actions(pdf_path, download=True)}
{send_form}{hold}</section>"""
    elif quote['state'] == 'finance_review' and costed and (
        role in ('admin', 'planning') or 'finance_approve' in available_actions
    ):
        decision = (f'<section class="panel quote-decision"><h2>Thư báo giá dự thảo</h2>'
                    f'{quote_pdf_actions(f"/quotations/{identity}/finance-draft/{version}")}</section>')
    elif quote['state'] == 'sales_hold' and (
        'release_hold' in available_actions or user[0] in (quote['requester'], quote['result_recipient'])
    ):
        feedback = db.execute("""SELECT note FROM workplace_events WHERE task_id=? AND action='hold'
                                ORDER BY id DESC LIMIT 1""", (identity,)).fetchone()
        note = f'<p class="record-text">{escape(feedback[0])}</p>' if feedback else ''
        hold_actions = ''
        if 'release_hold' in available_actions:
            release_file = quote_pdf_actions(pdf_path) if signed_pdf else ''
            revise_note = values.get('note', '') if values.get('action') == 'return_final' else ''
            hold_actions = f"""{release_file}
<form method="post" action="/quotations/{identity}">{decision_fields}
<button name="action" value="release_hold">Cho phép gửi lại</button></form>
<details class="action-panel"{' open' if values.get('action') == 'return_final' else ''}>
<summary>Trả KHVT – Kho chỉnh sửa</summary><form method="post" action="/quotations/{identity}">
{decision_fields}{text_area('note', 'Nội dung cần chỉnh', revise_note, limit=4000)}
<button class="quote-decline" name="action" value="return_final">Trả KHVT – Kho chỉnh sửa</button></form></details>"""
        decision = f"""<section class="panel quote-decision quote-decision-held">
<h2>Đang giữ thư báo giá</h2>{note}{hold_actions}</section>"""
    elif signing and not costed and ('approve_final' in available_actions or quote['state']=='content_approved'):
        decision = manual_decision(quote,available_actions,decision_fields,result_preview,values)
    elif 'approve_final' in available_actions and signing and costed:
        subject = 'Duyệt thư báo giá PDF'
        pricing_controls = confirmation = ''
        current_estimate = get_estimate(db, identity, version)
        if can_adjust_margins(quote, user):
            pricing_controls = quotation_margin_views.editor(current_estimate, values)
        pricing_controls += quotation_margin_views.loss_warning(current_estimate, values)
        if current_estimate.get('director_pricing'):
            confirmation = ('<label class="quote-check"><input type="checkbox" name="confirm_price" value="yes"> '
                            'Tôi đã kiểm tra PDF sau điều chỉnh và đồng ý chuyển Kinh doanh.</label>')
        proof = cost_versions[version]
        href = f'/quotations/{identity}/approval-pdf/{version}'
        file_preview = quote_pdf_actions(href) if proof else '<p>Chưa có PDF để duyệt.</p>'
        accept = 'Duyệt PDF và chuyển Kinh doanh'
        handover = text_area('note', 'Ghi chú bàn giao', limit=4000, required=False)
        decision = f"""<section class="panel quote-decision"><h2>{subject} phiên bản {version}</h2>
{file_preview}
<form method="post" action="/quotations/{identity}" enctype="multipart/form-data">
{decision_fields}
{pricing_controls}
{handover}
{confirmation}
<button name="action" value="approve_final">{accept}</button></form>
<details class="action-panel"><summary>Trả KHVT – Kho chỉnh sửa</summary>
<form method="post" action="/quotations/{identity}">
{decision_fields}
{text_area('note', 'Nội dung cần chỉnh', limit=4000)}
<button class="quote-decline" name="action" value="return_final">Trả KHVT – Kho</button></form></details></section>"""
    elif 'approve_final' in available_actions:
        decision = f"""<section class="panel quote-decision"><h2>Duyệt cuối báo giá</h2>
{result_preview}
<form method="post" action="/quotations/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
{text_area('note', 'Ghi chú quyết định (bắt buộc khi từ chối)', limit=4000)}
<div class="filters"><button name="action" value="approve_final" formnovalidate>Đồng ý duyệt</button>
<button class="quote-decline" name="action" value="return_final">Từ chối và yêu cầu chỉnh sửa</button></div>
</form></section>"""
    elif role == 'management' and quote['state'] == 'final_review' and signing:
        decision = '<p class="subtle">Hồ sơ đang chờ người ký được chỉ định.</p>'
    elif role == 'management' and quote['state'] == 'final_review':
        decision = '<p class="alert">Tài khoản cần quyền Duyệt cuối báo giá (Tổng giám đốc) để quyết định.</p>'
    elif role in ('management', 'admin') and quote['state'] == 'ready':
        decision = '<p class="subtle">Đang chờ Kinh doanh bấm Trình Tổng giám đốc duyệt cuối.</p>'
    for action in available_actions:
        if action in ('approve_final', 'return_final', 'release_hold', 'approve_content', 'publish_existing',
                      'attach_signed', 'request_pdf') or (customer_pdf and action in ('sent', 'hold')):
            continue
        if action == 'return' and (costed or product_pricing) and not file_submission:
            continue
        fields = ''
        if action == 'assign':
            options = ''.join(
                f'<option value="{escape(name)}">{escape(full_name or name)} ({escape(name)})</option>'
                for name, full_name, _ in direct_recipients(db, 'planning')
            )
            fields = f'<label>Người xử lý<select name="owner" required><option value="">Chọn nhân viên</option>{options}</select></label>'
        elif action in ('clarify', 'reply', 'reject'):
            fields = text_area('note', 'Nội dung', limit=4000)
        elif action == 'submit_final':
            draft = values if values.get('action') == action else dict(quote)
            fields = (
                ('<p class="subtle">Giá đã được KT–NS xác nhận. Nếu đổi giá, chọn Tạo phiên bản mới.</p>'
                 if quote['finance_required'] else
                 '<p class="subtle">Có thể đề xuất giá khác để Tổng Giám đốc duyệt.</p>'
                 + text_area('sales_price', 'Đơn giá Kinh doanh đề xuất', draft.get('sales_price', ''), limit=2000, required=False))
                + text_area('market_comparison', 'So sánh thị trường và căn cứ đề xuất', draft.get('market_comparison', ''),
                            limit=3000)
                + text_area('note', 'Ghi chú gửi Tổng giám đốc', draft.get('note', ''), limit=4000, required=False)
            )
        elif action in ('return', 'attach_result', 'sales_reassign'):
            draft = values if values.get('action') == action else dict(quote)
            recipients = ''.join(
                f'<option value="{escape(name)}"{" selected" if draft.get("result_recipient") == name else ""}>'
                f'{escape(full_name or name)} ({escape(name)})</option>' for name, full_name in sales_recipients(db)
            )
            if action == 'return' and file_submission:
                fields = ('<p>KT–NS sẽ nhận nguyên tệp anh/chị đính kèm. Để ERP lập thư theo mẫu Life Gift, '
                          'chọn “Tính giá và xuất PDF mẫu Life Gift”.</p>'
                          + text_input('valid_until', 'Hiệu lực đến ngày ghi trên tệp (nếu có)',
                                       draft.get('valid_until', ''), kind='date', required=False)
                          + finance_picker(db, draft.get('finance_reviewer', quote['finance_reviewer'] or ''), user[0]))
            elif action == 'return':
                prior = finance.get(quote['version'])
                if prior and values.get('action') != action:
                    draft.update(dict(zip(('prices', 'internal_cost', 'valid_until', 'lead_time'), prior[5:9])))
                fields = (
                    text_area('prices', 'Đơn giá báo khách theo mức số lượng và loại tiền', draft.get('prices', ''))
                    + text_area('internal_cost', 'Giá vốn nội bộ (chia sẻ cho Kinh doanh khi trả kết quả)', draft.get('internal_cost', ''),
                                limit=1000, required=False)
                    + text_input('valid_until', 'Hiệu lực đến', draft.get('valid_until', ''), kind='date')
                    + text_input('lead_time', 'Thời gian giao dự kiến (nếu đã xác nhận)', draft.get('lead_time', ''), required=False)
                    + (finance_picker(db, draft.get('finance_reviewer', quote['finance_reviewer'] or ''), user[0])
                       if quote['finance_required'] else
                       f'<label class="quote-check"><input type="checkbox" name="approval" value="1"'
                       f'{" checked" if draft.get("approval") == "1" else ""}> Vượt thẩm quyền, chuyển duyệt</label>')
                )
            required_file = ' required' if action == 'attach_result' or file_submission else ''
            fields += (
                '<label>Nhân viên Kinh doanh phụ trách<select name="result_recipient">'
                + f'<option value="">Mặc định theo người gửi yêu cầu</option>{recipients}</select></label>'
            )
            if action == 'sales_reassign':
                fields += text_area('note', 'Lý do đổi người nhận', limit=4000)
            else:
                fields += (f'<label>Tệp kết quả báo giá (tối đa 10 MB)<input type="file" name="attachment"{required_file}'
                           ' accept=".pdf,.docx,.xlsx,.csv,.txt,.png,.jpg,.jpeg"></label>')
        elif action in ('finance_approve', 'finance_return'):
            fields = (text_area('note', 'Ghi chú kết quả' if action == 'finance_approve' else 'Nội dung cần chỉnh',
                                values.get('note', '') if values.get('action') == action else '',
                                limit=3500, required=action == 'finance_return')
                      + '<label>Tệp phản hồi KT–NS (tối đa 10 MB)<input type="file" name="attachment"></label>')
            if action == 'finance_approve' and signing:
                fields = signer_picker(db, values.get('signer', '')) + fields
        elif action == 'finance_reassign':
            fields = finance_picker(db, quote['finance_reviewer'] or '', quote['finance_preparer'])
        elif action == 'signer_reassign':
            fields = signer_picker(db, values.get('signer', quote['owner'])) + text_area('note', 'Lý do đổi người ký', limit=4000)
        elif action == 'sent':
            if expired:
                continue
            fields = send_check + due_input(values.get('care_due', ''))
            if signing:
                fields += text_input('channel', 'Kênh gửi khách', values.get('channel', ''), limit=100, required=False)
        elif action == 'hold':
            fields = text_area('note', 'Sai sót cần kiểm tra',
                               values.get('note', '') if values.get('action') == action else '', limit=4000)
        elif action == 'sales_propose':
            draft = values if values.get('action') == action else quote
            fields = ('<p class="subtle">Ghi mức giá đề xuất theo sản phẩm và số lượng. Hồ sơ sẽ quay về KHVT – Kho và KT–NS.</p>'
                      + text_area('sales_price', 'Giá bán đề xuất', draft['sales_price'], limit=2000)
                      + text_area('market_comparison', 'Căn cứ đề xuất', draft['market_comparison'], limit=3000))
        elif action == 'revise':
            draft = dict(quote)
            intake = quote_intake.load(db, identity, quote['version'])
            if intake:
                draft.update(quote_intake.fields_for_revision(intake))
            saved = db.execute('''SELECT 1 AS ordinal,file_name FROM quotation_versions
                               WHERE quotation_id=? AND version=? AND file_name IS NOT NULL
                               UNION ALL SELECT ordinal,name FROM quotation_requirement_files
                               WHERE quotation_id=? AND version=? ORDER BY ordinal''',
                               (identity, quote['version'], identity, quote['version']))
            revision_values = values if values.get('action') == action else draft
            files = saved_attachment_editor(revision_values, saved, 'Tệp của phiên bản hiện tại',
                                            f'/quotations/{identity}/files/{quote["version"]}', first_at_base=True)
            fields = specification_fields(db, revision_values, signing=signing, saved_files=files)
        label = 'Gửi KT–NS kiểm tra' if action == 'return' and quote['finance_required'] else ACTIONS[action]
        if action == 'return' and file_submission:
            label = 'Gửi báo giá có sẵn cho KT–NS'
        if action == 'revise' and quote['state'] == 'clarify':
            label = 'Sửa phiếu và gửi lại KHVT – Kho'
            fields = ('<p class="subtle">Sửa ngay trên phiếu này để giữ lịch sử và giúp KHVT lấy lại bảng tính. '
                      'Nếu chỉ cần giải thích, dùng Gửi thông tin bổ sung.</p>' + fields)
        if action == 'finance_approve' and signing:
            label = 'Xác nhận, xuất PDF và trình duyệt' if costed else 'Trình duyệt nội dung hoặc ký'
        request_form = ' data-quote-request-form' if action == 'revise' else ''
        form = f"""<form action="/quotations/{identity}" method="post" enctype="multipart/form-data"{request_form}>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
<input type="hidden" name="action" value="{action}">{fields}<button>{label}</button></form>"""
        if action == 'receive':
            primary = form
        else:
            controls.append(f'<details{" open" if values.get("action") == action else ""}><summary>{label}</summary>{form}</details>'
                            if fields else form)
    history_labels = ACTIONS | SIGNING_HISTORY if signing else ACTIONS
    if costed:
        history_labels |= {'submit_final': 'KT–NS xác nhận và trình duyệt PDF', 'approve_final': 'Duyệt thư báo giá PDF'}
    history = '' if role == 'finance' else ''.join(
        f'<li><strong>{history_labels[action]} · {escape(actor)}</strong><small>{timestamp} UTC</small>'
        f'<span class="record-text">{escape(note)}</span></li>'
        for action, actor, note, timestamp in db.execute("""
            SELECT action,actor,note,created_at FROM workplace_events WHERE task_id=? ORDER BY id DESC
        """, (identity,))
        if not (role == 'sales' and signing and action in ('submit_final','return_final'))
        and not (role == 'sales' and signing and action in ('approve_content','publish_existing','attach_signed','approve_final')
                 and user[0] not in (quote['requester'], quote['result_recipient']))
        and not (role == 'sales' and action in ('hold', 'release_hold')
                 and user[0] not in (actor, quote['requester'], quote['result_recipient']))
    )
    current = ''
    prior_versions = []
    for version, product, specification, quantity, due, prices, cost, expiry, lead, filename, result_name, proposed, market in db.execute("""
        SELECT version,product,specification,quantity,due,prices,internal_cost,valid_until,lead_time,file_name,result_name,sales_price,market_comparison
        FROM quotation_versions WHERE quotation_id=? ORDER BY version DESC
    """, (identity,)):
        own_review = role == 'finance' and finance_version_visible(db, identity, version, user[0])
        if role == 'finance' and not own_review:
            continue
        price_section = ''
        structured = version in cost_versions
        review = finance.get(version)
        if structured and role != 'sales':
            valid, delivery = review[7:9] if review else (expiry, lead)
            estimate = get_estimate(db, identity, version)
            if estimate.get('director_pricing'):
                price_section += '<p class="subtle">Giá đã được TGĐ điều chỉnh sau bước KT–NS kiểm tra.</p>'
            price_section += quotation_margin_views.log(db, identity, version,
                approval_pdf_visible(db, quote, role, user[0], version))
            price_section += cost_summary(estimate, valid_until=valid, lead_time=delivery)
            pdf = cost_versions[version]
            decision_pdf = version == quote['version'] and 'approve_final' in available_actions and signing
            if pdf and not decision_pdf and approval_pdf_visible(db, quote, role, user[0], version):
                price_section += f'<p>{attachment_links(f"/quotations/{identity}/approval-pdf/{version}", pdf)}</p>'
        if structured and role == 'sales' and version == quote['version'] and user[0] == quote['result_recipient']:
            estimate = get_estimate(db, identity, version)
            rows = ''.join(f'<li>{escape(product["name"])} · {escape(product["specification"])} · '
                           f'{money(tier["quantity"])} {escape(product["unit"])} · {money(tier_profit(product, tier)["cost"])} đ</li>'
                           for product in estimate['products'] for tier in product['tiers'] if not tier.get('omit'))
            price_section += (f'<details class="quote-analysis"><summary>Giá vốn nội bộ theo phương án</summary>'
                              f'<ul>{rows}</ul></details>')
        if proposed and (structured or not prices) and (role != 'sales' or user[0] in (quote['requester'], quote['result_recipient'])):
            price_section += f'<p class="record-text"><strong>Giá Kinh doanh đề xuất</strong> {escape(proposed)}</p>'
        if not structured and prices and result_visible(quote, version, role):
            delivery = f' · Giao dự kiến {escape(lead)}' if lead else ''
            price_section = (f'<p class="record-text"><strong>Đơn giá KHVT – Kho tính</strong> {escape(prices)}</p>'
                             f'<p>Hiệu lực đến {escape(display_date(expiry))}{delivery}</p>')
            if cost and not (signing and role=='sales'):
                price_section += f'<p class="record-text"><strong>Giá vốn nội bộ</strong> {escape(cost)}</p>'
            approved = version == quote['version'] and quote['state'] in ('final_approved', 'sent')
            if proposed or market or approved:
                label = 'Đơn giá báo khách đã duyệt' if approved else 'Đơn giá Kinh doanh đề xuất'
                price_section += f'<p class="record-text"><strong>{label}</strong> {escape(proposed or prices)}</p>'
        if result_name and result_visible(quote, version, role) and (not signing or role != 'sales'):
            price_section += f'<p>{attachment_links(f"/quotations/{identity}/result-files/{version}", result_name)}</p>'
        if market and (signing or prices and result_visible(quote, version, role)):
            price_section += ('<details class="quote-analysis"><summary>So sánh thị trường và căn cứ đề xuất</summary>'
                              f'<p class="record-text">{escape(market)}</p></details>')
        if version in approvals:
            approver, at, _ = approvals[version]
            price_section += f'<p><strong>Đã duyệt nội dung</strong> · {escape(approver)} · {at} UTC</p>'
        if version in signatures and not (version == quote['version'] and published_pdf):
            name, signer, stamp = signatures[version]
            label = ('PDF đã duyệt · Chưa ký' if version in approvals and approvals[version][2]
                     else 'PDF đã duyệt' if structured else 'Bản đã ký')
            price_section += (f'<p><strong>{label}</strong> · {escape(signer)} · {stamp} UTC</p>'
                              f'<p>{attachment_links(f"/quotations/{identity}/signed-files/{version}", name)}</p>')
        if review:
            reviewer, status, note, feedback, stamp, draft_prices, draft_cost, valid, lead, draft_file = review
            if role != 'sales' or (status == 'approved' and not structured):
                if not prices and role != 'sales' and not structured:
                    if draft_prices:
                        delivery = f' · Giao dự kiến {escape(lead)}' if lead else ''
                        price_section += (f'<p class="record-text"><strong>Dự thảo KHVT – Kho</strong> {escape(draft_prices)}</p>'
                                          f'<p class="record-text"><strong>Giá vốn nội bộ</strong> {escape(draft_cost)}</p>'
                                          f'<p>Hiệu lực đến {escape(display_date(valid))}{delivery}</p>')
                    if draft_file and not result_name:
                        price_section += f'<p>{attachment_links(f"/quotations/{identity}/finance-draft/{version}", draft_file)}</p>'
                        if valid and not draft_prices:
                            price_section += f'<p>Hiệu lực đến hết ngày {escape(display_date(valid))}.</p>'
                decision_label = {'approved': 'Đã duyệt', 'returned': 'Yêu cầu chỉnh sửa', 'pending': 'Đang kiểm tra'}[status]
                price_section += f'<p><strong>KT–NS · {decision_label}</strong> · {escape(reviewer)} {escape(stamp or "")}</p>'
                if note and not (role=='sales' and signing):
                    price_section += f'<p class="record-text">{escape(note)}</p>'
                if feedback and not (role=='sales' and signing):
                    price_section += f'<p>{attachment_links(f"/quotations/{identity}/finance-files/{version}", feedback)}</p>'
        base = f'/quotations/{identity}/files/{version}'
        intake = quote_intake.load(db, identity, version)
        requirements = [attachment_links(base, filename)] if filename else []
        requirements.extend(attachment_links(f'{base}/{ordinal}', name) for ordinal, name in db.execute("""
            SELECT ordinal,name FROM quotation_requirement_files WHERE quotation_id=? AND version=? ORDER BY ordinal
        """, (identity, version)))
        attachment = (f'<section class="quote-file-section"><h2>Tài liệu yêu cầu</h2>'
                      f'<div class="attachments">{"".join(requirements)}</div></section>') if requirements else ''
        specs = ''
        if not (intake and 'products' in intake):
            specs = (f'<div class="quote-legacy-spec"><h2>{escape(product)}</h2>'
                     f'<p class="record-text">{escape(specification)}</p><p>{escape(quantity)}</p></div>')
        content = f'{specs}{intake_summary(intake, file_base=base)}{attachment}{price_section}'
        if version == quote['version']:
            current = (f'<section class="panel quote-current-version" id="quote-version-{version}">'
                       f'<p class="quote-version-caption">Phiên bản {version}</p>'
                       f'{content}</section>')
        else:
            prior_versions.append(f'<details id="quote-version-{version}"><summary>Phiên bản {version} · {escape(product)}</summary>'
                                  f'<p>Hạn báo giá {escape(display_date(due))}</p>{content}</details>')
    actions = f'<section class="panel quote-actions"><h2>Xử lý yêu cầu</h2>{"".join(controls)}</section>' if controls else ''
    archive = (f'<details class="panel quote-fold"><summary>Phiên bản trước</summary>{"".join(prior_versions)}</details>'
               if prior_versions else '')
    timeline = f'<details class="panel quote-fold"><summary>Lịch sử xử lý</summary><ul>{history}</ul></details>' if history else ''
    deletion = ''
    if role == 'admin':
        deletion = f"""<details class="panel quote-delete"><summary>Xóa báo giá</summary>
<p>Thao tác xóa cả các phiên bản, tài liệu đính kèm và lịch sử xử lý của báo giá khỏi ERP.</p>
<form action="/quotations/{identity}" method="post">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
<label>Nhập mã BG-{identity:06d} để xác nhận<input name="confirm_code" maxlength="32" required autocomplete="off"></label>
<button class="quote-decline" name="action" value="delete_quote">Xóa vĩnh viễn báo giá</button></form></details>"""
    sent_notice = ('<p class="panel" role="status"><strong>Yêu cầu này đã được gửi sang KHVT – Kho.</strong> '
                   'ERP đang mở phiếu đã lưu.</p>') if already_sent else ''
    return f"""<div class="quote-detail"><a class="back-link" href="/quotations">← Yêu cầu báo giá</a>
{sent_notice}
{quote_overview(db, quote, primary)}
{validity}{return_note}{decision}{actions}
{current}{archive}{timeline}{deletion}</div>"""


def finance_picker(db, selected, preparer):
    options = ''.join(f'<option value="{escape(name)}"{" selected" if name == selected else ""}>{escape(full or name)}</option>'
                      for name, full in finance_reviewers(db) if name != preparer)
    hint = '' if options else '<p>Chưa có người kiểm tra phù hợp. Liên hệ quản trị viên để cấp quyền KT–NS.</p>'
    return (f'<label>Người kiểm tra KT–NS<select name="finance_reviewer" required>'
            f'<option value="">Chọn người kiểm tra</option>{options}</select></label>{hint}')


def signer_picker(db, selected):
    signers = signing_accounts(db)
    if len(signers) == 1 and not selected:
        selected = next(iter(signers))
    options = ''.join(f'<option value="{escape(name)}"{" selected" if name == selected else ""}>{escape(full)}</option>'
                      for name, full in signers.items())
    hint = '<small>Cấp quyền duyệt cuối báo giá cho người ký tại Quản lý thành viên.</small>' if not options else ''
    return f'<label>Người ký báo giá<select name="signer" required><option value="">Chọn người ký</option>{options}</select>{hint}</label>'
