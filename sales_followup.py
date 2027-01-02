"""Internal sales reminders are derived from real events, never customer appointments."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import median_low

import quotations
import sales_care

URL = '/sales/follow-up'
PENDING_URL = URL + '?tab=pending'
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


def _day(value):
    try:
        return value if date.fromisoformat(value).isoformat() == value else ''
    except (TypeError, ValueError):
        return ''


def _care(role, actor, current, identity=None):
    if role not in ('manager', 'own') or not actor:
        raise PermissionError
    # Appointments follow CRM ownership, falling back to the appointment owner.
    # A quote requester is not automatically entitled to another person's calendar.
    scope, args = sales_care.scoped(role, actor)
    return f"""
        WITH care AS (
            SELECT s.id,s.customer_id,s.kind,s.source_id,s.version,s.due,s.result,
                   row_number() OVER (PARTITION BY s.customer_id,s.kind,s.source_id,s.version
                                      ORDER BY s.id DESC) AS latest,
                   row_number() OVER (PARTITION BY s.customer_id ORDER BY s.result IS NOT NULL,s.due,s.id) AS first_due,
                   max(CASE WHEN s.result IN ('next','done') AND s.handled_on<=?
                                 AND date(s.handled_on,'+0 days')=s.handled_on THEN s.handled_on END)
                       OVER (PARTITION BY s.customer_id) AS last_contact
            FROM sales_care s JOIN customers c ON c.id=s.customer_id WHERE {scope}
              AND (? IS NULL OR s.customer_id=(SELECT customer_id FROM quotations WHERE id=?))
        )""", (current, *args, identity, identity)


def quote_rows(db, role, actor, current, identity=None):
    care, args = _care(role, actor, current, identity)
    rows = sales_care.records(db, f"""{care}
        SELECT q.id,q.version,q.customer_id,c.name AS customer,v.product,v.valid_until,
               coalesce(nullif(c.owner,''),q.requester) AS responsible,
               (SELECT date(created_at,'+7 hours') FROM workplace_events
                WHERE task_id=q.id AND action='sent' ORDER BY id DESC LIMIT 1) AS sent,
               o.stage,o.lost_reason,o.follow_up,f.id AS event_id,f.outcome,f.on_day,f.note,date(f.recorded,'+7 hours') AS recorded_day,
               a.id AS appointment,a.due AS care_due,a.result AS care_result,
               CASE WHEN d.result IS NULL THEN d.id END AS customer_appointment,
               CASE WHEN d.result IS NULL THEN d.due END AS customer_care_due,d.last_contact,
               (SELECT p.id FROM customer_po_lines l JOIN customer_pos p ON p.id=l.po_id
                WHERE p.customer_id=q.customer_id AND l.source LIKE 'quote:'||q.id||':'||q.version||':%'
                ORDER BY p.id LIMIT 1) AS so
        FROM quotations q JOIN customers c ON c.id=q.customer_id
        JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
        LEFT JOIN opportunities o ON o.id=q.opportunity_id AND o.customer_id=q.customer_id
        LEFT JOIN sales_followup_events f ON f.id=(SELECT max(id) FROM sales_followup_events
                 WHERE quote_id=q.id AND version=q.version)
        LEFT JOIN care a ON a.customer_id=q.customer_id AND a.kind='quote' AND a.source_id=q.id
                          AND a.version=q.version AND a.latest=1
        LEFT JOIN care d ON d.customer_id=q.customer_id AND d.first_due=1
        WHERE q.state='sent' AND (? OR coalesce(nullif(c.owner,''),q.requester)=?)
              AND (? IS NULL OR q.id=?)
        ORDER BY q.id DESC""", (*args, role == 'manager', actor, identity, identity))
    day = date.fromisoformat(current)
    for record in rows:
        r = dict(record)
        r['signed'] = r['stage'] == 'contracted' or (r['stage'] != 'lost' and r['outcome'] == 'signed')
        r['lost'] = r['stage'] == 'lost' or (not (r['signed'] or r['so']) and r['outcome'] == 'lost')
        r['sent'] = _day(r['sent']) or None
        r['valid_until'] = _day(r['valid_until'])
        r['paused_until'] = _day(r['follow_up']) if r['stage'] == 'paused' else None
        revisit = _day(r['on_day']) if r['outcome'] == 'wait' else ''
        r['internal_due'] = max(r['paused_until'] or '', revisit)
        r['missing_revisit'] = ((r['stage'] == 'paused' and not r['paused_until'])
                                or (r['outcome'] == 'wait' and not revisit))
        r['date_conflict'] = bool(r['sent'] and (r['sent'] > current
                                  or r['valid_until'] and r['sent'] > r['valid_until']))
        r['pending'] = r['appointment'] and not r['care_result']
        r['reminders'] = []
        r['priority'] = 4
        if not (r['signed'] or r['lost'] or r['so']):
            expiry = r['valid_until']
            if expiry and current <= expiry <= (day + timedelta(days=EXPIRY_DAYS)).isoformat():
                r['reminders'].append('Hết hạn hôm nay' if current == expiry else 'Sắp hết hạn')
                r['priority'] = 0
            if r['date_conflict'] and not r['pending'] and not r['care_result']:
                r['reminders'].append('Đối chiếu ngày gửi và hiệu lực')
            elif r['outcome'] == 'wait' or r['stage'] == 'paused':
                if not r['pending'] and r['missing_revisit']:
                    r['reminders'].append('Thiếu ngày hỏi lại')
                elif not r['pending'] and r['internal_due'] <= current:
                    r['reminders'].append('Đến ngày hỏi lại')
                    r['priority'] = min(r['priority'], 1)
            elif not r['pending'] and (not r['care_result'] or r['outcome'] == 'open'):
                if expiry and expiry < current:
                    r['reminders'].append('Đã hết hạn · Kiểm tra kết quả')
                    r['priority'] = 3
                elif r['sent'] and r['sent'] <= (day - timedelta(days=FOLLOW_DAYS)).isoformat():
                    r['reminders'].append('Hỏi phản hồi')
                    r['priority'] = min(r['priority'], 2)
                elif not r['sent'] and not expiry:
                    r['reminders'].append('Thiếu ngày gửi và hạn hiệu lực')
        yield r


PENDING_STEPS = {
    'final_approved': ('Đối chiếu việc gửi', 'Kiểm tra đúng phiên bản trên email, Zalo và hạn hiệu lực trước khi gửi hoặc xác nhận.'),
    'ready': ('Rà giá để trình', 'Đối chiếu yêu cầu mới nhất với kết quả tính giá. Trình duyệt hoặc đề nghị chỉnh sửa.'),
    'clarify': ('Bổ sung thông tin', 'Đọc yêu cầu của KHVT, kiểm tra tài liệu và gom câu hỏi còn thiếu trước khi liên hệ.'),
}


def pending_groups(db, user, allowed, current):
    """One internal handoff per customer. A quote assignment never grants access to the CRM owner's calendar."""
    if not user or not allowed or 'quote-register' not in allowed:
        return []
    role = sales_care.access(user, allowed)
    if not role or quotations.quote_role(user, allowed) not in ('sales', 'management', 'admin'):
        return []
    actor = user[0]
    care, args = _care(role, actor, current)
    rows = sales_care.records(db, f"""{care}
        SELECT q.id,q.version,q.customer_id,q.state,c.name AS customer,v.product,v.due,
               coalesce(nullif(u.full_name,''),t.owner) AS handler,
               coalesce(u.active=1 AND u.locked=0,0) AS assigned,
               c.owner AS contact,coalesce(nullif(rep.full_name,''),c.owner) AS contact_name,
               coalesce(rep.active=1 AND rep.locked=0,0) AS contact_active,
               CASE WHEN d.result IS NULL THEN d.id END AS appointment,
               CASE WHEN d.result IS NULL THEN d.due END AS care_due,d.last_contact
        FROM quotations q JOIN customers c ON c.id=q.customer_id
        JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
        JOIN workplace_tasks t ON t.id=q.id
        LEFT JOIN users u ON u.username=t.owner
        LEFT JOIN users rep ON rep.username=c.owner
        LEFT JOIN care d ON d.customer_id=q.customer_id AND d.first_due=1
        WHERE q.state IN ('final_approved','ready','clarify') AND t.department='sales'
          AND v.due<? AND (? OR coalesce(nullif(t.owner,''),q.requester)=?)
        ORDER BY CASE q.state WHEN 'final_approved' THEN 0 WHEN 'ready' THEN 1 ELSE 2 END,
                 v.due,q.id""", (*args, current, role == 'manager', actor))
    groups = {}
    for row in rows:
        if not _day(row['due']):
            continue
        key = row['customer_id']
        if key not in groups:
            guidance = []
            if not row['contact_active']:
                guidance.append('Xác nhận một đầu mối CRM trước khi liên hệ.')
            elif role == 'manager':
                guidance.append('Đầu mối CRM · ' + row['contact_name'])
            elif row['contact'] != actor:
                guidance.append('Phối hợp với người phụ trách CRM để tránh liên hệ trùng.')
            if row['last_contact'] == current:
                guidance.append('Đã liên hệ hôm nay. Kiểm tra kết quả trước khi gọi lại.')
            if row['appointment']:
                guidance.append('Đã có lịch hẹn. Xem lịch trước khi liên hệ thêm.')
            groups[key] = dict(customer_id=key, customer=row['customer'], count=0, rows=[],
                               href=f'{PENDING_URL}&customer={key}#customer-{key}', due=row['due'],
                               appointment=row['appointment'], care_due=_day(row['care_due']),
                               guidance=' '.join(guidance) or 'Gom các nội dung cần hỏi trong một lần liên hệ.')
        group = groups[key]
        group['count'] += 1
        group['due'] = min(group['due'], row['due'])
        group['rows'].append({k: row[k] for k in ('id','version','state','product','due','handler','assigned')})
    return list(groups.values())


