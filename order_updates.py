"""Workdesk reminders derived from SO sources. No background jobs, tasks or payments."""
from datetime import date, timedelta
from html import escape
from urllib.parse import urlencode

import manufacturing_orders as orders
import so_plan_links
import so_tracking


TOPICS = {'planning': 'KHVT · Tiến độ đơn hàng', 'finance': 'Kế toán · Lịch thu khách hàng'}
FILTERS = {
    'planning': {'late': 'Trễ hẹn', 'forecast': 'Thiếu ngày giao', 'plan': 'Kiểm tra KHSX', 'reply': 'Cần phản hồi'},
    'finance': {'late': 'Quá hạn thu', 'value': 'Thiếu giá trị', 'terms': 'Kiểm tra lịch', 'due': 'Đến hạn 7 ngày'},
}
LIMIT = 12


def date_text(iso):
    return '/'.join(reversed(iso.split('-'))) if iso else 'Chưa có ngày'


def planning(db, current):
    """Only incomplete sales lines. An approved plan is distinct from an actual order."""
    connections = so_plan_links.statuses(db)
    query = f"""
        WITH delivered AS (
            SELECT m.line_id,sum(r.quantity) AS quantity
            FROM delivery_receipts r JOIN quality_dispatches d ON d.id=r.dispatch_id
            JOIN quality_lots q ON q.id=d.lot_id JOIN manufacturing_orders m ON m.id=q.order_id
            GROUP BY m.line_id
        )
        SELECT p.id,l.id,l.product,p.delivery,f.expected,f.response_due,f.updated,trim(f.blocker),
               EXISTS(SELECT 1 FROM manufacturing_orders m JOIN production_plans pub ON pub.id=m.plan_id
                      WHERE m.line_id=l.id AND pub.published_version IS NOT NULL),
               c.name, l.quantity - ({orders.LOT_LOAD} WHERE m.line_id=l.id),l.unit
        FROM customer_pos p JOIN customer_po_lines l ON l.po_id=p.id JOIN customers c ON c.id=p.customer_id
        LEFT JOIN so_line_forecasts f ON f.line_id=l.id
        LEFT JOIN delivered d ON d.line_id=l.id
        WHERE coalesce(d.quantity,0)<l.quantity"""
    threshold = (date.fromisoformat(current) - timedelta(days=3)).isoformat()
    for po, line, product, due, expected, response, stamp, blocker, ordered, customer, remaining, unit in db.execute(query):
        reasons = {}
        if due and due < current:
            reasons['late'] = 'Quá hạn giao, khách chưa nhận đủ'
        elif expected and due and expected > due:
            reasons['late'] = 'Dự kiến vượt hạn giao'
        elif expected and expected < current:
            reasons['late'] = 'Đã qua ngày dự kiến'
        if not expected:
            reasons['forecast'] = 'Cập nhật ngày dự kiến'
        if response and response <= current:
            reasons['reply'] = 'Kiểm tra phản hồi ' + date_text(response)
        elif blocker and (not response or (stamp and stamp <= threshold)):
            reasons['reply'] = 'Rà soát vướng mắc'
        links = connections.get(line, [])
        reserved = so_plan_links.pending(links)
        unplanned = remaining - reserved
        if any(item['issue'] for item in links):
            reasons['plan'] = 'Đối chiếu lại liên kết KHSX'
        elif not (ordered or links):
            reasons['plan'] = 'Chưa nối kế hoạch'
        elif unplanned > 0:
            amount = f'{unplanned:,}'.replace(',', '.')
            reasons['plan'] = f'Còn {amount} {unit} chưa có kế hoạch hoặc lệnh'
        elif reserved:
            reasons['plan'] = 'Đã nối kế hoạch, chờ lập lệnh'
        if reasons:
            detail = f'{customer} · Giao {date_text(due)}'
            if stamp:
                detail += ' · Dự báo cập nhật ' + date_text(stamp)
            yield dict(po=po, name=product, detail=detail, due=due, reasons=reasons,
                       target=f'so-line-{line}', plan_target=f'so-plan-{line}')


