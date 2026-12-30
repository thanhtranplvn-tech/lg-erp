"""Monthly sales rewards. Currency in whole VND, rates in basis points."""
from collections import defaultdict
from datetime import date, timedelta
import hashlib
import json
import re

from auth import is_ceo, job_title
import sales_care
from so_tracking import amount, financials

URL = '/sales/rewards'
M = 1_000_000
DEFAULT = dict(personal=70, levels=[[i*M, b] for i, b in (
    (0, 30), (300, 35), (500, 40), (1000, 45), (2000, 50), (3000, 55),
    (4000, 60), (5000, 65), (6000, 70), (7000, 75), (8000, 80), (9000, 90), (10000, 100))])


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS sales_reward_policy(
        id INTEGER PRIMARY KEY, period TEXT NOT NULL, config TEXT NOT NULL,
        actor TEXT NOT NULL REFERENCES users(username), recorded TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS sales_reward_close(
        period TEXT PRIMARY KEY, config TEXT NOT NULL, actor TEXT NOT NULL REFERENCES users(username),
        recorded TEXT DEFAULT CURRENT_TIMESTAMP, paid_by TEXT REFERENCES users(username),
        paid_at TEXT, reference TEXT);
    CREATE TABLE IF NOT EXISTS sales_reward_orders(
        po_id INTEGER PRIMARY KEY REFERENCES customer_pos(id), period TEXT NOT NULL REFERENCES sales_reward_close(period),
        owner TEXT NOT NULL REFERENCES users(username), number TEXT NOT NULL, settled TEXT NOT NULL, value INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS sales_rewards_month ON sales_reward_orders(period,owner);
    CREATE TABLE IF NOT EXISTS sales_reward_allocations(
        id INTEGER PRIMARY KEY, period TEXT NOT NULL REFERENCES sales_reward_close(period),
        recipient TEXT NOT NULL REFERENCES users(username), amount INTEGER NOT NULL CHECK(amount>0),
        reason TEXT NOT NULL, actor TEXT NOT NULL REFERENCES users(username), recorded TEXT DEFAULT CURRENT_TIMESTAMP,
        void_by TEXT REFERENCES users(username), void_reason TEXT, void_at TEXT);
    CREATE INDEX IF NOT EXISTS sales_rewards_alloc_period ON sales_reward_allocations(period,id);
    CREATE TABLE IF NOT EXISTS sales_reward_assignments(
        id INTEGER PRIMARY KEY, po_id INTEGER NOT NULL REFERENCES customer_pos(id),
        owner TEXT NOT NULL REFERENCES users(username), actor TEXT NOT NULL REFERENCES users(username),
        reason TEXT NOT NULL, recorded TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS sales_rewards_owner ON sales_reward_assignments(po_id,id);
    """)


def access(user, allowed):
    if user[1] == 'admin' or is_ceo(user):
        return 'director'
    if 'tro ly' in job_title(user) or 'assistant' in job_title(user).split():
        return ''
    return sales_care.access(user, allowed)


def roster(db):
    result = {}
    for row in db.execute("""SELECT username,role,modules,full_name,department,position
                          FROM users WHERE active=1 AND locked=0 AND role='member' ORDER BY full_name,username"""):
        modules = {'crm','sales'} if row[2] is None else row[2].split(',')
        if access(row, modules) in ('own', 'manager'):
            result[row[0]] = row[3] or row[0]
    return result


def following(period):
    return (date.fromisoformat(period+'-01')+timedelta(days=32)).isoformat()[:7]


def valid(period, today):
    return bool(re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', period) and '2026-01' <= period <= today[:7])


def policy(db, period):
    row = db.execute("""SELECT config FROM sales_reward_policy WHERE period<=?
                      ORDER BY period DESC,id DESC LIMIT 1""", (period,)).fetchone()
    return json.loads(row[0]) if row else DEFAULT


def calculate(value, config=DEFAULT):
    levels = config['levels']
    if value > levels[-1][0]:
        return None
    rate = next(rate for threshold, rate in reversed(levels) if value >= threshold)
    gross = (value * rate + 5000) // 10000
    own = (gross * config['personal'] + 50) // 100
    return dict(rate=rate, total=gross, own=own, fund=gross-own)


def check_config(fields):
    try:
        personal = int(fields['personal'])
        rates = fields['rates'].splitlines()
        levels = []
        for line in rates:
            if not line.strip():
                continue
            threshold, rate = line.split()
            if not re.fullmatch(r'[0-9]{1,9}', threshold) or not re.fullmatch(r'[0-9]{1,2}([.,][0-9]{1,2})?', rate):
                raise ValueError
            whole, _, fraction = rate.replace(',', '.').partition('.')
            bp = int(whole)*100 + int(fraction.ljust(2, '0'))
            limit = int(threshold)*M
            if not bp or (levels and (levels[-1][0] >= limit or levels[-1][1] > bp)):
                raise ValueError
            levels.append([limit, bp])
        if not 0 < personal < 100 or not 2 <= len(levels) <= 40 or levels[0][0] != 0:
            raise ValueError
    except (KeyError, ValueError):
        raise ValueError('Kiểm tra tỷ lệ cá nhân (1–99%) và các mốc tăng dần từ 0 triệu, tỷ lệ thưởng dương không giảm.') from None
    return dict(personal=personal, levels=levels)


def settlement(db, identity, today):
    info = financials(db, identity)
    value, running = info['total'], 0
    for e in sorted(info['entries'], key=lambda e: (e['day'], e['id'])):
        if e['kind'] == 'value' or e['void_by'] or e['day'] > today:
            continue
        running += e['amount']
        if value and running >= value:
            return value, e['day'], info['received']
    return value, '', info['received']


def orders(db, today, roster_names, viewer=None):
    """Count a sales order once, on the date receipts first cover its current price."""
    data = defaultdict(list)
    pending, review = [], []
    rows = db.execute("""SELECT p.id,p.number,coalesce(a.owner,nullif(c.owner,''),p.creator),
                       r.owner,r.period,r.value,r.settled
                       FROM customer_pos p JOIN customers c ON c.id=p.customer_id
                       LEFT JOIN sales_reward_assignments a ON a.id=(
                           SELECT max(id) FROM sales_reward_assignments WHERE po_id=p.id)
                       LEFT JOIN sales_reward_orders r ON r.po_id=p.id
                       WHERE ? IS NULL OR coalesce(r.owner,a.owner,nullif(c.owner,''),p.creator)=?
                       ORDER BY p.id""", (viewer, viewer))
    for identity, number, owner, locked_owner, locked_period, locked_value, locked_day in rows:
        value, settled, received = settlement(db, identity, today)
        if locked_period:
            if (settled, value) != (locked_day, locked_value):
                review.append((number, locked_period, 'Đã thay đổi sau chốt kỳ'))
            continue
        if owner not in roster_names:
            review.append((number, settled[:7], 'Cần chỉ định NVKD'))
        elif not value:
            review.append((number, '', 'Chưa xác nhận giá trị đơn'))
        elif not settled:
            pending.append((identity, owner, number, value, received))
        else:
            data[settled[:7]].append((identity, owner, number, value, settled))
    return data, pending, review


def handover_impact(db, customer, today, recipient=''):
    """Project open periods at whole-month rates. No changes to ownership or ledgers."""
    staff = roster(db)
    closed = {r[0] for r in db.execute('SELECT period FROM sales_reward_close')}
    totals, adjustments = defaultdict(int), defaultdict(int)
    summary = dict(count=0, value=0, fixed=0, pending=0, review=0, changes=[],
                   eligible=recipient in staff)
    for identity, client, owner, assigned, locked in db.execute("""
        SELECT p.id,p.customer_id,coalesce(a.owner,nullif(c.owner,''),p.creator),a.id,r.period
        FROM customer_pos p JOIN customers c ON c.id=p.customer_id
        LEFT JOIN sales_reward_orders r ON r.po_id=p.id
        LEFT JOIN sales_reward_assignments a ON a.id=(
            SELECT max(id) FROM sales_reward_assignments WHERE po_id=p.id)
        WHERE p.customer_id=? OR ?<>''""", (customer, recipient)):
        if client == customer and (locked or assigned):
            summary['fixed'] += 1
        if locked or (assigned and not recipient):
            continue
        value, settled, _ = settlement(db, identity, today)
        period = settled[:7]
        if owner in staff and settled and period not in closed:
            totals[period, owner] += value
        if client != customer or assigned:
            continue
        if not value or period in closed:
            summary['review'] += 1
        elif not settled:
            summary['pending'] += 1
        else:
            summary['count'] += 1
            summary['value'] += value
            if recipient:
                if owner in staff:
                    adjustments[period, owner] -= value
                if recipient in staff:
                    adjustments[period, recipient] += value
    for (period, who), delta in sorted(adjustments.items()):
        if not delta:
            continue
        config = policy(db, period)
        before = calculate(totals[period, who], config)
        after = calculate(totals[period, who] + delta, config)
        difference = after['own'] - before['own'] if before and after else None
        summary['changes'].append((period, staff[who], delta, difference))
    return summary


def ledger(db, period, today, viewer=None):
    staff = roster(db)
    live, pending, review = orders(db, today, staff, viewer)
    closed = {p:(json.loads(c),actor,stamp,paid,paid_at,ref) for p,c,actor,stamp,paid,paid_at,ref in
              db.execute("""SELECT period,config,actor,datetime(recorded,'+7 hours'),paid_by,
                            datetime(paid_at,'+7 hours'),reference FROM sales_reward_close""")}
    for key in live.keys() & closed.keys():
        review.extend((o[2],key,'Bổ sung sau chốt kỳ') for o in live[key])
    for key in closed:
        live[key] = []
    for po, key, who, number, value, day in db.execute("""SELECT po_id,period,owner,number,value,settled
            FROM sales_reward_orders WHERE ? IS NULL OR owner=? ORDER BY po_id""", (viewer,viewer)):
        live[key].append((po,who,number,value,day))
    configs = {key:result[0] for key,result in closed.items()}
    totals = {}
    for key in live.keys() | {period}:
        if key not in configs:
            configs[key] = policy(db, key)
        sums = defaultdict(int)
        for _, owner, _, value, _ in live[key]:
            sums[owner] += value
        totals[key] = {u:(v,calculate(v,configs[key])) for u,v in sums.items()}
    allocations = db.execute("""SELECT id,recipient,amount,reason,actor,datetime(recorded,'+7 hours'),void_by,
                 void_reason,datetime(void_at,'+7 hours') FROM sales_reward_allocations
                 WHERE period=? AND (? IS NULL OR recipient=?) ORDER BY id DESC""", (period,viewer,viewer)).fetchall()
    config, people = configs[period], totals[period]
    pool = sum(item['fund'] for _,item in people.values() if item) if viewer is None else None
    spent = sum(a[2] for a in allocations if not a[6])
    blocked = any(not result for _,result in people.values()) or any(key == period for _,key,_ in review)
    assignment_id = db.execute('SELECT max(id) FROM sales_reward_assignments').fetchone()[0]
    version = hashlib.sha256(json.dumps([period,config,live[period],closed.get(period),allocations,staff,assignment_id,
                                        review, pending], sort_keys=True).encode()).hexdigest()
    return dict(config=config, staff=staff, people=people, totals=totals, pool=pool, spent=spent,
                closed=closed.get(period), entries=live[period], pending=pending, review=review,
                allocations=allocations, blocked=blocked, version=version)


def update(db, user, allowed, today, fields):
    role = access(user, allowed)
    action, period, actor = fields.get('action'), fields.get('period',''), user[0]
    if role not in ('director','manager') or (action in ('policy','paid') and role != 'director'):
        raise PermissionError
    if not valid(period,today) or fields.get('confirm') != 'yes':
        raise ValueError('Kiểm tra kỳ thưởng và đánh dấu xác nhận.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if action == 'policy':
            effective = fields.get('effective','')
            if not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', effective) or not following(today[:7]) <= effective <= '9998-12':
                raise ValueError('Chính sách mới áp dụng sớm nhất từ tháng kế tiếp.')
            if str(db.execute('SELECT coalesce(max(id),0) FROM sales_reward_policy').fetchone()[0]) != fields.get('revision'):
                raise ValueError('Chính sách vừa thay đổi. Vui lòng tải lại.')
            db.execute('INSERT INTO sales_reward_policy(period,config,actor) VALUES(?,?,?)',
                       (effective,json.dumps(check_config(fields)),actor))
            return
        state = ledger(db,period,today)
        if fields.get('version') != state['version']:
            raise ValueError('Số liệu vừa thay đổi. Kiểm tra lại trước khi xác nhận.')
        closed = state['closed']
        reason = fields.get('reason','').strip()
        recipient = fields.get('recipient','')
        if action in ('allocate','assign','void','paid') and not 1 <= len(reason) <= 240:
            raise ValueError('Ghi lý do hoặc chứng từ xác nhận, tối đa 240 ký tự.')
        if action in ('assign','allocate') and recipient not in state['staff']:
            raise ValueError('Chọn NVKD đang hoạt động.')
        if action == 'assign':
            po = fields.get('po','')
            if not re.fullmatch(r'[1-9][0-9]{0,17}',po) or not db.execute(
                    'SELECT 1 FROM customer_pos WHERE id=? AND id NOT IN (SELECT po_id FROM sales_reward_orders)',(po,)).fetchone():
                raise ValueError('Chọn đơn chưa chốt thưởng.')
            db.execute('INSERT INTO sales_reward_assignments(po_id,owner,actor,reason) VALUES(?,?,?,?)',
                       (po,recipient,actor,reason))
            return
        if state['blocked']:
            raise ValueError('Đối chiếu các đơn và mốc thưởng còn vướng trước khi xác nhận.')
        if action == 'close':
            if closed or period >= today[:7] or not state['entries']:
                raise ValueError('Chỉ chốt tháng đã kết thúc có doanh số đủ điều kiện và chưa chốt.')
            db.execute('INSERT INTO sales_reward_close(period,config,actor) VALUES(?,?,?)',
                       (period,json.dumps(state['config']),actor))
            db.executemany('INSERT INTO sales_reward_orders(po_id,owner,number,value,settled,period) VALUES(?,?,?,?,?,?)',
                           [(*order,period) for order in state['entries']])
            return
        if not closed or closed[3]:
            raise ValueError('Chỉ phân bổ hoặc xác nhận chi cho kỳ đã chốt và chưa chi.')
        if action == 'allocate':
            value = amount(fields.get('amount','').strip())
            if value > state['pool'] - state['spent']:
                raise ValueError('Số tiền vượt quá quỹ chưa phân bổ.')
            db.execute('INSERT INTO sales_reward_allocations(period,recipient,amount,reason,actor) VALUES(?,?,?,?,?)',
                       (period,recipient,value,reason,actor))
        elif action == 'void':
            changed = db.execute("""UPDATE sales_reward_allocations SET void_by=?,void_reason=?,void_at=CURRENT_TIMESTAMP
                                 WHERE id=? AND period=? AND void_by IS NULL""",
                                 (actor,reason,fields.get('entry',''),period))
            if not changed.rowcount:
                raise ValueError('Khoản phân bổ đã hủy hoặc không thuộc kỳ này.')
        elif action == 'paid':
            db.execute("""UPDATE sales_reward_close SET paid_by=?,paid_at=CURRENT_TIMESTAMP,reference=?
                          WHERE period=?""",(actor,reason,period))
        else:
            raise ValueError('Thao tác không hợp lệ.')
