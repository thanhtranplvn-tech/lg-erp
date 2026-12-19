from html import escape
from urllib.parse import urlencode

from crm import MARKETS
from orders import ORDER_STEPS, order_list


FILTERS = {'all': 'Tất cả', 'open': 'Đang thực hiện', 'late': 'Quá hạn giao', 'closed': 'Đã giao'}


def list_view(db, allowed, csrf, query, focus, error=''):
    orders = order_list(db)
    total = len(orders)
    open_count = sum(order.step < len(ORDER_STEPS) for order in orders)
    late = sum(order.overdue for order in orders)
    term = query.strip()[:120]
    focus = focus if focus in FILTERS else 'all'
    counts = dict(all=total, open=open_count, late=late, closed=total - open_count)
    cards = ''.join(
        f'<a class="decision-card{" decision-overdue" if key == "late" and counts[key] else ""}" href="?{urlencode({"focus": key, "q": term})}"'
        f'{" aria-current=true" if focus == key else ""}><span>{label}</span><strong>{counts[key]:,}</strong></a>'
        for key, label in FILTERS.items()
    )
    entries = []
    for order in orders:
        closed = order.step == len(ORDER_STEPS)
        if (focus == 'closed' and not closed) or (focus == 'open' and closed) or (focus == 'late' and not order.overdue):
            continue
        if term.casefold() not in f'{order.code} {order.customer} {order.product}'.casefold():
            continue
        current = ORDER_STEPS[order.step].department if not closed else 'Đã giao'
        date_label = escape(order.promised or 'Chưa cam kết')
        entries.append(f"""<li><a class="order-entry" href="/orders/{order.id}">
<span><small>{order.code} · {escape(order.customer)}</small><strong>{escape(order.product)}</strong></span>
<span>{escape(current)}<small>{order.step}/{len(ORDER_STEPS)} mốc</small></span>
<span class="{'deadline-late' if order.overdue else ''}">{date_label}</span></a></li>""")
    form = ''
    if {'sales', 'crm'} <= allowed:
        choices = ''.join(
            f'<option value="{identity}">{escape(name)} · {escape(product)}</option>'
            for identity, name, product in db.execute("""
                SELECT o.id,c.name,o.product FROM opportunities o JOIN customers c ON c.id=o.customer_id
                WHERE o.stage != 'lost' AND NOT EXISTS (
                    SELECT 1 FROM contract_orders x WHERE x.opportunity_id=o.id
                ) ORDER BY o.id DESC
            """)
        )
        form = f"""<details class="panel order-create" {'open' if error else ''}><summary>Tạo hồ sơ từ cơ hội CRM</summary>
<form method="post" action="/orders"><input type="hidden" name="csrf" value="{csrf}">
<label>Cơ hội sản phẩm<select name="opportunity" required><option value="">Chọn cơ hội</option>{choices}</select></label>
<div class="profile-fields"><label>Số lượng dự kiến<input type="number" name="quantity" min="1" required></label>
<label>Đơn vị tính<input name="unit" maxlength="40" placeholder="Hộp, chai…" required></label>
<label>Ngày khách mong muốn<input type="date" name="requested"></label></div><button>Tạo hồ sơ</button></form></details>"""
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    return f"""<div class="orders-area"><header class="order-banner"><h1>Hồ sơ đơn gia công</h1>
<p>Từ yêu cầu khách hàng đến giao hàng</p></header>
<div class="decision-grid">{cards}</div>{notice}{form}
<section class="panel"><div class="panel-heading"><h2>Danh sách hồ sơ</h2></div>
<form class="orders-search" method="get" action="/orders"><input type="hidden" name="focus" value="{focus}">
<input name="q" aria-label="Tìm hồ sơ" value="{escape(term)}" placeholder="Mã hồ sơ, khách hàng hoặc sản phẩm" maxlength="120"><button>Tìm hồ sơ</button></form>
<ul class="orders-list">{''.join(entries) or '<li>Không có hồ sơ phù hợp.</li>'}</ul></section></div>"""


