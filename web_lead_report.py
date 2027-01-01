"""Read-only results for requests received from the website, grouped by submission date."""
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta
from html import escape
from itertools import groupby

import crm
import revenue_sources
import so_tracking
import web_leads as leads
from auth import is_ceo
from manufacturing_orders import LIMIT


URL = leads.URL + '/report'
RANGES = {'7': '7 ngày', '30': '30 ngày', '90': '90 ngày', 'all': 'Tất cả'}
GROUPS = {'source': 'Nguồn', 'market': 'Thị trường', 'campaign': 'Chiến dịch', 'site': 'Website'}


def _verified_net(db, order, month):
    """Use the latest confirmation per month and reject an entire SO if its basis changed."""
    rows = revenue_sources.by_order(db, order)
    if not rows:
        return None
    try:
        gross = so_tracking.financials(db, order)['total']
        basis = f'{gross}:{so_tracking.pricing_basis(db, order)[0]}'
    except (ValueError, TypeError, KeyError):
        return None
    if not isinstance(gross, int) or any(
            not re.fullmatch('[0-9]{4}-(0[1-9]|1[0-2])', period) or not '2027-01' <= period <= month
            or not isinstance(amount, int) or amount < 0 or saved != basis or not reference.strip() or not actor
            for period, amount, saved, reference, actor in rows):
        return None
    net = sum(row[1] for row in rows)
    return net if net <= gross else None


def _quotes(db, rows, dates):
    """A released file is not a sent event or a signed customer contract."""
    quotes = {}
    for lead, quote, version, state, note, outcome in db.execute("""
        SELECT l.id,q.id,q.version,q.state,e.note,f.outcome
        FROM web_leads l JOIN quotations q ON q.opportunity_id=l.opportunity_id AND q.customer_id=l.customer_id
        JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
        LEFT JOIN workplace_events e ON e.id=(SELECT max(id) FROM workplace_events
                    WHERE task_id=q.id AND action='sent')
        LEFT JOIN sales_followup_events f ON f.id=(SELECT max(id) FROM sales_followup_events
                    WHERE quote_id=q.id AND version=q.version)
        WHERE l.submitted_at BETWEEN ? AND ?""", dates):
        row = rows[lead]
        if not row['opportunity_id']:
            continue
        # New workflows write the version into the event. Legacy first versions may omit it.
        sent = (state == 'sent' and note is not None and
                (note.startswith(f'V{version} ·') or version == 1 and not re.match(r'^V[0-9]+', note)))
        quotes[str(quote)] = (row, str(version) if sent else '')
        if sent:
            row['sent'] += 1
            if outcome == 'signed' and row['stage'] != 'lost':
                row['signed'] = True
        elif state == 'sent':
            row['unverified'] += 1
    return quotes


def _orders(db, rows, quotes, dates, financial):
    """Attribute only if every line has a direct, current reference to the very same lead."""
    opportunities = {str(r['opportunity_id']): r for r in rows.values() if r['opportunity_id']}
    lines = db.execute("""
        SELECT p.id,p.customer_id,l.source FROM customer_pos p JOIN customer_po_lines l ON p.id=l.po_id
        WHERE p.customer_id IN (SELECT customer_id FROM web_leads
                                WHERE opportunity_id IS NOT NULL AND submitted_at BETWEEN ? AND ?)
        ORDER BY p.id,l.id""", dates)
    excluded = 0
    for order, items in groupby(lines, key=lambda line: line[0]):
        linked, invalid = set(), False
        for _, customer, source in items:
            parts = source.split(':')
            row, current = None, False
            if len(parts) == 2 and parts[0] == 'op':
                row = opportunities.get(parts[1])
                current = row and row['stage'] == 'contracted'
            elif len(parts) == 4 and parts[0] == 'quote':
                row, version = quotes.get(parts[1], (None, ''))
                current = (version and parts[2] == version and re.fullmatch('[1-9][0-9]?', parts[3])
                           and int(parts[3]) <= LIMIT)
            if row and row['customer_id'] == customer:
                linked.add(row['id'])
            else:
                current = False
            if not current:
                invalid = True
        if not linked:
            continue
        if invalid or len(linked) != 1:
            excluded += 1
            continue
        target = rows[linked.pop()]
        target['orders'] += 1
        if financial:
            net = _verified_net(db, order, dates[1][:7])
            if net is not None:
                target['verified'] += 1
                target['net'] += net
    return excluded


