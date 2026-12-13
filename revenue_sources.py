"""Separate historical statement totals from net amounts confirmed per sales order."""
import re
from html import escape


def statement(db):
    row = db.execute("""SELECT id,period,net,prior FROM revenue_statements ORDER BY id DESC LIMIT 1""").fetchone()
    return tuple(row) if row else (0, '', None, None)


def publish_statement(db, actor, current, fields, amount):
    with db:
        db.execute('BEGIN IMMEDIATE')
        version, previous, net, prior = statement(db)
        if fields.get('statement_version') != str(version):
            raise ValueError('Báo cáo vừa thay đổi. Vui lòng mở lại bảng.')
        if fields.get('action') == 'withdraw_statement':
            if net is None:
                raise ValueError('Chưa công bố báo cáo.')
            period, value, other = previous, None, None
        else:
            period = fields.get('period', '')
            if not re.fullmatch(r'2026-(0[1-9]|1[0-2])', period) or period >= current[:7]:
                raise ValueError('Chọn tháng kết thúc báo cáo đã qua trong năm 2026.')
            value = amount(fields.get('net', ''), period)
            other = amount(fields.get('prior', ''), period)
            if value is None or value < 0 or (other is not None and other < 0):
                raise ValueError('Kiểm tra số liệu doanh thu thuần tại mã 10.')
            if (period, value, other) == (previous, net, prior):
                raise ValueError('Báo cáo này đã được công bố.')
        db.execute('INSERT INTO revenue_statements(period,net,prior,actor) VALUES (?,?,?,?)',
                   (period, value, other, actor))


