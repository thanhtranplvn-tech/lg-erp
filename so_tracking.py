"""Operational progress by Sales Order line and cash reconciliation by order."""
import json
import re
import sqlite3
import revenue_sources
from datetime import date, timedelta

from quality import STATES as QUALITY_STATES
from records import field


def initialize(db):
    import deliveries
    deliveries.initialize(db)
    revenue_sources.initialize(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS so_line_forecasts (
            line_id INTEGER PRIMARY KEY REFERENCES customer_po_lines(id), expected TEXT NOT NULL, response_due TEXT NOT NULL,
            blocker TEXT NOT NULL, team TEXT NOT NULL, actor TEXT NOT NULL, updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS so_margin_reviews (
            id INTEGER PRIMARY KEY, po_id INTEGER NOT NULL REFERENCES customer_pos(id),
            basis TEXT NOT NULL, revenue INTEGER NOT NULL, planned INTEGER NOT NULL,
            materials INTEGER NOT NULL, production INTEGER NOT NULL, other INTEGER NOT NULL,
            reference TEXT NOT NULL, actor TEXT NOT NULL, recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS so_margin_order ON so_margin_reviews(po_id,id);
        CREATE TABLE IF NOT EXISTS so_finance_entries (
            id INTEGER PRIMARY KEY, po_id INTEGER NOT NULL REFERENCES customer_pos(id),
            kind TEXT NOT NULL CHECK(kind IN ('value','deposit','receipt')), amount INTEGER NOT NULL CHECK(amount>=0),
            reference TEXT NOT NULL, day TEXT NOT NULL, actor TEXT NOT NULL, basis TEXT NOT NULL DEFAULT '',
            void_by TEXT, void_reason TEXT, void_day TEXT
        );
        CREATE INDEX IF NOT EXISTS so_finance_order ON so_finance_entries(po_id,id);
        CREATE UNIQUE INDEX IF NOT EXISTS so_finance_ref ON so_finance_entries(po_id,reference COLLATE NOCASE)
            WHERE kind IN ('deposit','receipt') AND void_by IS NULL;
        CREATE TABLE IF NOT EXISTS so_collection_plans (
            id INTEGER PRIMARY KEY, po_id INTEGER NOT NULL REFERENCES customer_pos(id),
            total INTEGER NOT NULL CHECK(total>0), basis TEXT NOT NULL, voids TEXT NOT NULL,
            installments TEXT NOT NULL, reference TEXT NOT NULL, reason TEXT NOT NULL,
            actor TEXT NOT NULL REFERENCES users(username), recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS so_collection_order ON so_collection_plans(po_id,id);
    """)


TEAMS = {'planning':'KHVT – Kho', 'production':'Sản xuất', 'qc':'QC', 'qa':'QA', 'sales':'Kinh doanh',
         'ra':'Hồ sơ và nhãn', 'design':'Thiết kế', 'rnd':'R&D', 'finance-hr':'KT–NS', 'management':'Ban giám đốc'}
ORDER_WAIT = {'draft':'KHVT – Kho lập lệnh', 'planning_fix':'KHVT – Kho bổ sung lệnh', 'planning_review':'KHVT – Kho duyệt lệnh',
              'qa_assign':'QA phân công', 'qa_check':'QA kiểm tra lệnh', 'qa_review':'QA duyệt lệnh', 'director':'Ban giám đốc duyệt lệnh'}


def records(db, sql, args):
    cur = db.cursor()
    cur.row_factory = sqlite3.Row
    return cur.execute(sql, args)


def delivery_summary(db):
    """Count complete lines, never add different selling units together."""
    return {key: (total, complete, last_day, missing) for key, total, complete, last_day, missing in db.execute("""
        WITH shipped AS (
            SELECT m.line_id,sum(r.quantity) AS sent,max(r.received_on) AS last_day
            FROM quality_dispatches d JOIN quality_lots q ON q.id=d.lot_id
            JOIN delivery_receipts r ON r.dispatch_id=d.id
            JOIN manufacturing_orders m ON m.id=q.order_id GROUP BY m.line_id
        )
        SELECT l.po_id,count(*),sum(coalesce(s.sent,0)>=l.quantity),max(s.last_day),
               sum(coalesce(s.sent,0)<l.quantity AND coalesce(f.expected,'')='')
        FROM customer_po_lines l LEFT JOIN shipped s ON s.line_id=l.id
        LEFT JOIN so_line_forecasts f ON f.line_id=l.id GROUP BY l.po_id
    """)}


def delivery_status(summary, due, current):
    if not summary or not due:
        return 'missing', 'Thiếu ngày cam kết hoặc dòng sản phẩm'
    total, complete, last, missing = summary
    if total == complete:
        if not last:
            return 'missing', 'Thiếu ngày giao thực tế'
        return ('ontime', 'Giao đủ đúng hạn') if last <= due else ('late', 'Đã giao đủ nhưng trễ hạn')
    if due < current:
        status, label = 'overdue', 'Quá hạn, chưa giao đủ'
    elif due == current:
        status, label = 'today', 'Đến hạn hôm nay'
    else:
        status, label = 'open', 'Đang thực hiện'
    if missing:
        label += f' · {missing} dòng thiếu ngày dự kiến'
    return status, label


def line_progress(db, identity, current):
    data = {r['id']:dict(made=0, released=0, sent=0, received=0, ready=0, quantity=r['quantity'], steps=[], lots=[], receipts=[], forecast=None)
            for r in records(db, 'SELECT id,quantity FROM customer_po_lines WHERE po_id=?', (identity,))}
    lots = records(db, """SELECT m.line_id,m.code AS mo,m.state,m.assignee,b.code,b.state AS phase,q.id AS quality_id,q.status,q.output,q.expiry,
                  (SELECT state FROM quality_specs s WHERE s.lot_id=q.id ORDER BY version DESC LIMIT 1) AS spec,
                  coalesce((SELECT sum(quantity) FROM quality_dispatches d WHERE d.lot_id=q.id),0) AS sent,
                  EXISTS(SELECT 1 FROM quality_material_use x WHERE x.lot_id=q.id) AND NOT EXISTS(
                    SELECT 1 FROM quality_material_use x LEFT JOIN quality_lots i ON i.id=x.material_id
                    WHERE x.lot_id=q.id AND coalesce(i.status,'')<>'released') AS inputs_ok
                  FROM customer_po_lines l JOIN manufacturing_orders m ON m.line_id=l.id
                  LEFT JOIN manufacturing_lots b ON b.order_id=m.id
                  LEFT JOIN quality_lots q ON q.order_id=m.id AND q.lot_code=b.code
                  WHERE l.po_id=? ORDER BY m.id,b.code""", (identity,))
    for lot in lots:
        item = data[lot['line_id']]
        output, sent = lot['output'] or 0, lot['sent']
        released = output if lot['status'] == 'released' else 0
        ready = 0
        if lot['state'] != 'published':
            step = ORDER_WAIT.get(lot['state'], 'KHVT – Kho kiểm tra lệnh')
            if lot['state'] == 'qa_check' and lot['assignee']:
                step += ' · ' + lot['assignee']
        elif lot['status'] == 'released':
            if output <= sent:
                step = 'Đã xuất hết lô'
            elif (lot['expiry'] or '') < current:
                step = 'Kho kiểm tra hạn dùng trước khi xuất'
            elif not lot['inputs_ok']:
                step = 'QA kiểm tra tình trạng lô nguyên liệu'
            else:
                step = 'Kho có thể giao'
                ready = output - sent
        elif lot['status'] == 'pending' and lot['spec']:
            step = {'draft': 'KHVT – Kho lập định mức lô', 'review': 'QA kiểm tra định mức lô',
                    'approved': 'Kho và Sản xuất đối chiếu vật tư trước khi chạy'}[lot['spec']]
        elif lot['status']:
            step = QUALITY_STATES[lot['status']][0]
        else:
            step = {'finished':'QA kiểm tra hồ sơ chất lượng lô', 'running':'Đang sản xuất'}.get(lot['phase'], 'Chờ sản xuất')
        item['made'] += output
        item['released'] += released
        item['sent'] += sent
        item['ready'] += ready
        if step not in item['steps']:
            item['steps'].append(step)
        item['lots'].append((lot['mo'], lot['code'], step, lot['quality_id']))
    for item in data.values():
        item['ready'] = min(item['ready'], max(0, item['quantity'] - item['sent']))
    for row in records(db, """SELECT m.line_id,q.lot_code,d.reference,d.quantity,datetime(d.happened,'+7 hours') AS happened,
                 (SELECT coalesce(sum(quantity),0) FROM delivery_receipts WHERE dispatch_id=d.id) AS received,
                 (SELECT max(received_on) FROM delivery_receipts WHERE dispatch_id=d.id) AS received_on,
                 a.id AS delivery_id FROM quality_dispatches d LEFT JOIN deliveries a ON a.dispatch_id=d.id
                 JOIN quality_lots q ON q.id=d.lot_id JOIN manufacturing_orders m ON m.id=q.order_id
                 JOIN customer_po_lines l ON l.id=m.line_id WHERE l.po_id=? ORDER BY d.id DESC""", (identity,)):
        data[row['line_id']]['receipts'].append(row)
        data[row['line_id']]['received'] += row['received']
    for row in records(db, """SELECT f.* FROM so_line_forecasts f JOIN customer_po_lines l ON l.id=f.line_id
                          WHERE l.po_id=?""", (identity,)):
        data[row['line_id']]['forecast'] = row
    return data


def pricing_basis(db, identity):
    rows = db.execute('SELECT id,quantity,accepted_pricing FROM customer_po_lines WHERE po_id=? ORDER BY id', (identity,)).fetchall()
    basis = json.dumps([(r[0], r[1]) for r in rows])
    confirmed = sum(json.loads(row[2])['total'] for row in rows if row[2])
    complete = bool(rows) and all(row[2] for row in rows)
    return basis, confirmed, complete


def financials(db, identity):
    basis, confirmed, complete = pricing_basis(db, identity)
    total = confirmed if complete else None
    entries = records(db, 'SELECT * FROM so_finance_entries WHERE po_id=? ORDER BY id DESC', (identity,)).fetchall()
    value = next((e for e in entries if e['kind'] == 'value'), None)
    if total is None and value and value['basis'] == basis:
        total = value['amount']
    paid = [e for e in entries if e['kind'] != 'value' and not e['void_by']]
    received = sum(e['amount'] for e in paid)
    return dict(total=total, received=received, deposit=sum(e['amount'] for e in paid if e['kind'] == 'deposit'),
                balance=total - received if total is not None else None, entries=entries)


def collection_basis(db, identity, entries):
    """A new contract value or changed document invalidates even an equal-amount schedule."""
    ref, document = db.execute("""
        SELECT customer_po_ref, (SELECT max(e.id) FROM manufacturing_events e
        JOIN manufacturing_documents d ON d.event_id=e.id WHERE e.po_id=customer_pos.id)
        FROM customer_pos WHERE id=?""", (identity,)).fetchone()
    value = next((e['id'] for e in entries if e['kind']=='value'), None)
    return json.dumps([pricing_basis(db, identity)[0], ref, document, value])


def collection_status(db, identity, current, summary=None):
    """Derive unpaid installments from receipts once, oldest due first. Never post allocations."""
    summary = summary if summary is not None else financials(db, identity)
    total, entries = summary['total'], summary['entries']
    receipts = [e for e in entries if e['kind'] in ('deposit','receipt')
                and not e['void_by'] and e['day'] <= current]
    received = sum(e['amount'] for e in receipts)
    balance = total - received if total is not None else None
    plan = records(db, """SELECT *,date(recorded,'+7 hours') AS stamp FROM so_collection_plans
                          WHERE po_id=? ORDER BY id DESC LIMIT 1""", (identity,)).fetchone()
    terms = json.loads(plan['installments']) if plan else []
    voids = json.dumps(sorted(e['id'] for e in entries if e['void_by']))
    stale = bool(terms) and (plan['total'] != total or plan['basis'] != collection_basis(db, identity, entries))
    void_alert = bool(terms) and plan['voids'] != voids
    valid = bool(terms) and not (stale or void_alert)
    days = {}
    credit = received
    if valid:
        for when, value in terms:
            paid = min(value, credit)
            credit -= paid
            if value > paid:
                days[when] = value - paid
    cutoff = (date.fromisoformat(current) + timedelta(days=6)).isoformat()
    return dict(total=total, balance=balance, received=received, receipts=receipts, stale=stale, void_alert=void_alert,
                valid=valid, updated=plan['stamp'] if plan else '', next_due=min(days, default=''),
                overdue=sum(v for d,v in days.items() if d < current),
                due=sum(v for d,v in days.items() if current <= d <= cutoff),
                unscheduled=max(0, (balance or 0) - sum(days.values())), collection_days=days,
                plan=plan, terms=terms, voids=voids)


def _save_collections(db, identity, actor, fields, current):
    """Append a full replacement under the existing SO revision lock, even on withdrawal."""
    from manufacturing_orders import form_rows

    summary = financials(db, identity)
    total = summary['total']
    if not total or total < 0:
        raise ValueError('Cần xác nhận giá trị đơn trước khi lập lịch dự thu.')
    state = collection_status(db, identity, current, summary)
    reason = fields.get('reason','').strip()
    if len(reason)>240 or (state['plan'] and not reason):
        raise ValueError('Ghi lý do điều chỉnh hoặc đối chiếu lịch thu, tối đa 240 ký tự.')
    terms = []
    if fields.get('withdraw') == '1':
        if not state['terms']:
            raise ValueError('Đơn chưa có lịch dự thu để gỡ.')
        reference = state['plan']['reference']
    else:
        reference = fields.get('reference','').strip()
        if not reference or len(reference)>120:
            raise ValueError('Ghi căn cứ thanh toán theo hợp đồng hoặc phụ lục, tối đa 120 ký tự.')
        for row in form_rows(fields, ('due_on', 'planned_amount')):
            due = day(row['due_on'])
            value = amount(row['planned_amount'])
            if terms and due <= terms[-1][0]:
                raise ValueError('Xếp đợt thu theo ngày tăng dần. Gộp các khoản cùng hạn thành một đợt.')
            terms.append([due, value])
        if sum(value for _,value in terms) > total:
            raise ValueError('Tổng lịch dự thu vượt giá trị đơn gồm VAT. Kiểm tra cả phần tiền cọc.')
        if state['valid'] and state['terms']==terms and state['plan']['reference']==reference:
            raise ValueError('Lịch dự thu không thay đổi.')
    db.execute("""INSERT INTO so_collection_plans(po_id,total,basis,voids,installments,reference,reason,actor)
                  VALUES (?,?,?,?,?,?,?,?)""", (identity,total,collection_basis(db,identity,summary['entries']),
                  state['voids'],json.dumps(terms),reference,reason,actor))


def amount(value):
    if not re.fullmatch(r'(?:[1-9][0-9]*|[1-9][0-9]{0,2}(?:\.[0-9]{3})+)', value) or len(value.replace('.', '')) > 15:
        raise ValueError('Nhập số tiền VND nguyên dương, ví dụ 2.000.000.')
    return int(value.replace('.', ''))


def day(value):
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError('Kiểm tra lại ngày đã nhập.') from None
    return value


def save_tracking(db, scope, identity, fields, current):
    action = fields.get('action')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if action == 'so_forecast':
            authorized = scope['admin'] or scope['planning']
        else:
            authorized = scope['admin'] or scope['finance']
        if not authorized:
            raise PermissionError
        row = db.execute('SELECT revision FROM customer_pos WHERE id=?', (identity,)).fetchone()
        if not row or str(row[0]) != fields.get('revision'):
            raise ValueError('Đơn vừa thay đổi. Kiểm tra dữ liệu mới trước khi lưu.')
        actor = scope['actor']
        if action == 'so_forecast':
            line = fields.get('line', '')
            if not re.fullmatch(r'[1-9][0-9]{0,17}', line) or not db.execute(
                    'SELECT 1 FROM customer_po_lines WHERE po_id=? AND id=?', (identity, line)).fetchone():
                raise ValueError('Chọn đúng sản phẩm của đơn.')
            team, note, expected = fields.get('team', ''), field(fields, 'blocker', 240), fields.get('next_delivery', '')
            if team not in TEAMS or not (expected or note):
                raise ValueError('Chọn phòng phụ trách và nhập ngày dự kiến hoặc lý do đang chờ.')
            if expected:
                day(expected)
            response_due = fields.get('response_due', '')
            if response_due:
                day(response_due)
            db.execute("""INSERT INTO so_line_forecasts VALUES(?,?,?,?,?,?,?) ON CONFLICT(line_id) DO UPDATE SET
                          response_due=excluded.response_due,
                          expected=excluded.expected,blocker=excluded.blocker,team=excluded.team,
                          actor=excluded.actor,updated=excluded.updated""", (line, expected, response_due, note, team, actor, current))
            db.execute("""INSERT INTO manufacturing_events(po_id,actor,action,happened,note,changes)
                          VALUES(?,?,'so_forecast',strftime('%Y-%m-%dT%H:%M:%S','now','+7 hours')||'+07:00',?,'{}')""",
                       (identity, actor, f'Dòng {line} · {TEAMS[team]} · Hạn phản hồi {response_due or "chưa hẹn"} · '
                                       f'Dự kiến giao {expected or "chưa xác nhận"} · {note}'))
        elif action == 'so_collections':
            _save_collections(db, identity, actor, fields, current)
        elif action == 'so_revenue':
            revenue_sources.confirm_order(db, identity, fields, current, actor, financials(db, identity)['total'],
                                          pricing_basis(db, identity)[0])
        elif action == 'so_margin':
            if fields.get('confirmed') != '1':
                raise ValueError('Cần đối chiếu đủ doanh thu thuần và chi phí trước khi xác nhận.')
            ref = field(fields, 'reference', 240)
            if not ref:
                raise ValueError('Ghi chứng từ và căn cứ phân bổ chi phí.')
            revenue = amount(fields.get('revenue', '').strip())
            costs = [0 if fields.get(key, '').strip() == '0' else amount(fields.get(key, '').strip())
                     for key in ('planned', 'materials', 'production', 'other')]
            if not sum(costs[1:]):
                raise ValueError('Kiểm tra lại giá vốn thực tế đang bằng 0.')
            basis, _, _ = pricing_basis(db, identity)
            db.execute("""INSERT INTO so_margin_reviews(po_id,basis,revenue,planned,materials,production,other,reference,actor)
                          VALUES(?,?,?,?,?,?,?,?,?)""", (identity, basis, revenue, *costs, ref, actor))
        elif action == 'so_void':
            reason = field(fields, 'reason', 240, required=True)
            changed = db.execute("""UPDATE so_finance_entries SET void_by=?,void_reason=?,void_day=?
                                  WHERE po_id=? AND id=? AND kind<>'value' AND void_by IS NULL""",
                               (actor, reason, current, identity, fields.get('entry', '')))
            if not changed.rowcount:
                raise ValueError('Khoản thu này đã hủy hoặc thuộc đơn khác.')
        elif action in ('so_cash', 'so_value'):
            value = amount(fields.get('amount', '').strip())
            reference = field(fields, 'reference', 120, required=True)
            kind = 'value' if action == 'so_value' else fields.get('kind', '')
            basis = ''
            when = current
            if action == 'so_value':
                basis, confirmed, complete = pricing_basis(db, identity)
                if value < confirmed and not complete:
                    raise ValueError('Giá trị đơn thấp hơn tổng các dòng đã chốt giá. Kiểm tra lại hợp đồng.')
                if complete:
                    raise ValueError('Đơn đã có giá chốt cho toàn bộ sản phẩm.')
            else:
                if kind not in ('deposit', 'receipt'):
                    raise ValueError('Chọn loại khoản thu.')
                when = day(fields.get('day', ''))
                if when > current:
                    raise ValueError('Ngày thực thu không thể sau hôm nay.')
                if db.execute("""SELECT 1 FROM so_finance_entries WHERE po_id=? AND reference=? COLLATE NOCASE
                                 AND kind<>'value' AND void_by IS NULL""", (identity, reference)).fetchone():
                    raise ValueError('Chứng từ này đã được ghi nhận cho đơn.')
            db.execute("""INSERT INTO so_finance_entries(po_id,kind,amount,reference,day,actor,basis)
                          VALUES(?,?,?,?,?,?,?)""", (identity, kind, value, reference, when, actor, basis))
        else:
            raise ValueError('Thao tác không hợp lệ.')
        db.execute('UPDATE customer_pos SET revision=revision+1 WHERE id=?', (identity,))
    return identity