def _cohort(db, now, start, financial):
    dates = (start, now.isoformat(timespec='seconds'))
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    rows = {}
    for result in cursor.execute("""
        SELECT l.id,l.submitted_at,l.contacted_at,l.closed_at,l.start,l.end,l.days,l.source,l.campaign,l.site,
               l.customer_id,l.new_customer,o.id AS opportunity_id,o.stage,coalesce(o.market,l.market) AS market
        FROM web_leads l LEFT JOIN opportunities o ON o.id=l.opportunity_id AND o.customer_id=l.customer_id
                         AND l.status='converted'
        WHERE l.submitted_at BETWEEN ? AND ? ORDER BY l.submitted_at DESC,l.id DESC""", dates):
        rows[result['id']] = dict(result, minutes=leads.elapsed(result, now), signed=result['stage'] == 'contracted',
                                  sent=0, unverified=0, orders=0, verified=0, net=0)
    excluded = 0
    if any(r['opportunity_id'] for r in rows.values()):
        quotes = _quotes(db, rows, dates)
        excluded = _orders(db, rows, quotes, dates, financial)
    return list(rows.values()), excluded


def _metrics(rows, financial):
    contacted = [r for r in rows if r['contacted_at']]
    early = sum(r['minutes'] < 15 for r in contacted)
    due = sum(bool(r['contacted_at']) or r['minutes'] >= 15 for r in rows)
    waiting = sum(not r['contacted_at'] and not r['closed_at'] and r['minutes'] >= 15 for r in rows)
    orders = sum(r['orders'] for r in rows)
    values = [('Yêu cầu', len(rows)), ('Đã liên hệ', f'{len(contacted)}/{len(rows)}'),
              ('Liên hệ trước 15 phút', f'{early}/{due}' if due else 'Chưa đến hạn'),
              ('Chờ từ 15 phút', waiting), ('Cơ hội', sum(bool(r['opportunity_id']) for r in rows)),
              ('Báo giá đã gửi', sum(r['sent'] for r in rows)), ('Đã ký hợp đồng', sum(r['signed'] for r in rows)),
              ('Đơn bán hàng', orders)]
    if financial:
        count = sum(r['verified'] for r in rows)
        total = f"{sum(r['net'] for r in rows):,} đ".replace(',', '.') if count else 'Chưa có số xác nhận'
        values.append((f'Doanh thu thuần · {count}/{orders} đơn' if orders else 'Doanh thu thuần', total))
    items = ''.join(f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in values)
    return f'<dl class="wl-report-summary">{items}</dl>'


def _detail(row):
    sent = datetime.fromisoformat(row['submitted_at'])
    if row['contacted_at']:
        contact = f"Liên hệ sau {row['minutes']} phút"
    elif row['closed_at']:
        contact = 'Đã đóng trước khi liên hệ'
    else:
        contact = f"Đang chờ {row['minutes']} phút"
    outcomes = []
    if row['opportunity_id']:
        outcomes.append(f"Cơ hội #{row['opportunity_id']}")
    if row['sent']:
        outcomes.append(f"{row['sent']} báo giá đã gửi")
    if row['signed']:
        outcomes.append('Đã ký hợp đồng')
    if row['orders']:
        outcomes.append(f"{row['orders']} đơn")
    if row['unverified']:
        outcomes.append('Thiếu căn cứ gửi báo giá')
    extra = f'<span>{" · ".join(outcomes)}</span>' if outcomes else ''
    return (f'<li><a href="{leads.URL}?id={row["id"]}"><strong>WEB-{row["id"]:06d} · {sent:%d/%m/%Y %H:%M}</strong>'
            f'<small>{escape(row["site"])} · {contact}</small>{extra}</a></li>')


def _groups(rows, group, financial):
    groups = defaultdict(list)
    for row in rows:
        key = crm.MARKETS.get(row[group]) if group == 'market' else row[group].strip()
        groups[key].append(row)
    cards = []
    for key, items in sorted(groups.items(), key=lambda pair: -len(pair[1])):
        name = escape(key) if key else 'Chưa xác định'
        details = ''.join(_detail(item) for item in items)
        cards.append(f"""<article class="panel wl-stack"><h2>{name}</h2>{_metrics(items, financial)}
            <details><summary>Xem {len(items)} yêu cầu</summary><ul class="wl-report-drill">{details}</ul></details>
            </article>""")
    return '<div class="wl-report-groups">' + ''.join(cards) + '</div>'