def statement_form(db, current, csrf, url, money, draft=None):
    if current[:7] <= '2026-01':
        return ''
    version, period, net, prior = statement(db)
    latest = min(12, int(current[5:7])-1) if current[:4] == '2026' else 12
    draft = draft or {}
    if draft.get('action') != 'publish_statement' or draft.get('statement_version') != str(version):
        draft = {}
    options = ''
    for m in range(1, latest+1):
        key = f'2026-{m:02d}'
        selected = ' selected' if draft.get('period') == key else ''
        options += f'<option value="{key}"{selected}>Tháng {m:02d}/2026</option>'
    withdraw = ('<button name="action" value="withdraw_statement" formnovalidate>Thu hồi báo cáo tạm</button>'
                if net is not None else '')
    history = []
    for month, value, other, actor, stamp in db.execute("""
            SELECT period,net,prior,actor,datetime(recorded,'+7 hours') FROM revenue_statements ORDER BY id DESC LIMIT 18"""):
        note = 'Thu hồi' if value is None else f'{money(value)} đ · Kỳ trước {money(other) or "—"}'
        history.append(f'<li>{stamp[8:10]}/{stamp[5:7]}/{stamp[:4]} {stamp[11:16]} · {escape(actor)} · '
                       f'Tháng 01–{month[5:]}/2026 · {note}</li>')
    trail = ('<details><summary>Lịch sử báo cáo gần nhất</summary><ul>' + ''.join(history) + '</ul></details>'
             if history else '')
    return f"""<details class="panel rev-panel" id="bctc"{" open" if net is None or draft else ""}>
<summary>Nạp doanh thu lũy kế 2026 · B02-DN</summary>
<p>Chọn PDF báo cáo tài chính hoặc nhập tay mã 10. Trình duyệt đọc tệp ngay trên máy. Chỉ kỳ báo cáo và số doanh thu được gửi khi bạn xác nhận.</p>
<form action="{url}" method="post" data-statement>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="statement_version" value="{version}">
<label>Chọn PDF (tối đa 10 MB) hoặc JSON<input type="file" accept=".pdf,.json" data-import-statement></label>
<span role="status" data-import-note></span>
<div class="statement-fields">
<label>Lũy kế từ tháng 01 đến<select name="period" required><option value="">Chọn tháng</option>{options}</select></label>
<label>Kỳ này (đồng)<input name="net" value="{escape(draft.get('net', ''))}" maxlength="20" inputmode="numeric" required></label>
<label>Kỳ trước (nếu có)<input name="prior" value="{escape(draft.get('prior', ''))}" maxlength="20" inputmode="numeric"></label></div>
<label class="rev-check"><input type="checkbox" name="confirm" value="yes" required>
Tôi xác nhận cập nhật số lũy kế cho toàn công ty. Báo cáo này tách riêng với số từng tháng.</label>
<div class="statement-actions"><button name="action" value="publish_statement">Công bố tạm</button>{withdraw}</div>
</form>{trail}</details>"""


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS revenue_statements (
            id INTEGER PRIMARY KEY, period TEXT NOT NULL, net INTEGER, prior INTEGER,
            actor TEXT NOT NULL, recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS so_monthly_revenue (
            id INTEGER PRIMARY KEY, po_id INTEGER NOT NULL REFERENCES customer_pos(id),
            period TEXT NOT NULL, net INTEGER NOT NULL CHECK(net>=0), basis TEXT NOT NULL,
            reference TEXT NOT NULL, actor TEXT NOT NULL, recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS so_revenue_order ON so_monthly_revenue(po_id,period,id);
        CREATE INDEX IF NOT EXISTS so_revenue_period ON so_monthly_revenue(period,po_id,id);
    """)


def by_order(db, identity):
    return db.execute("""SELECT period,net,basis,reference,actor FROM so_monthly_revenue
                       WHERE id IN (SELECT max(id) FROM so_monthly_revenue WHERE po_id=? GROUP BY period)
                       ORDER BY period DESC""", (identity,)).fetchall()


def confirm_order(db, identity, fields, current, actor, gross, basis):
    period = fields.get('period', '')
    if not re.fullmatch(r'[0-9]{4}-(?:0[1-9]|1[0-2])', period) or not '2027-01' <= period <= current[:7]:
        raise ValueError('Chọn tháng từ 01/2027 đến tháng hiện tại.')
    ref = fields.get('reference', '').strip()
    if not ref or len(ref) > 120 or fields.get('confirmed') != '1':
        raise ValueError('Ghi căn cứ và xác nhận phần doanh thu của đơn trong tháng.')
    from so_tracking import amount
    raw = fields.get('net', '').strip()
    net = 0 if raw == '0' else amount(raw)
    if net < 0 or (gross is None and net):
        raise ValueError('Cần chốt giá trị đơn và nhập số tiền từ 0 đồng.')
    previous = by_order(db, identity)
    if net and net + sum(row[1] for row in previous if row[0] != period) > gross:
        raise ValueError('Tổng doanh thu các tháng vượt giá trị hợp đồng của đơn. Kiểm tra lại số đã phân bổ.')
    db.execute("""INSERT INTO so_monthly_revenue(po_id,period,net,basis,reference,actor)
                  VALUES(?,?,?,?,?,?)""", (identity, period, net, f'{gross}:{basis}', ref, actor))


def monthly_totals(db, periods):
    from so_tracking import financials, pricing_basis
    if max(periods) < '2027-01':
        return {}
    totals = {}
    orders = db.execute("""SELECT DISTINCT po_id FROM so_monthly_revenue
                          WHERE period BETWEEN ? AND ?""", (max(min(periods), '2027-01'), max(periods)))
    for identity, in orders:
        rows = by_order(db, identity)
        gross = financials(db, identity)['total']
        current_basis = f'{gross}:{pricing_basis(db, identity)[0]}'
        stale = (gross is None or sum(r[1] for r in rows) > gross or
                 any(r[1] and r[2] != current_basis for r in rows))
        for period, amount, *_ in rows:
            if period in periods:
                total = totals.get(period, 0)
                totals[period] = None if stale or total is None else total + amount
    return totals
