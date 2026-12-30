"""Internal sales reminders are derived from real events, never customer appointments."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import median_low

import sales_care

URL = '/sales/follow-up'
FOLLOW_DAYS, EXPIRY_DAYS, REORDER_DAYS = 2, 3, 7
OUTCOMES = {'wait': 'Khách đang cân nhắc', 'lost': 'Không chốt', 'signed': 'Đã ký hợp đồng',
            'open': 'Mở lại theo dõi'}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS sales_followup_events (
            id INTEGER PRIMARY KEY, quote_id INTEGER NOT NULL, version INTEGER NOT NULL,
            outcome TEXT NOT NULL CHECK(outcome IN ('wait','lost','signed','open')),
            note TEXT NOT NULL, on_day TEXT NOT NULL DEFAULT '', actor TEXT NOT NULL REFERENCES users(username),
            recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(quote_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS sales_followup_history ON sales_followup_events(quote_id,version,id);
        CREATE INDEX IF NOT EXISTS sales_followup_orders ON customer_po_lines(source,po_id);
        CREATE INDEX IF NOT EXISTS sales_followup_created ON manufacturing_events(po_id,action,id);
    """)


def quote_rows(db, role, actor, current, identity=None):
    if not role:
        raise PermissionError
    rows = sales_care.records(db, """
        SELECT q.id,q.version,c.name AS customer,v.product,v.valid_until,
               coalesce(nullif(c.owner,''),q.requester) AS responsible,
               (SELECT date(created_at,'+7 hours') FROM workplace_events
                WHERE task_id=q.id AND action='sent' ORDER BY id DESC LIMIT 1) AS sent,
               o.stage,o.lost_reason,o.follow_up,f.id AS event_id,f.outcome,f.on_day,f.note,
               a.id AS appointment,a.due AS care_due,a.result AS care_result,
               (SELECT p.id FROM customer_po_lines l JOIN customer_pos p ON p.id=l.po_id
                WHERE p.customer_id=q.customer_id AND l.source LIKE 'quote:'||q.id||':'||q.version||':%'
                ORDER BY p.id LIMIT 1) AS so
        FROM quotations q JOIN customers c ON c.id=q.customer_id
        JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
        LEFT JOIN opportunities o ON o.id=q.opportunity_id AND o.customer_id=q.customer_id
        LEFT JOIN sales_followup_events f ON f.id=(SELECT max(id) FROM sales_followup_events
                 WHERE quote_id=q.id AND version=q.version)
        LEFT JOIN sales_care a ON a.id=(SELECT max(id) FROM sales_care
                 WHERE kind='quote' AND source_id=q.id AND version=q.version)
        WHERE q.state='sent' AND (:manager OR coalesce(nullif(c.owner,''),q.requester)=:actor)
              AND (:identity IS NULL OR q.id=:identity)
        ORDER BY q.id DESC""", dict(manager=role == 'manager', actor=actor, identity=identity))
    day = date.fromisoformat(current)
    for record in rows:
        r = dict(record)
        r['signed'] = r['stage'] == 'contracted' or (r['stage'] != 'lost' and r['outcome'] == 'signed')
        r['lost'] = r['stage'] == 'lost' or (not (r['signed'] or r['so']) and r['outcome'] == 'lost')
        r['paused_until'] = r['follow_up'] if r['stage'] == 'paused' else None
        r['pending'] = r['appointment'] and not r['care_result']
        r['reminders'] = []
        r['priority'] = 4
        if not (r['signed'] or r['lost'] or r['so']):
            expiry = r['valid_until']
            if expiry and current <= expiry <= (day + timedelta(days=EXPIRY_DAYS)).isoformat():
                r['reminders'].append('Hết hạn hôm nay' if current == expiry else 'Sắp hết hạn')
                r['priority'] = 0
            if r['outcome'] == 'wait' or r['paused_until']:
                if max(r['on_day'] or '', r['paused_until'] or '') <= current and not r['pending']:
                    r['reminders'].append('Đến ngày hỏi lại')
                    r['priority'] = min(r['priority'], 1)
            elif not r['pending'] and (not r['care_result'] or r['outcome'] == 'open'):
                if expiry and expiry < current:
                    r['reminders'].append('Đã hết hạn · Kiểm tra kết quả')
                    r['priority'] = 3
                elif r['sent'] and r['sent'] <= (day - timedelta(days=FOLLOW_DAYS)).isoformat():
                    r['reminders'].append('Hỏi phản hồi')
                    r['priority'] = min(r['priority'], 2)
        yield r


