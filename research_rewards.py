"""Product-level R&D assignments and immutable, independently reviewed awards."""
import json
import sqlite3
from collections import Counter

from auth import is_ceo, user_departments
from records import research_people
from sales_rewards import valid
from workplace import notify_people, task_event

URL = '/research/rewards'
ROLES = ('Trưởng nhóm', 'Phó nhóm kỹ thuật', 'Phó nhóm công thức · phân công và đề xuất',
         'Thành viên 1', 'Thành viên 2', 'Thành viên 3')
AMOUNTS = (4_000_000, 8_000_000)
FUND_PERCENT = 30
STATES = {'assign':'Đã giao', 'report':'Đã báo kết quả', 'submit':'Chờ Giám đốc duyệt',
          'return':'Cần bổ sung', 'approve':'Đã duyệt', 'paid':'Đã chi thưởng'}
FINAL = ('approve', 'paid')


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS rd_teams(
            id INTEGER PRIMARY KEY, actor TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
            lead TEXT NOT NULL REFERENCES users(username), tech TEXT NOT NULL REFERENCES users(username),
            formula TEXT NOT NULL REFERENCES users(username), first TEXT NOT NULL REFERENCES users(username),
            second TEXT NOT NULL REFERENCES users(username), third TEXT NOT NULL REFERENCES users(username));
        CREATE TABLE IF NOT EXISTS rd_events(
            id INTEGER PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL, period TEXT NOT NULL,
            action TEXT NOT NULL, actor TEXT NOT NULL REFERENCES users(username),
            performer TEXT NOT NULL REFERENCES users(username), team INTEGER NOT NULL REFERENCES rd_teams(id),
            amount INTEGER NOT NULL, note TEXT NOT NULL, distribution TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS rd_history ON rd_events(source,id);
        CREATE UNIQUE INDEX IF NOT EXISTS rd_award ON rd_events(source) WHERE action='approve';
        CREATE UNIQUE INDEX IF NOT EXISTS rd_payment ON rd_events(source) WHERE action='paid';
        CREATE TABLE IF NOT EXISTS rd_fund_expenses(
            id INTEGER PRIMARY KEY, actor TEXT NOT NULL REFERENCES users(username),
            amount INTEGER NOT NULL CHECK(amount>0), note TEXT NOT NULL, day TEXT NOT NULL,
            created TEXT DEFAULT CURRENT_TIMESTAMP);
    """)


def eligible(user, allowed):
    return is_ceo(user) or ('rnd' in allowed and 'rnd' in user_departments(user))


def directors(db):
    return {u[0] for u in db.execute("""SELECT username,role,modules,full_name,department,position
               FROM users WHERE department='management'""") if is_ceo(u)}


def candidates(db):
    locked = {u for u, in db.execute('SELECT username FROM users WHERE locked=1')}
    return {u:name for u,name in research_people(db).items() if u not in locked}


def team(db):
    return db.execute('SELECT id,lead,tech,formula,first,second,third FROM rd_teams ORDER BY id DESC LIMIT 1').fetchone() or (0,)


def set_team(db, actor, members):
    people = candidates(db)
    if len(members) != 6 or len(set(members)) != 6 or any(u not in people for u in members) or members[2] in directors(db):
        raise ValueError('Chọn 6 tài khoản R&D khác nhau đang hoạt động.')
    db.execute('INSERT INTO rd_teams(actor,lead,tech,formula,first,second,third) VALUES(?,?,?,?,?,?,?)',
               (actor,*members))


def role(user, allowed, current):
    if not eligible(user, allowed):
        raise PermissionError
    if is_ceo(user):
        return 'director'
    if current[0] and current[3] == user[0]:
        return 'coordinator'
    return 'member'


def team_amount(amount):
    return amount - amount*FUND_PERCENT//100


def split(amount, members, performer):
    # 36 parts for roles and 24 for delivery, all from the team's 70%.
    # Use exact weights instead of the rounded percentages displayed in Excel.
    if amount not in AMOUNTS or len(members) != 6 or len(set(members)) != 6:
        raise ValueError('Kiểm tra mức thưởng và danh sách nhóm R&D.')
    pool = team_amount(amount)
    shares = {u:(pool*p+30)//60 for u,p in zip(members,(13,10,10,1,1,1))}
    shares[performer] = shares.get(performer,0) + pool*40//100
    shares[members[0]] += pool - sum(shares.values())
    return shares


def sources(db):
    """Only released CRM lines (immutable at release) and real, standalone R&D plans."""
    result = {}
    for identity,customer,product,dosage,task,owner,status,dept,progress in db.execute("""
        SELECT r.id,c.name,r.product,r.dosage,t.id,t.owner,t.status,t.department,t.progress
        FROM research_intakes r JOIN customers c ON c.id=r.customer_id
        JOIN workplace_tasks t ON t.id=r.task_id WHERE r.state='released' AND NOT t.closed_without_completion
        AND NOT EXISTS(SELECT 1 FROM workplace_removed_tasks d WHERE d.task_id=t.id) ORDER BY r.id DESC"""):
        lines = [(1,product,dosage),*db.execute("""SELECT position,product,dosage
              FROM research_intake_additional_products WHERE request_id=? ORDER BY position""",(identity,))]
        for n,name,form in lines:
            result[f'n{identity}-{n}'] = dict(title=f'{customer} · {name} · {form}',code=f'NC-{identity:06d}/{n}',
                href=f'/records/research-requests/{identity}',owner=owner,task=task,dept=dept,progress=progress,status=status)
    for identity,name,project,owner,progress in db.execute("""
        SELECT w.id,w.title,coalesce(c.name,w.project,''),w.owner,w.progress FROM work_records w
        LEFT JOIN research_customers rc ON rc.record_id=w.id LEFT JOIN customers c ON c.id=rc.customer_id
        WHERE w.module='rnd' AND w.kind='live' ORDER BY w.id DESC"""):
        result[f'r{identity}'] = dict(title=' · '.join(filter(None,(project,name))),code=f'HS-{identity:04d}',
            href=f'/records/rnd/{identity}',owner=owner,task=None,progress=progress)
    return result


def latest(db):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return {e['source']:dict(e) for e in cursor.execute("""
        SELECT * FROM rd_events WHERE id IN (SELECT max(id) FROM rd_events GROUP BY source) ORDER BY id DESC""")}


def fund(db, period):
    entries = [(p,n-sum(json.loads(shares).values()),title) for p,n,title,shares in db.execute(
        "SELECT period,amount,title,distribution FROM rd_events WHERE action='approve' ORDER BY id DESC")]
    expenses = list(db.execute('SELECT substr(day,1,7),-amount,day||" · "||note FROM rd_fund_expenses ORDER BY id DESC'))
    movements = entries+expenses
    return (sum(n for p,n,_ in movements if p<period),
            [(n,t) for p,n,t in movements if p==period],
            sum(n for _,n,_ in movements))


def check_version(current, supplied):
    if str(current) != supplied:
        raise ValueError('Dữ liệu vừa thay đổi. Hãy kiểm tra lại trước khi lưu.')


def update(db, user, allowed, today, fields):
    action, actor = fields.get('action'), user[0]
    if action not in (*STATES, 'team', 'spend'):
        raise PermissionError
    with db:
        db.execute('BEGIN IMMEDIATE')
        current = team(db)
        access = role(user, allowed, current)
        if action in ('assign','submit'):
            if access != 'coordinator':
                raise PermissionError
        elif action != 'report' and access != 'director':
            raise PermissionError
        period = fields.get('period','')
        if not valid(period,today):
            raise ValueError('Chọn tháng thưởng hợp lệ.')
        if fields.get('confirm') != 'yes':
            raise ValueError('Vui lòng xác nhận thao tác.')
        if action in ('team','assign','submit','approve'):
            check_version(current[0],fields.get('team'))
        if action == 'team':
            members = tuple(fields.get(f'u{i}') for i in range(6))
            if members == current[1:]:
                raise ValueError('Danh sách nhóm chưa thay đổi.')
            set_team(db,actor,members)
            return period
        note = fields.get('note','').strip()
        if len(note)>500 or (action not in ('assign','approve') and not note):
            raise ValueError('Nhập nội dung xác nhận, tối đa 500 ký tự.')
        if action == 'spend':
            if period != today[:7]:
                raise ValueError('Chỉ ghi chi quỹ vào tháng hiện tại.')
            check_version(db.execute('SELECT coalesce(max(id),0) FROM rd_fund_expenses').fetchone()[0],fields.get('version'))
            raw = fields.get('amount','')
            if not raw.isascii() or not raw.isdigit() or len(raw)>14 or not 0<int(raw)<=fund(db,period)[2]:
                raise ValueError('Số tiền phải lớn hơn 0 và không vượt số dư quỹ.')
            db.execute('INSERT INTO rd_fund_expenses(actor,amount,note,day) VALUES(?,?,?,?)',
                       (actor,int(raw),note,today))
            return period
        key = fields.get('source','')
        src = sources(db).get(key)
        old = latest(db).get(key,{})
        state = old.get('action')
        owner = old.get('performer')
        if action == 'report' and owner != actor:
            raise PermissionError
        check_version(old.get('id',0),fields.get('version'))
        if not src and action not in ('return','paid'):
            raise ValueError('Hồ sơ đã đóng hoặc không còn trong danh sách R&D.')
        if state in FINAL and not (state=='approve' and action=='paid'):
            raise ValueError('Sản phẩm đã duyệt, không thể ghi thưởng lại.')
        number = old.get('amount',0)
        shares = old.get('distribution','{}')
        revision = old.get('team',current[0])
        title = old.get('title','')
        if action == 'assign':
            if state=='submit':
                raise ValueError('Cần trả lại đề xuất trước khi đổi người thực hiện.')
            owner = fields.get('performer','')
            if owner not in candidates(db) or owner in directors(db):
                raise ValueError('Chọn người thực hiện có quyền R&D đang hoạt động.')
            if old and (owner == old['performer'] or not note):
                raise ValueError('Chọn người khác và ghi lý do đổi người thực hiện.')
            title,revision,shares,number = src['title'],current[0],'{}',0
            if src['task'] and src['status']!='complete':
                event = task_event(db,src['task'],'comment',actor,src['dept'],src['dept'],
                    f"{src['code']} · Người thực hiện R&D: {candidates(db)[owner]}",src['progress'])
                notify_people(db,event,actor,[owner,old.get('performer')])
        elif action=='report':
            if state not in ('assign','return','report'):
                raise ValueError('Chỉ báo kết quả cho sản phẩm đang thực hiện.')
            period = old['period']
        elif action=='submit':
            if state not in ('assign','report','return'):
                raise ValueError('Phân công trước khi trình thưởng.')
            if fields.get('amount') not in {str(n) for n in AMOUNTS}:
                raise ValueError('Chọn mức thưởng 4 hoặc 8 triệu đồng.')
            people = candidates(db)
            if any(u not in people for u in (*current[1:],owner)):
                raise ValueError('Cần kiểm tra lại tài khoản người thực hiện và thành viên nhóm.')
            number,revision,title = int(fields['amount']),current[0],src['title']
            shares = json.dumps(split(number,current[1:],owner))
        else:
            if state != ('approve' if action=='paid' else 'submit'):
                raise ValueError('Sản phẩm chưa đến bước này.')
            if action == 'approve':
                if actor in (owner,old['actor']):
                    raise PermissionError
                people = candidates(db)
                if revision!=current[0] or title!=src['title'] or any(u not in people for u in json.loads(shares)):
                    raise ValueError('Hồ sơ hoặc nhóm đã thay đổi. Trả lại để trình lại.')
            period = old['period']
        db.execute("""INSERT INTO rd_events(source,title,period,action,actor,performer,team,amount,note,distribution)
                        VALUES(?,?,?,?,?,?,?,?,?,?)""",(key,title,period,action,actor,owner,revision,number,note,shares))
        return period


def totals(events, period, pending=False):
    result = Counter()
    for item in events.values():
        if item['period']==period and item['action'] in (('submit',) if pending else FINAL):
            result.update(json.loads(item['distribution']))
    return result
