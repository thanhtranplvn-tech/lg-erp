from html import escape

from crm import customer_list, sales_people
from desk_revenue import money
from products import today
from sales_rewards import handover_impact


HANDOVER_URL = '/customers/handover'


def handover_list(db, query):
    links = ''.join(
        f'<a class="work-row" href="{HANDOVER_URL}/{identity}"><span>KH-{identity:06d}</span>'
        f'<strong>{escape(name)}</strong><span>{escape(owner or "Chưa phân công")}</span></a>'
        for identity, name, _, _, _, _, owner, _ in customer_list(db, query)
    )
    return f"""<header class="page-intro"><h1>Phân công khách hàng</h1>
<p>Chọn khách hàng để giao hoặc bàn giao đầu mối Kinh doanh.</p></header>
<section class="panel"><form method="get" action="{HANDOVER_URL}">
<label>Tìm theo mã, tên khách hàng hoặc nhân viên phụ trách<input name="q" value="{escape(query)}" maxlength="160" type="search"></label>
<button>Tìm</button></form>{links or '<p>Không tìm thấy khách hàng.</p>'}</section>"""


def handover_notice_panel(db, username, csrf):
    notices = ''.join(
        f'<li><form method="post" action="/notifications">'
        f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="handover_event" value="{event}">'
        f'<button class="notice-open" name="action" value="open_handover">KH-{identity:06d} · {escape(name)}</button>'
        f'<span class="record-text">{escape(note)}</span></form></li>'
        for event, identity, name, note in db.execute("""
            SELECT e.id,c.id,c.name,e.note FROM customer_owner_events e JOIN customers c ON c.id=e.customer_id
            WHERE e.next_owner=? AND e.seen=0 ORDER BY e.id DESC
        """, (username,))
    )
    return f'<section class="panel"><h2>Khách hàng được bàn giao</h2><ul>{notices}</ul></section>' if notices else ''


def impact_panel(db, identity, recipient):
    summary = handover_impact(db, identity, today(), recipient)
    pending = db.execute('SELECT count(*) FROM sales_care WHERE customer_id=? AND result IS NULL',
                         (identity,)).fetchone()[0]
    details = ''
    if recipient:
        preview = f'<input type="hidden" name="preview_owner" value="{escape(recipient)}">'
        details = preview + f'<p>Dự kiến chuyển cho <strong>{escape(sales_people(db)[recipient])}</strong></p>'
        rows = []
        if not summary['eligible']:
            details += '<p role="alert">Người nhận chưa thuộc diện tính thưởng NVKD. Cần kiểm tra phân công thưởng theo đơn.</p>'
        for period, label, delta, change in summary['changes']:
            reward = 'chờ duyệt tỷ lệ' if change is None else f'{change:+,} đ'.replace(',', '.')
            sales = f'{delta:+,}'.replace(',', '.')
            rows.append(f'<li>{escape(period)} · <strong>{escape(label)}</strong> · Doanh số {sales} đ'
                        f' · Thưởng cá nhân {reward}</li>')
        if rows:
            details += '<ul>' + ''.join(rows) + '</ul>'
        else:
            details += '<p>Chưa có chênh lệch thưởng tạm tính.</p>'
    return f"""<div class="action-panel" id="handover-impact">
<h3>Ảnh hưởng dự kiến khi bàn giao</h3>
<p>{pending} lịch hẹn đang mở · {summary['count']} đơn đã thu đủ trong kỳ mở · {money(summary['value'])} đ</p>
<p>{summary['pending']} đơn chưa thu đủ · {summary['review']} đơn cần đối chiếu · {summary['fixed']} đơn đã chốt hoặc chỉ định riêng giữ nguyên.</p>
{details}<p class="subtle">Tính theo doanh số cả tháng của từng người và mức thưởng của kỳ. Bản xem trước chưa thay đổi dữ liệu.</p>
</div>"""


def handover_detail(db, identity, csrf, *, values=None, error=''):
    row = db.execute("""
        SELECT c.name,c.owner,coalesce(nullif(u.full_name,''),c.owner,'')
        FROM customers c LEFT JOIN users u ON u.username=c.owner WHERE c.id=?
    """, (identity,)).fetchone()
    if not row:
        raise LookupError
    name, owner, display = row
    values = values or {}
    recipient = values.get('owner', '')
    if recipient == owner or recipient not in sales_people(db):
        recipient = ''
    options = ''.join(
        f'<option value="{escape(username)}"{" selected" if values.get("owner") == username else ""}>'
        f'{escape(label)} · {escape(username)}</option>'
        for username, label in sales_people(db).items() if username != owner
    )
    history = ''.join(
        f'<li><strong>{escape(previous or "Chưa phân công")} → {escape(next_owner)}</strong>'
        f'<small>{escape(actor)} · {created} UTC</small><p class="record-text">{escape(note)}</p></li>'
        for previous, next_owner, actor, note, created in db.execute("""
            SELECT previous_owner,next_owner,actor,note,created_at FROM customer_owner_events
            WHERE customer_id=? ORDER BY id DESC
        """, (identity,))
    )
    notice = f'<p role="alert" class="alert">{escape(error)}</p>' if error else ''
    return f"""<a href="{HANDOVER_URL}" class="back-link">← Phân công khách hàng</a>
<header class="page-intro"><h1>KH-{identity:06d} · {escape(name)}</h1>
<p>Phụ trách hiện tại: {escape(display or 'Chưa phân công')}</p></header>
<section class="panel"><h2>Bàn giao khách hàng</h2>{notice}
<form method="post" action="{HANDOVER_URL}/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="current_owner" value="{escape(owner or '')}">
<label>Nhân viên phụ trách mới<select name="owner" required><option value="">Chọn nhân viên Kinh doanh</option>{options}</select></label>
<button name="action" value="preview" formnovalidate>Xem ảnh hưởng doanh số và thưởng</button>
{impact_panel(db, identity, recipient)}
<label>Lý do bàn giao<textarea name="note" rows="3" maxlength="1000" required>{escape(values.get('note', ''))}</textarea></label>
<button>Lưu bàn giao</button></form></section>
<section class="panel"><h2>Lịch sử bàn giao</h2><ul>{history or '<li>Chưa có lần bàn giao.</li>'}</ul></section>"""
