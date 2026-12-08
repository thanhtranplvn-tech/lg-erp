from html import escape

from file_views import attachment_links, batch_upload
from quotations import (
    ACTIONS, STATES, finance_enabled, finance_reviewers, finance_version_visible, quote_actions,
    quote_rows, quote_visible, result_visible, sales_recipients, signed_files, signing_accounts, state_label,
)
from workplace import direct_recipients


SIGNING_HISTORY = {
    'submit_final': 'KT–NS duyệt và trình ký',
    'approve_final': 'Xác nhận đã ký',
    'return_final': 'Trả KHVT – Kho chỉnh sửa',
}


def text_input(key, label, value='', *, kind='text', limit=160, required=True):
    return (f'<label>{label}<input type="{kind}" name="{key}" value="{escape(value)}" '
            f'maxlength="{limit}"{" required" if required else ""}></label>')


def text_area(key, label, value='', *, limit=2000, required=True):
    return (f'<label>{label}<textarea name="{key}" maxlength="{limit}"'
            f'{" required" if required else ""}>{escape(value)}</textarea></label>')


def specification_fields(values, *, signing=False):
    market = text_area('market_comparison', 'Căn cứ giá hoặc so sánh thị trường',
                       values.get('market_comparison', ''), limit=3000) if signing else ''
    return (
        text_input('product', 'Sản phẩm', values.get('product', ''))
        + text_area('specification', 'Quy cách và yêu cầu', values.get('specification', ''))
        + '<div class="profile-fields">'
        + text_input('quantity', 'Số lượng và đơn vị tính (có thể ghi nhiều mức)', values.get('quantity', ''), limit=100)
        + text_input('due', 'Hạn phản hồi', values.get('due', ''), kind='date')
        + '</div>' + market + batch_upload('Tài liệu yêu cầu')
    )


def quote_form(db, csrf, values):
    linked = ''
    selected = values.get('customer_id')
    customer_field = ''
    if values.get('opportunity_id'):
        customer = db.execute("""
            SELECT c.id,c.name FROM opportunities o JOIN customers c ON c.id=o.customer_id WHERE o.id=?
        """, (values['opportunity_id'],)).fetchone()
        linked = (f'<input type="hidden" name="opportunity_id" value="{escape(values["opportunity_id"])}">'
                  '<p class="subtle">Hồ sơ sẽ được liên kết với cơ hội CRM.</p>')
        if customer:
            identity, name = customer
            customer_field = (f'<p><strong>Mã khách hàng</strong> KH-{identity:06d} · {escape(name)}</p>'
                              f'<input type="hidden" name="customer_id" value="{identity}">')
    if not customer_field:
        options = ''.join(
            f'<option value="{identity}"{" selected" if str(identity) == selected else ""}>'
            f'KH-{identity:06d} · {escape(name)}</option>'
            for identity, name in db.execute('SELECT id,name FROM customers ORDER BY name,id')
        )
        customer_field = (f'<label>Mã khách hàng từ CRM<select name="customer_id" required>'
                          f'<option value="">Chọn mã và tên khách hàng</option>{options}</select></label>')
    return f"""<h1>Tạo yêu cầu báo giá</h1><section>
<form method="post" action="/quotations/new" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}">{linked}
<p><strong>Mã báo giá</strong> ERP tự cấp mã BG khi lưu.</p>
{customer_field}
{specification_fields(values, signing=True)}<button>Gửi KHVT – Kho</button></form></section>"""


def quote_index(db, role, *, user=None, csrf=''):
    new = '<a class="back-link" href="/quotations/new">Tạo yêu cầu báo giá</a>' if role in ('sales', 'admin') else ''
    rows = ''.join(
        f'<a class="work-row" href="/quotations/{row["id"]}"><span>BG-{row["id"]:06d}</span>'
        f'<strong>{escape(row["product"])}<small>KH-{row["customer_id"]:06d} · {escape(row["customer"])}</small></strong>'
        f'<span class="tag">{state_label(row)} · {escape(row["owner"] or "Chưa phân công")} · Hạn {row["due"]}</span></a>'
        for row in quote_rows(db) if role != 'finance' or (user and quote_visible(row, user, role))
    )
    settings = ''
    if role == 'admin' and csrf:
        enabled = finance_enabled(db)
        status = 'Đang áp dụng' if enabled else 'Chưa kích hoạt'
        label = 'Tắt áp dụng cho phiên bản hồ sơ cũ' if enabled else 'Bật cho phiên bản hồ sơ cũ'
        settings = f'''<details class="panel"><summary>Cấu hình KT–NS đối với hồ sơ cũ · {status}</summary>
<p>Báo giá mới qua KHVT – Kho, KT–NS và người ký được chỉ định. Cấp quyền tại <a href="/account/approve">Quản lý thành viên</a>.</p>
<form method="post" action="/quotations/finance-settings">
<input type="hidden" name="csrf" value="{csrf}"><button name="enabled" value="{0 if enabled else 1}">{label}</button></form></details>'''
    return f'<h1>Yêu cầu báo giá</h1>{new}{settings}<section>{rows or "<p>Chưa có yêu cầu báo giá.</p>"}</section>'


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