def _priority(row):
    return row['priority'], row['valid_until'] or '9999', -row['id']


def _next_step(group, current):
    rows = group['rows']
    expired = any(r['valid_until'] and r['valid_until'] < current for r in rows)
    review = group['missing_sent'] or group['missing_expiry'] or any(r['date_conflict'] for r in rows)
    missing_revisit = any(r['missing_revisit'] for r in rows)
    recent = group['last_contact'] == current
    tips = []
    if group['appointment']:
        if not group['care_due']:
            action = 'check'
            tips.append('Đối chiếu ngày hẹn với khách trước khi liên hệ.')
        elif group['care_due'] <= current:
            action = 'appointment'
            tips.append('Mở lịch đã hẹn với khách để kiểm tra và ghi kết quả.')
        else:
            action = 'scheduled'
            tips.append('Khách đã có lịch hẹn sắp tới. Kiểm tra lịch trước khi liên hệ thêm.')
    elif recent:
        action = 'recent'
    elif expired:
        action = 'expired'
    elif group['updated_today'] and not review and not missing_revisit:
        action = 'updated'
        tips.append('Đã có kết quả mới hôm nay. Đọc lại trước khi liên hệ thêm.')
    elif review or missing_revisit:
        action = 'check'
    elif all(r['internal_due'] > current for r in rows):
        action = 'scheduled'
        tips.append('Kiểm tra hiệu lực từng báo giá trong lúc chờ.')
    else:
        action = 'contact'
        tips.append('Hỏi phản hồi cho các phương án đến lượt. Ghi kết quả riêng từng báo giá.')
    if recent:
        tips.append('Đã ghi nhận liên hệ hôm nay. Xem kết quả để tránh gọi trùng.')
    if expired:
        tips.append('Có báo giá đã hết hạn. Rà lại hiệu lực trước khi báo khách.')
    if review:
        tips.append('Đối chiếu ngày gửi và hạn hiệu lực trước khi tư vấn.')
    if missing_revisit:
        tips.append('Kiểm tra ngày hỏi lại còn thiếu trước khi liên hệ.')
    if group['internal_due']:
        latest = date.fromisoformat(group['internal_due'])
        tips.append(f'Ngày nhắc nội bộ tùy phương án, muộn nhất {latest:%d/%m/%Y}. Lịch hẹn khách được ghi riêng.')
    return action, ' '.join(tips)