def finance(db, current):
    for po, customer in db.execute("""SELECT p.id,c.name FROM customer_pos p
                                      JOIN customers c ON c.id=p.customer_id"""):
        s = so_tracking.collection_status(db, po, current)
        reasons = {}
        if s['overdue']:
            reasons['late'] = 'Quá hạn thu'
        if s['due']:
            reasons['due'] = 'Có đợt thu trong 7 ngày'
        if not s['total']:
            reasons['value'] = 'Xác nhận giá trị đơn'
        if s['void_alert'] or s['stale']:
            reasons['terms'] = 'Đối chiếu lịch sau thay đổi'
        elif s['balance'] is not None and s['balance'] < 0:
            reasons['terms'] = 'Kiểm tra phần thu vượt'
        elif s['unscheduled']:
            reasons['terms'] = 'Bổ sung lịch thu còn thiếu'
        if reasons:
            due = s['next_due']
            detail = 'Hạn thu gần nhất ' + date_text(due) if due else 'Mở đơn để đối chiếu chứng từ'
            target = 'so-collections' if s['total'] and (s['balance'] >= 0) else 'so-finance'
            yield dict(po=po, name=customer, detail=detail, due=due, reasons=reasons, target=target)


def url(topic, state='', page=1):
    args = {'update':topic}
    if state:
        args['filter'] = state
    if page>1:
        args['page'] = page
    return orders.PO_URL + '?' + escape(urlencode(args))


def records(db, scope, topic, current):
    if topic not in TOPICS or not (orders.can_open(scope) and scope[topic] and orders.can_track_po(scope,None)):
        raise PermissionError
    source = planning if topic=='planning' else finance
    return sorted(source(db,current), key=lambda r: ('late' not in r['reasons'], r['due'] or '9999', r['po']))


def links(db, scope, current):
    if not orders.can_open(scope):
        return ''
    options = []
    for key, name in TOPICS.items():
        if not scope[key]:
            continue
        rows = records(db,scope,key,current)
        if not rows:
            continue
        late = sum('late' in r['reasons'] for r in rows)
        label = 'dòng sản phẩm' if key=='planning' else 'đơn'
        text = 'trễ hoặc có nguy cơ trễ' if key=='planning' else 'quá hạn thu'
        note = f' · {late} {text}' if late else ''
        options.append(f'<a href="{url(key)}"><span>{name}</span><strong>{len(rows)}</strong>'
                       f'<small>{len(rows)} {label} cần rà soát{note} →</small></a>')
    return ''.join(options)


def panel(db, scope, current):
    actions = links(db,scope,current)
    if not actions:
        return ''
    return ('<section class="panel desk-updates"><h2>Đơn hàng cần cập nhật</h2>'
            f'<nav class="update-actions" aria-label="Cập nhật đơn hàng">{actions}</nav></section>')


def page(db, scope, current, query):
    topic = query['update'][0]
    all_rows = records(db,scope,topic,current)
    filters = {'':'Tất cả', **FILTERS[topic]}
    state = query.get('filter',[''])[0]
    if state not in filters:
        state = ''
    selected = [r for r in all_rows if not state or state in r['reasons']]
    raw = query.get('page',[''])[0]
    pages = max(1,(len(selected)+LIMIT-1)//LIMIT)
    n = max(1,min(pages,int(raw))) if raw.isascii() and raw.isdecimal() and len(raw)<7 else 1
    choices = []
    for code,label in filters.items():
        count = sum(not code or code in r['reasons'] for r in all_rows)
        mark = ' aria-current="page"' if state==code else ''
        choices.append(f'<a href="{url(topic,code)}"{mark}>{label} · {count}</a>')
    cards = []
    for row in selected[(n-1)*LIMIT:n*LIMIT]:
        path = f'{orders.PO_URL}/{row["po"]}'
        target = row['plan_target'] if state=='plan' or set(row['reasons'])=={'plan'} else row['target']
        description = escape(' · '.join(row['reasons'].values()))
        cards.append(f"""<li><a href="{path}#{target}"><strong>{orders.sales_order_code(row['po'])} · {escape(row['name'])}</strong>
<span>{description}</span><small>{escape(row['detail'])} →</small></a></li>""")
    body = '<ul>' + ''.join(cards) + '</ul>' if cards else '<p>Không còn hồ sơ cần rà soát theo lựa chọn này.</p>'
    pager = ''.join(f'<a href="{url(topic,state,index)}">{label}</a>' for index,label in
                    [(n-1,'← Trang trước'),(n+1,'Trang sau →')] if 1<=index<=pages)
    unit = 'dòng sản phẩm' if topic=='planning' else 'đơn'
    return f"""<section class="panel order-review"><a href="{orders.PO_URL}">← Tất cả đơn bán hàng</a>
<h1>{TOPICS[topic]}</h1><p>{len(selected)}/{len(all_rows)} {unit} cần rà soát. Một hồ sơ có thể vướng nhiều mục.</p>
<nav aria-label="Lọc việc cập nhật">{''.join(choices)}</nav>{body}
<nav aria-label="Trang kết quả">Trang {n}/{pages} {pager}</nav></section>"""