def quote_detail(db, quote, user, role, csrf, values=None):
    identity = quote['id']
    values = values or {}
    controls = []
    available_actions = quote_actions(quote, user)
    signing = quote['signature_required']
    signatures = {number: (name, actor, stamp) for number, name, actor, stamp in signed_files(db, identity, user, role)}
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
            feedback = db.execute("""SELECT note FROM workplace_events WHERE task_id=? AND action='return_final'
                                    ORDER BY id DESC LIMIT 1""", (identity,)).fetchone()
            if feedback:
                return_note = f'<p class="alert"><strong>Người ký yêu cầu chỉnh sửa</strong><br>{escape(feedback[0])}</p>'
    decision = ''
    if 'approve_final' in available_actions and signing:
        decision = f"""<section class="panel quote-decision"><h2>Ký báo giá phiên bản {quote['version']}</h2>
<form method="post" action="/quotations/{identity}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
<label>Bản báo giá đã ký · tối đa 10 MB<input name="attachment" type="file" required></label>
{text_area('note', 'Ghi chú bàn giao', limit=4000, required=False)}
<button name="action" value="approve_final">Xác nhận đã ký và chuyển Kinh doanh</button></form>
<details class="action-panel"><summary>Trả KHVT – Kho chỉnh sửa</summary>
<form method="post" action="/quotations/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
{text_area('note', 'Nội dung cần chỉnh', limit=4000)}
<button class="quote-decline" name="action" value="return_final">Trả KHVT – Kho</button></form></details></section>"""
    elif 'approve_final' in available_actions:
        decision = f"""<section class="panel quote-decision"><h2>Duyệt cuối báo giá</h2>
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
        if action in ('approve_final', 'return_final'):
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
            if action == 'return':
                prior = finance.get(quote['version'])
                if prior and values.get('action') != action:
                    draft.update(dict(zip(('prices', 'internal_cost', 'valid_until', 'lead_time'), prior[5:9])))
                fields = (
                    text_area('prices', 'Đơn giá báo khách theo mức số lượng và loại tiền', draft.get('prices', ''))
                    + text_area('internal_cost', 'Giá vốn nội bộ (chia sẻ cho Kinh doanh khi trả kết quả)', draft.get('internal_cost', ''),
                                limit=1000, required=False)
                    + text_input('valid_until', 'Hiệu lực đến', draft.get('valid_until', ''), kind='date')
                    + text_input('lead_time', 'Thời gian giao dự kiến', draft.get('lead_time', ''))
                    + (finance_picker(db, draft.get('finance_reviewer', quote['finance_reviewer'] or ''), user[0])
                       if quote['finance_required'] else
                       f'<label class="quote-check"><input type="checkbox" name="approval" value="1"'
                       f'{" checked" if draft.get("approval") == "1" else ""}> Vượt thẩm quyền, chuyển duyệt</label>')
                )
            required_file = ' required' if action == 'attach_result' else ''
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
        elif action == 'sent' and signing:
            fields = text_input('channel', 'Kênh gửi khách', values.get('channel', ''), limit=100, required=False)
        elif action == 'revise':
            fields = specification_fields(dict(quote) if not values else values, signing=signing)
        label = 'Gửi KT–NS kiểm tra' if action == 'return' and quote['finance_required'] else ACTIONS[action]
        if action == 'finance_approve' and signing:
            label = 'Duyệt và trình ký'
        form = f"""<form action="/quotations/{identity}" method="post" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
