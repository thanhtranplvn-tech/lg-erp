from html import escape

import quality
import product_catalogue
from products import lots, stock, today


def input_field(name, label, *, numeric=False, minimum=0, kind='text'):
    attributes = f'type="number" min="{minimum}" step="1"' if numeric else f'type="{kind}"'
    return f'<label>{label}<input name="{name}" {attributes} required></label>'


def product_page(db, selected, allowed, csrf, error='', *, search=''):
    hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    rows = stock(db)
    finance = bool({'sales', 'finance', 'reports'} & allowed)
    revenue_column = '<th scope="col">Giá trị đã giao</th>' if finance else ''
    lines = []
    for sku_id, code, name, pack, on_hand, held, available, shortage, sales, expiring in rows:
        revenue = f'<td>{sales:,} ₫</td>' if finance else ''
        lines.append(f"""<tr><th scope="row"><a href="/module/products?sku={sku_id}#lg-lots">{escape(code)}</a></th>
<td>{escape(name)} · {escape(pack)}</td><td>{on_hand:,}</td><td>{held:,}</td><td>{available:,}</td><td>{shortage:,}</td><td>{expiring:,}</td>{revenue}</tr>""")
    listing = f"""<div class="directory-scroll"><table class="directory-table">
<thead><tr><th scope="col">Mã SKU</th><th scope="col">Sản phẩm / quy cách</th><th scope="col">Tồn thực tế</th>
<th scope="col">Đã giữ</th><th scope="col">Có thể bán</th><th scope="col">Cần bổ sung</th><th scope="col">Hết hạn trong 60 ngày</th>{revenue_column}</tr></thead>
<tbody>{''.join(lines)}</tbody></table></div>""" if lines else '<p>Chưa có SKU. Tạo mã đầu tiên để theo dõi lô và tồn thành phẩm.</p>'
    sku_form = ''
    if 'sales' in allowed:
        sku_form = f"""<details class="action-panel"{' open' if error else ''}><summary>Tạo sản phẩm</summary><form method="post" action="/products/sku">{hidden}
<p class="subtle">ERP tự cấp mã SKU khi lưu sản phẩm.</p>
<div class="profile-fields">{input_field('name', 'Tên sản phẩm')}
{input_field('pack', 'Quy cách bán')}{input_field('target', 'Tồn mục tiêu', numeric=True)}</div>
<div class="profile-fields"><label>Mã phiên bản công thức<input name="formula_ref" maxlength="120"></label>
<label>Mã phiên bản nhãn<input name="label_ref" maxlength="120"></label>
<label>Mã hồ sơ RA<input name="ra_ref" maxlength="120"></label></div><button>Lưu sản phẩm</button></form></details>"""
    sku = db.execute('SELECT id, sku, name, pack, target, formula_ref, label_ref, ra_ref FROM own_skus WHERE id = ?', (selected,)).fetchone()
    detail = sku_detail(db, sku, allowed, hidden) if sku else ''
    catalogue = product_catalogue.render(db, allowed, selected if sku else None, search)
    channels = ''
    if finance:
        channel_rows = ''.join(
            f'<li><strong>{escape(channel)}</strong><span>{quantity:,} sản phẩm · {value:,} ₫</span></li>'
            for channel, quantity, value in db.execute("""
                SELECT channel, SUM(quantity), SUM(quantity * price)
                FROM own_orders WHERE status = 'shipped' GROUP BY channel ORDER BY SUM(quantity * price) DESC
            """)
        )
        if channel_rows:
            channels = f'<section class="panel"><h2>Giá trị đơn đã giao theo kênh</h2><ul>{channel_rows}</ul></section>'
    return f"""<a class="back-link" href="/">← Tổng quan</a><h1>Sản phẩm Life Gift</h1>
{notice}{catalogue}<section id="lg-stock" class="panel"><h2>Tồn kho theo SKU</h2>{sku_form}{listing}
<p class="subtle">Cần bổ sung = tồn mục tiêu trừ tồn có thể bán. Tồn có thể bán chỉ tính lô đã duyệt, còn hạn và chưa giữ cho đơn.</p></section>{detail}{channels}"""