def customer_groups(rows, current):
    """Group an already scoped quote_rows result. Only actionable quotes go into each card."""
    by_customer = defaultdict(list)
    updated = set()
    for row in rows:
        if row['recorded_day'] == current:
            updated.add(row['customer_id'])
        if not (row['signed'] or row['lost'] or row['so']):
            by_customer[row['customer_id']].append(row)
    groups = []
    for customer_id, active in by_customer.items():
        due = sorted((r for r in active if r['reminders']), key=_priority)
        if not due:
            continue
        first = due[0]
        # A future internal review belongs to its own quote, not the entire customer.
        internal = max((r['internal_due'] for r in active if r['internal_due'] > current), default='')
        group = dict(customer_id=customer_id, customer=first['customer'], rows=due, count=len(due),
                     priority=first['priority'], updated_today=customer_id in updated,
                     appointment=first['customer_appointment'],
                     care_due=_day(first['customer_care_due']), last_contact=_day(first['last_contact']),
                     internal_due=internal, missing_sent=sum(not r['sent'] for r in due),
                     missing_expiry=sum(not r['valid_until'] for r in due))
        group['action'], group['guidance'] = _next_step(group, current)
        groups.append(group)
    return sorted(groups, key=lambda g: _priority(g['rows'][0]))


def history(db, ids):
    result = defaultdict(list)
    if ids:
        # One customer may have many quotes on the same page.
        if len(ids) > 800:
            for start in range(0, len(ids), 800):
                result.update(history(db, ids[start:start + 800]))
            return result
        marks = ','.join('?' for i in ids)
        for row in db.execute(f"""SELECT quote_id,version,outcome,note,on_day,actor,datetime(recorded,'+7 hours')
                    FROM sales_followup_events WHERE quote_id IN ({marks}) ORDER BY id DESC""", ids):
            result[row[0]].append(row[1:])
    return result


def record(db, role, actor, fields, current):
    if not fields.get('quote'):
        raise PermissionError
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
        return row['id']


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