def _navigation(span, group):
    def tabs(label, choices, selected):
        items = []
        for value, title in choices.items():
            current = ' aria-current="page"' if value == selected else ''
            period, kind = (value, group) if choices is RANGES else (span, value)
            items.append(f'<a href="{URL}?range={period}&amp;group={kind}"{current}>{title}</a>')
        return f'<nav class="wl-counts" aria-label="{label}">{"".join(items)}</nav>'

    return tabs('Ngày khách gửi', RANGES, span) + tabs('Nhóm theo', GROUPS, group)


def page(db, role, actor, now, query, *, financial=False):
    if role != 'manager':
        raise PermissionError
    user = leads.authorize(db, role, actor)
    financial = financial is True and (user[1] == 'admin' or is_ceo(user))
    span, group = query.get('range', ['30'])[0], query.get('group', ['source'])[0]
    span = span if span in RANGES else '30'
    group = group if group in GROUPS else 'source'
    now = now.astimezone(leads.LOCAL)
    start = now.date() - timedelta(days=int(span) - 1) if span != 'all' else None
    period = f'Từ {start:%d/%m/%Y}' if start else 'Từ yêu cầu đầu tiên'
    heading = f"""<div class="web-leads"><header class="page-intro module-heading"><div>
        <h1>Hiệu quả tư vấn từ website</h1><p>{period} đến {now:%H:%M · %d/%m/%Y} theo giờ Việt Nam</p></div>
        <nav><a href="{leads.URL}">← Hộp thư</a></nav></header>{_navigation(span, group)}"""
    rows, excluded = _cohort(db, now, start.isoformat() if start else '', financial)
    if not rows:
        return heading + '<section class="panel"><p>Chưa ghi nhận yêu cầu từ website trong kỳ này.</p></section></div>'
    created = sum(r['new_customer'] for r in rows)
    matched = sum(bool(r['customer_id']) for r in rows) - created
    source = sum(bool(r['source'].strip()) for r in rows)
    campaign = sum(bool(r['campaign'].strip()) for r in rows)
    incomplete = sum(r['unverified'] for r in rows)
    caution = (f'<p class="wl-caution">Đã loại {excluded} đơn có nguồn trộn hoặc phiên bản không khớp '
               f'và {incomplete} báo giá thiếu căn cứ gửi.</p>' if excluded or incomplete else '')
    revenue = ("""<p>Doanh thu thuần cộng các tháng đã xác nhận từ 01/2027 đến tháng hiện tại của các đơn đủ căn cứ.
        Mỗi tháng lấy bản xác nhận cuối. Bỏ cả đơn nếu thiếu căn cứ, thay đổi giá trị hoặc vượt tổng đơn.
        Số đơn có dữ liệu được ghi cạnh doanh thu.</p>""" if financial else '')
    return heading + f"""<section class="panel wl-stack"><h2>Kết quả đến hiện tại</h2>{_metrics(rows, financial)}
        <p>{created} yêu cầu tạo khách mới · {matched} khớp khách đã có · {len(rows)-matched-created} chưa nối CRM.</p>
        <p>Ghi nhận nguồn cho {source}/{len(rows)} yêu cầu và chiến dịch cho {campaign}/{len(rows)} yêu cầu.</p>
        {caution}<details><summary>Nguồn và cách tính</summary>
        <p>Lọc theo ngày khách gửi. Mỗi mã gửi được tính một lần trên từng website.
        Website là tên miền gửi yêu cầu. Nguồn và chiến dịch lấy từ biểu mẫu.
        Thị trường lấy từ cơ hội CRM, nếu chưa có thì dùng nhóm tiếp nhận.</p>
        <p>Đã liên hệ dựa trên lần đầu nhân viên ghi nhận. Tỷ lệ trước 15 phút tính trên các yêu cầu đã liên hệ
        hoặc đã chờ đủ 15 phút theo lịch làm việc lúc tiếp nhận. Mục đang chờ loại yêu cầu đã đóng.</p>
        <p>Báo giá cần có xác nhận gửi khách cho phiên bản hiện tại. Hợp đồng tính một lần theo cơ hội đã ký
        trong CRM hoặc kết quả theo dõi mới nhất của báo giá đã gửi, trừ cơ hội đã mất.</p>
        <p>Chỉ tính đơn có mọi dòng cùng dẫn trực tiếp về một yêu cầu qua cơ hội đã ký hoặc đúng phiên bản
        báo giá đã gửi. Bỏ đơn chỉ trùng khách hàng, đơn đặt lại không có liên kết trực tiếp và đơn trộn nguồn.</p>
        {revenue}</details></section>{_groups(rows, group, financial)}</div>"""
