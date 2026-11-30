from html import escape

from quotations import ACTIONS, STATES, quote_actions, quote_rows
from workplace import direct_recipients


def text_input(key, label, value='', *, kind='text', limit=160, required=True):
    return (f'<label>{label}<input type="{kind}" name="{key}" value="{escape(value)}" '
            f'maxlength="{limit}"{" required" if required else ""}></label>')


def text_area(key, label, value='', *, limit=2000, required=True):
    return (f'<label>{label}<textarea name="{key}" maxlength="{limit}"'
            f'{" required" if required else ""}>{escape(value)}</textarea></label>')


def specification_fields(values):
    return (
        text_input('product', 'Sản phẩm', values.get('product', ''))
        + text_area('specification', 'Quy cách và yêu cầu', values.get('specification', ''))
        + '<div class="profile-fields">'
        + text_input('quantity', 'Số lượng và đơn vị tính (có thể ghi nhiều mức)', values.get('quantity', ''), limit=100)
        + text_input('due', 'Hạn phản hồi', values.get('due', ''), kind='date')
        + '</div><label>Tài liệu yêu cầu (tối đa 4 MB)<input type="file" name="attachment"></label>'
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
{specification_fields(values)}<button>Gửi KHVT – Kho</button></form></section>"""


def quote_index(db, role):
    new = '<a class="back-link" href="/quotations/new">Tạo yêu cầu báo giá</a>' if role in ('sales', 'admin') else ''
    rows = ''.join(
        f'<a class="work-row" href="/quotations/{row["id"]}"><span>BG-{row["id"]:06d}</span>'
        f'<strong>{escape(row["product"])}<small>KH-{row["customer_id"]:06d} · {escape(row["customer"])}</small></strong>'
        f'<span class="tag">{STATES[row["state"]]} · {escape(row["owner"] or "Chưa phân công")} · Hạn {row["due"]}</span></a>'
        for row in quote_rows(db)
    )
    return f'<h1>Yêu cầu báo giá</h1>{new}<section>{rows or "<p>Chưa có yêu cầu báo giá.</p>"}</section>'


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


def quote_detail(db, quote, user, role, csrf):
    identity = quote['id']
    controls = []
    available_actions = quote_actions(quote, user)
    decision = ''
    if 'approve_final' in available_actions:
        decision = f"""<section class="panel quote-decision"><h2>Duyệt cuối báo giá</h2>
<form method="post" action="/quotations/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
{text_area('note', 'Ghi chú quyết định (bắt buộc khi từ chối)', limit=4000)}
<div class="filters"><button name="action" value="approve_final" formnovalidate>Đồng ý duyệt</button>
<button class="quote-decline" name="action" value="return_final">Từ chối và yêu cầu chỉnh sửa</button></div>
</form></section>"""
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
            fields = text_area('note', 'Ghi chú gửi Tổng giám đốc', limit=4000, required=False)
        elif action == 'return':
            fields = (
                text_area('prices', 'Đơn giá báo khách theo mức số lượng và loại tiền')
                + text_area('internal_cost', 'Giá vốn nội bộ (KHVT – Kho và cấp duyệt)', limit=1000, required=False)
                + text_input('valid_until', 'Hiệu lực đến', kind='date')
                + text_input('lead_time', 'Thời gian giao dự kiến')
                + '<label class="quote-check"><input type="checkbox" name="approval" value="1"> Vượt thẩm quyền, chuyển duyệt</label>'
            )
        elif action == 'revise':
            fields = specification_fields(dict(quote))
        label = ACTIONS[action]
        form = f"""<form action="/quotations/{identity}" method="post" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{quote['revision']}">
<input type="hidden" name="action" value="{action}">{fields}<button>{label}</button></form>"""
        controls.append(f'<details><summary>{label}</summary>{form}</details>' if fields else form)
    history = ''.join(
        f'<li><strong>{ACTIONS[action]} · {escape(actor)}</strong><small>{timestamp} UTC</small>'
        f'<span class="record-text">{escape(note)}</span></li>'
        for action, actor, note, timestamp in db.execute("""
            SELECT action,actor,note,created_at FROM workplace_events WHERE task_id=? ORDER BY id DESC
        """, (identity,))
    )
    versions = []
    for version, product, specification, quantity, due, prices, cost, expiry, lead, filename in db.execute("""
        SELECT version,product,specification,quantity,due,prices,internal_cost,valid_until,lead_time,file_name
        FROM quotation_versions WHERE quotation_id=? ORDER BY version DESC
    """, (identity,)):
        cost_access = role in ('admin', 'planning', 'management')
        published = version < quote['version'] or quote['state'] in ('ready', 'final_review', 'final_approved', 'sent')
        price_section = ''
        if prices and (published or cost_access):
            price_section = (f'<p class="record-text"><strong>Đơn giá báo khách</strong> {escape(prices)}</p>'
                             f'<p>Hiệu lực đến {expiry} · Giao dự kiến {escape(lead)}</p>')
            if cost and cost_access:
                price_section += f'<p class="record-text"><strong>Giá vốn nội bộ</strong> {escape(cost)}</p>'
        attachment = f'<a href="/quotations/{identity}/files/{version}">{escape(filename)}</a>' if filename else ''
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
{decision}
<section><p><strong>{STATES[quote['state']]}</strong> · {escape(quote['owner'] or 'Chưa phân công')}</p>
<p><strong>Mã khách hàng</strong> KH-{quote['customer_id']:06d}</p>
<p>Người gửi {escape(quote['requester'])} · Hạn phản hồi {quote['due']}</p>{''.join(versions)}</section>
{actions}<section class="panel"><h2>Lịch sử xử lý</h2><ul>{history}</ul></section>{deletion}"""