def detail_view(db, order, allowed, csrf, error=''):
    milestones = {}
    history = []
    for step, actor, evidence, note, timestamp in db.execute("""
        SELECT step,actor,evidence,note,created_at FROM order_events WHERE order_id=? ORDER BY id DESC
    """, (order.id,)):
        history.append(f'<li><strong>{escape(evidence)}</strong><small>{escape(actor)} · {timestamp} UTC</small>'
                       + (f'<span class="record-text">{escape(note)}</span>' if note else '') + '</li>')
        if step is not None:
            milestones[step] = (actor, evidence)
    timeline = []
    for index, step in enumerate(ORDER_STEPS):
        marker = 'done' if index < order.step else 'current' if index == order.step else 'future'
        state = 'Đã xác nhận' if marker == 'done' else 'Đang chờ xử lý' if marker == 'current' else 'Chưa đến lượt'
        detail = ''
        if index in milestones:
            actor, reference = milestones[index]
            detail = f'<small>{escape(reference)} · {escape(actor)}</small>'
        timeline.append(f'<li class="order-milestone {marker}"><div><strong>{step.title}</strong>'
                        f'<small>{step.department}</small>{detail}</div><span class="tag">{state}</span></li>')
    hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
    next_action = ''
    if order.step < len(ORDER_STEPS):
        step = ORDER_STEPS[order.step]
        text = f'<p>{step.department} · {step.title}</p>'
        if step.permission in allowed:
            text += f"""<form method="post" action="/orders/{order.id}">{hidden}
<input type="hidden" name="step" value="{order.step}"><input type="hidden" name="action" value="advance">
<label>{step.evidence}<input name="evidence" required maxlength="200"></label>
<label>Ghi chú bàn giao<textarea name="note" maxlength="2000"></textarea></label>
<button>Xác nhận mốc</button></form>"""
        next_action = f'<section class="panel"><h2>Mốc đang chờ</h2>{text}</section>'
    schedule = ''
    if 'sales' in allowed and order.step < len(ORDER_STEPS):
        schedule = f"""<details class="panel"><summary>Cập nhật ngày giao cam kết</summary>
<form method="post" action="/orders/{order.id}">{hidden}<input type="hidden" name="action" value="schedule">
<label>Ngày giao cam kết<input type="date" name="promised" value="{order.promised or ''}" required></label><button>Lưu ngày giao</button></form></details>"""
    links = ''.join(
        f'<li><a href="/records/{module}/{identity}">{escape(title)}</a><small>{escape(status)}</small></li>'
        for identity, module, title, status in db.execute("""
            SELECT id,module,title,status FROM work_records WHERE project=? AND kind='live' ORDER BY id DESC
        """, (order.code,))
        if module in allowed
    )
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    country = f' · {escape(order.country)}' if order.country else ''
    return f"""<div class="orders-area"><a class="back-link" href="/orders">← Danh sách đơn gia công</a>
<header class="order-banner"><p>{order.code} · {escape(order.customer)}</p><h1>{escape(order.product)}</h1>
<p>{order.quantity:,} {escape(order.unit)} · {MARKETS.get(order.market, 'Chưa rõ')}{country}</p></header>{notice}
<div class="order-dates profile-fields"><div><small>Khách mong muốn</small><b>{order.requested or 'Chưa ghi'}</b></div>
<div><small>Ngày giao cam kết</small><b class="{'deadline-late' if order.overdue else ''}">{order.promised or 'Chưa cam kết'}</b></div>
<div><small>Tiến độ theo mốc</small><b>{order.step}/{len(ORDER_STEPS)}</b></div></div>
<div class="order-columns"><section class="panel"><h2>Luồng bàn giao</h2><ol class="order-timeline">{''.join(timeline)}</ol></section>
<div>{next_action}{schedule}<section class="panel"><h2>Hồ sơ liên quan</h2>
<ul>{links or '<li>Chưa có hồ sơ nghiệp vụ được gắn mã này.</li>'}</ul></section></div></div>
<details class="panel"><summary>Nhật ký xử lý</summary><ul>{''.join(history)}</ul></details></div>"""