def history(db, ids):
    result = defaultdict(list)
    if ids:
        marks = ','.join('?' for i in ids)
        for row in db.execute(f"""SELECT quote_id,version,outcome,note,on_day,actor,datetime(recorded,'+7 hours')
                    FROM sales_followup_events WHERE quote_id IN ({marks}) ORDER BY id DESC""", ids):
            result[row[0]].append(row[1:])
    return result


def record(db, role, actor, fields, current):
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = next(quote_rows(db, role, actor, current, fields.get('quote', '')), None)
        if not row:
            raise PermissionError
        if fields.get('version') != str(row['version']) or fields.get('event') != str(row['event_id'] or 0):
            raise ValueError('Báo giá hoặc kết quả đã thay đổi. Xem lại trước khi lưu.')
        outcome, note = fields.get('outcome'), fields.get('note', '').strip()
        if row['stage'] in ('contracted', 'lost'):
            raise ValueError('Cơ hội đã có kết quả trong CRM. Kiểm tra lại tại CRM.')
        if outcome not in OUTCOMES or not 1 <= len(note) <= 600:
            raise ValueError('Chọn kết quả và ghi lý do hoặc số hợp đồng, tối đa 600 ký tự.')
        if row['so'] and outcome in ('wait', 'lost'):
            raise ValueError('Báo giá đã có đơn bán hàng. Kiểm tra lại kết quả.')
        if (outcome == 'open') != (row['outcome'] in ('lost', 'signed')):
            raise ValueError('Kiểm tra lại kết quả. Cần mở lại trước khi đổi kết quả đã chốt.')
        on_day = ''
        if outcome == 'wait':
            on_day = sales_care.day(fields.get('on_day'), current)
        elif outcome == 'signed':
            on_day = fields.get('on_day', '')
            try:
                if date.fromisoformat(on_day).isoformat() != on_day or on_day > current or (
                        row['sent'] and on_day < row['sent']):
                    raise ValueError
            except ValueError:
                raise ValueError('Ngày ký phải từ ngày gửi báo giá đến hôm nay.') from None
        db.execute("""INSERT INTO sales_followup_events(quote_id,version,outcome,note,on_day,actor)
                      VALUES(?,?,?,?,?,?)""", (row['id'], row['version'], outcome, note, on_day, actor))


def forecasts(db, role, actor, current):
    """One observation per local order date. Never use promised delivery as an order date."""
    if not role:
        raise PermissionError
    rows = sales_care.records(db, """
        SELECT p.customer_id,c.name AS customer,coalesce(nullif(c.owner,''),p.creator) AS responsible,
               p.id AS po,l.id AS line,l.product,l.dosage,l.packaging,l.unit,
               date(e.happened,'+7 hours') AS placed,
               EXISTS(SELECT 1 FROM sales_care s WHERE s.kind='reorder' AND s.source_id=l.id
                      AND s.version=0 AND s.result IS NULL) AS scheduled,
               EXISTS(SELECT 1 FROM sales_care s WHERE s.kind='reorder' AND s.source_id=l.id
                      AND s.version=0 AND s.result IS NOT NULL) AS handled
        FROM customer_pos p JOIN customer_po_lines l ON p.id=l.po_id
        JOIN customers c ON c.id=p.customer_id
        LEFT JOIN manufacturing_events e ON e.id=(SELECT min(id) FROM manufacturing_events
                                                 WHERE po_id=p.id AND action='create')
        WHERE :manager OR coalesce(nullif(c.owner,''),p.creator)=:actor
        ORDER BY p.id,l.id""", dict(manager=role == 'manager', actor=actor))
    groups = defaultdict(list)
    for r in rows:
        spec = tuple(' '.join(r[k].casefold().split()) for k in ('product','dosage','packaging','unit'))
        groups[r['customer_id'], spec].append(r)
    result = []
    for items in groups.values():
        if any(r['scheduled'] or not r['placed'] or r['placed'] > current for r in items):
            continue
        days = sorted({date.fromisoformat(r['placed']) for r in items})[-6:]
        last = items[-1]
        if len(days) < 2 or last['placed'] != days[-1].isoformat() or any(
                r['handled'] and r['placed'] == last['placed'] for r in items):
            continue
        interval = median_low([(b-a).days for a,b in zip(days, days[1:])])
        due = days[-1] + timedelta(days=interval)
        if due <= date.fromisoformat(current) + timedelta(days=REORDER_DAYS):
            result.append(dict(last, due=due.isoformat(), interval=interval, count=len(days)))
    return sorted(result, key=lambda r: r['due'])