def sku_detail(db, sku, allowed, hidden):
    sku_id, code, name, pack, target, formula, label, ra = sku
    key = hidden + f'<input type="hidden" name="sku_id" value="{sku_id}">'
    lot_form = ''
    if 'warehouse' in allowed:
        lot_form = f"""<details><summary>Nhập lô thành phẩm</summary><form method="post" action="/products/lot">{key}
<div class="profile-fields">{input_field('lot', 'Mã lô')}{input_field('manufactured', 'Ngày sản xuất', kind='date')}
{input_field('expiry', 'Hạn sử dụng', kind='date')}
{input_field('quantity', 'Số lượng nhập', numeric=True, minimum=1)}</div><button>Ghi nhận lô</button></form></details>"""
    lot_rows = []
    managed = {identity: (case, state) for identity, case, state in db.execute("""
        SELECT l.id,q.id,q.status FROM own_lots l JOIN quality_lots q ON q.id=l.quality_lot_id
        WHERE l.sku_id=?
    """, (sku_id,))}
    for identity, lot, expiry, on_hand, held, qc, qc_by, qa_by, received_by, manufactured in lots(db, sku_id):
        state = {'pending': 'Chờ QC', 'pass': 'QC đạt', 'fail': 'QC không đạt'}[qc]
        if qa_by:
            state = 'QA đã duyệt'
        if expiry < today():
            state += ' · Hết hạn'
        actions = ''
        if qc == 'pending' and 'qc' in allowed:
            actions = f"""<form method="post" action="/products/quality">{key}
<input type="hidden" name="id" value="{identity}"><div class="filters">
<button name="decision" value="pass">QC đạt</button><button name="decision" value="fail">QC không đạt</button></div></form>"""
        if qc == 'pass' and not qa_by and 'qa' in allowed and expiry >= today():
            actions = f"""<form method="post" action="/products/quality">{key}
<input type="hidden" name="id" value="{identity}"><button name="decision" value="release">QA duyệt xuất xưởng</button></form>"""
        if identity in managed:
            case, quality_state = managed[identity]
            state = quality.STATES[quality_state][0]
            if expiry < today():
                state += ' · Hết hạn'
            actions = f'<a href="{quality.URL}/{case}">Hồ sơ chất lượng lô</a>' if 'quality-lots' in allowed else ''
        people = ' · '.join(escape(person) for person in (received_by, qc_by, qa_by) if person)
        legacy = ''
        if not manufactured and 'warehouse' in allowed:
            legacy = f"""<details><summary>Bổ sung ngày sản xuất</summary>
<form method="post" action="/products/lot-date">{key}<input type="hidden" name="id" value="{identity}">
{input_field('manufactured', 'Ngày sản xuất', kind='date')}<button>Lưu ngày sản xuất</button></form></details>"""
        lot_rows.append(f"""<li><strong>{escape(lot)} · {state}</strong>
<span>Ngày sản xuất {escape(manufactured or 'chưa cập nhật')} · Hạn sử dụng {escape(expiry)}</span>
<span>Tồn {on_hand:,} · Giữ {held:,}</span><small>{people}</small>{actions}{legacy}</li>""")
    order_form = ''
    if 'sales' in allowed:
        order_form = f"""<details><summary>Tạo đơn và giữ hàng</summary><form method="post" action="/products/reserve">{key}
<div class="profile-fields">{input_field('customer', 'Khách hàng')}{input_field('channel', 'Kênh bán')}
{input_field('quantity', 'Số lượng', numeric=True, minimum=1)}{input_field('price', 'Đơn giá VND sau chiết khấu', numeric=True)}</div>
<button>Giữ hàng</button></form></details>"""
    orders = ''
    if {'sales', 'delivery', 'finance', 'reports'} & allowed:
        orders = order_listing(db, sku_id, allowed, key)
    return f"""<section id="lg-lots" class="panel"><h2>{escape(code)} · {escape(name)}</h2>
<dl class="profile-fields"><div><dt>Quy cách</dt><dd>{escape(pack)}</dd></div><div><dt>Tồn mục tiêu</dt><dd>{target:,}</dd></div>
<div><dt>Phiên bản công thức</dt><dd>{escape(formula or 'Chưa ghi')}</dd></div>
<div><dt>Phiên bản nhãn</dt><dd>{escape(label or 'Chưa ghi')}</dd></div><div><dt>Hồ sơ RA</dt><dd>{escape(ra or 'Chưa ghi')}</dd></div></dl>
<h3>Lô thành phẩm</h3>{lot_form}<ul>{''.join(lot_rows) or '<li>Chưa có lô.</li>'}</ul></section>{order_form}{orders}"""


def order_listing(db, sku_id, allowed, hidden):
    statuses = {'reserved': 'Đang giữ hàng', 'shipped': 'Đã giao', 'cancelled': 'Đã hủy'}
    cards = []
    for identity, customer, channel, quantity, price, state in db.execute("""
        SELECT id, customer, channel, quantity, price, status FROM own_orders WHERE sku_id = ? ORDER BY id DESC
    """, (sku_id,)):
        allocations = ', '.join(f'{lot} ({number})' for lot, number in db.execute("""
            SELECT own_lots.lot, own_allocations.quantity FROM own_allocations
            JOIN own_lots ON own_lots.id = own_allocations.lot_id WHERE own_allocations.order_id = ?
            ORDER BY own_lots.expiry, own_lots.id
        """, (identity,)))
        controls = ''
        if state == 'reserved':
            for permission, action, label in (('delivery', 'ship', 'Xác nhận giao'), ('sales', 'cancel', 'Hủy giữ hàng')):
                if permission in allowed:
                    controls += f"""<form method="post" action="/products/{action}">{hidden}
<input type="hidden" name="id" value="{identity}"><button>{label}</button></form>"""
        total = f' · {quantity * price:,} ₫' if {'sales', 'finance', 'reports'} & allowed else ''
        cards.append(f"""<li><strong>Đơn LG-{identity:05d} · {escape(customer)}</strong>
<span>{escape(channel)} · {quantity:,} sản phẩm · {statuses[state]}{total}</span>
<span>Lô: {escape(allocations)}</span><div class="filters">{controls}</div></li>""")
    return f'<section class="panel"><h3>Đơn bán theo SKU</h3><ul>{"".join(cards) or "<li>Chưa có đơn bán.</li>"}</ul></section>'