<input type="hidden" name="action" value="{action}">{fields}<button>{label}</button></form>"""
        controls.append(f'<details{" open" if values.get("action") == action else ""}><summary>{label}</summary>{form}</details>'
                        if fields else form)
    history_labels = ACTIONS | SIGNING_HISTORY if signing else ACTIONS
    history = '' if role == 'finance' else ''.join(
        f'<li><strong>{history_labels[action]} · {escape(actor)}</strong><small>{timestamp} UTC</small>'
        f'<span class="record-text">{escape(note)}</span></li>'
        for action, actor, note, timestamp in db.execute("""
            SELECT action,actor,note,created_at FROM workplace_events WHERE task_id=? ORDER BY id DESC
        """, (identity,))
    )
    versions = []
    for version, product, specification, quantity, due, prices, cost, expiry, lead, filename, result_name, proposed, market in db.execute("""
        SELECT version,product,specification,quantity,due,prices,internal_cost,valid_until,lead_time,file_name,result_name,sales_price,market_comparison
        FROM quotation_versions WHERE quotation_id=? ORDER BY version DESC
    """, (identity,)):
        own_review = role == 'finance' and finance_version_visible(db, identity, version, user[0])
        if role == 'finance' and not own_review:
            continue
        price_section = ''
        if prices and result_visible(quote, version, role):
            price_section = (f'<p class="record-text"><strong>Đơn giá KHVT – Kho tính</strong> {escape(prices)}</p>'
                             f'<p>Hiệu lực đến {expiry} · Giao dự kiến {escape(lead)}</p>')
            if cost:
                price_section += f'<p class="record-text"><strong>Giá vốn nội bộ</strong> {escape(cost)}</p>'
            approved = version == quote['version'] and quote['state'] in ('final_approved', 'sent')
            if proposed or market or approved:
                label = 'Đơn giá báo khách đã duyệt' if approved else 'Đơn giá Kinh doanh đề xuất'
                price_section += f'<p class="record-text"><strong>{label}</strong> {escape(proposed or prices)}</p>'
            if result_name and (not signing or role != 'sales'):
                price_section += f'<p>{attachment_links(f"/quotations/{identity}/result-files/{version}", result_name)}</p>'
        if market and (signing or prices and result_visible(quote, version, role)):
            price_section += f'<p class="record-text"><strong>So sánh thị trường và căn cứ đề xuất</strong> {escape(market)}</p>'
        if version in signatures:
            name, signer, stamp = signatures[version]
            price_section += (f'<p><strong>Bản đã ký</strong> · {escape(signer)} · {stamp} UTC</p>'
                              f'<p>{attachment_links(f"/quotations/{identity}/signed-files/{version}", name)}</p>')
        review = finance.get(version)
        if review:
            reviewer, status, note, feedback, stamp, draft_prices, draft_cost, valid, lead, draft_file = review
            if role != 'sales' or status == 'approved':
                if not prices and role != 'sales':
                    price_section += (f'<p class="record-text"><strong>Dự thảo KHVT – Kho</strong> {escape(draft_prices)}</p>'
                                      f'<p class="record-text"><strong>Giá vốn nội bộ</strong> {escape(draft_cost)}</p>'
                                      f'<p>Hiệu lực đến {valid} · Giao dự kiến {escape(lead)}</p>')
                    if draft_file:
                        price_section += f'<p>{attachment_links(f"/quotations/{identity}/finance-draft/{version}", draft_file)}</p>'
                decision_label = {'approved': 'Đã duyệt', 'returned': 'Yêu cầu chỉnh sửa', 'pending': 'Đang kiểm tra'}[status]
                price_section += f'<p><strong>KT–NS · {decision_label}</strong> · {escape(reviewer)} {escape(stamp or "")}</p>'
                if note:
                    price_section += f'<p class="record-text">{escape(note)}</p>'
                if feedback:
                    price_section += f'<p>{attachment_links(f"/quotations/{identity}/finance-files/{version}", feedback)}</p>'
        base = f'/quotations/{identity}/files/{version}'
        requirements = [attachment_links(base, filename)] if filename else []
        requirements.extend(attachment_links(f'{base}/{ordinal}', name) for ordinal, name in db.execute("""
            SELECT ordinal,name FROM quotation_requirement_files WHERE quotation_id=? AND version=? ORDER BY ordinal
        """, (identity, version)))
        attachment = f'<div class="record attachments">{"".join(requirements)}</div>' if requirements else ''
        versions.append(f"""<details{' open' if version == quote['version'] else ''}><summary>Phiên bản {version} · {escape(product)}</summary>
<p class="record-text">{escape(specification)}</p><p>{escape(quantity)} · Hạn phản hồi {due}</p>{attachment}{price_section}</details>""")
    actions = f'<section class="panel"><h2>Xử lý yêu cầu</h2>{"".join(controls)}</section>' if controls else ''
    deletion = ''
    if role == 'admin':
        deletion = f"""<details class="panel quote-delete"><summary>Xóa báo giá</summary>
<p>Thao tác xóa cả các phiên bản, tài liệu đính kèm và lịch sử xử lý của báo giá khỏi ERP.</p>
<form action="/quotations/{identity}" method="post">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
<label>Nhập mã BG-{identity:06d} để xác nhận<input name="confirm_code" maxlength="32" required autocomplete="off"></label>
<button class="quote-decline" name="action" value="delete_quote">Xóa vĩnh viễn báo giá</button></form></details>"""
    return f"""<a class="back-link" href="/quotations">← Yêu cầu báo giá</a>
<h1>BG-{identity:06d} · {escape(quote['customer'])}</h1>
{decision}{return_note}
<section><p><strong>{state_label(quote)}</strong> · {escape(quote['owner'] or 'Chưa phân công')}</p>
<p><strong>Mã khách hàng</strong> KH-{quote['customer_id']:06d}</p>
<p>Người gửi {escape(quote['requester'])} · Hạn phản hồi {quote['due']}</p>{''.join(versions)}</section>
{actions}{f'<section class="panel"><h2>Lịch sử xử lý</h2><ul>{history}</ul></section>' if history else ''}{deletion}"""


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
