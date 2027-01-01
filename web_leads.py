"""Private CRM inbox for verified consultation submissions from Life Gift."""
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import UUID

import crm
from auth import is_ceo, job_title, user_departments


URL = '/crm/web-leads'
SITES = ('lifegiftvietnam.com', 'giacongthucphamchucnang.vn')
STATUSES = {'review': 'Chờ rà soát', 'pending': 'Chờ liên hệ', 'contacted': 'Đã liên hệ',
            'converted': 'Đã tạo cơ hội', 'closed': 'Đã đóng'}
FIELDS = tuple('site event_id submitted_at form_id form_name lang name phone email company product message '
               'country source medium campaign landing_path page_path referrer'.split())
LOCAL = timezone(timedelta(hours=7))
NEED_MARKET = 'Chưa xác định được nhóm tiếp nhận. Quản lý chọn thị trường và người phụ trách.'
NEED_TEAM = 'Nhóm tiếp nhận chưa có nhân viên đủ điều kiện.'
NEED_OWNER = 'Khách hàng chưa có người phụ trách đủ điều kiện. Kiểm tra bàn giao trong CRM.'
NEED_PRIVATE = 'Người nhận trước không còn đủ điều kiện. Quản lý kiểm tra và phân công lại.'
CONFLICT = 'Thông tin liên hệ không khớp hoặc trùng nhiều khách hàng. Cần đối chiếu trong CRM.'


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS web_lead_settings (
            id INTEGER PRIMARY KEY, actor TEXT NOT NULL REFERENCES users(username), created_at TEXT NOT NULL,
            domestic TEXT NOT NULL, export TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, days TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS web_lead_rotation (
            market TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES users(username)
        );
        CREATE TABLE IF NOT EXISTS web_leads (
            id INTEGER PRIMARY KEY, site TEXT NOT NULL, event_id TEXT NOT NULL,
            submitted_at TEXT NOT NULL, received_at TEXT NOT NULL, form_id TEXT NOT NULL, form_name TEXT NOT NULL,
            lang TEXT NOT NULL, name TEXT NOT NULL, phone TEXT NOT NULL, email TEXT NOT NULL, company TEXT NOT NULL,
            product TEXT NOT NULL, message TEXT NOT NULL, country TEXT NOT NULL, source TEXT NOT NULL,
            medium TEXT NOT NULL, campaign TEXT NOT NULL, landing_path TEXT NOT NULL, page_path TEXT NOT NULL,
            referrer TEXT NOT NULL, market TEXT NOT NULL, customer_id INTEGER REFERENCES customers(id),
            thread_id INTEGER REFERENCES web_leads(id),
            new_customer INTEGER NOT NULL DEFAULT 0 CHECK(new_customer IN (0,1)),
            opportunity_id INTEGER UNIQUE REFERENCES opportunities(id), owner TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('review','pending','contacted','converted','closed')),
            reason TEXT NOT NULL, contacted_at TEXT, contacted_by TEXT REFERENCES users(username),
            closed_at TEXT, start TEXT NOT NULL, end TEXT NOT NULL, days TEXT NOT NULL,
            UNIQUE(site,event_id)
        );
        CREATE INDEX IF NOT EXISTS web_leads_customer ON web_leads(customer_id,id);
        CREATE INDEX IF NOT EXISTS web_leads_pending ON web_leads(status,id) WHERE status IN ('pending','review');
        CREATE TABLE IF NOT EXISTS web_lead_events (
            id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES web_leads(id),
            action TEXT NOT NULL, actor TEXT REFERENCES users(username), created_at TEXT NOT NULL, note TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS web_lead_history ON web_lead_events(lead_id,id);
    """)
    if 'thread_id' not in {col[1] for col in db.execute('PRAGMA table_info(web_leads)')}:
        db.execute('ALTER TABLE web_leads ADD COLUMN thread_id INTEGER REFERENCES web_leads(id)')
    db.execute('CREATE INDEX IF NOT EXISTS web_leads_thread ON web_leads(thread_id,id)')


def access(user, allowed):
    """The session lookup supplies active, unlocked accounts only."""
    if not user:
        return ''
    if user[1] == 'admin':
        return 'manager'
    if 'crm' not in allowed:
        return ''
    if is_ceo(user):
        return 'manager'
    if 'sales' not in user_departments(user):
        return ''
    if user[4] == 'sales' and re.match(r'^(truong phong|giam doc)( |$)', job_title(user)):
        return 'manager'
    return 'sales'


USERS = """SELECT username,role,modules,full_name,department,position FROM users WHERE active=1 AND locked=0"""


def _role(user):
    # Preserve the existing ERP meaning of NULL (legacy unrestricted module list).
    return access(user, {'crm'} if user[2] is None else user[2].split(','))


def authorize(db, role, actor):
    user = db.execute(USERS + ' AND username=?', (actor,)).fetchone()
    if not user or not role or _role(user) != role:
        raise PermissionError
    return user


def _people(db):
    return {user[0]: user[3] or user[0] for user in db.execute(USERS + ' ORDER BY username')
            if 'sales' in user_departments(user) and _role(user)}


def _settings(db):
    people = _people(db)
    row = db.execute('SELECT id,domestic,export,start,end,days FROM web_lead_settings ORDER BY id DESC LIMIT 1').fetchone()
    revision, domestic, export, start, end, days = row or (0, '[]', '[]', '00:00', '00:00', '1234567')
    return dict(revision=revision, people=people, start=start, end=end, days=days,
                domestic=[u for u in json.loads(domestic) if u in people],
                export=[u for u in json.loads(export) if u in people])


def settings(db, role, actor):
    authorize(db, role, actor)
    if role != 'manager':
        raise PermissionError
    return _settings(db)


def _save_settings(db, actor, fields, stamp):
    current = _settings(db)
    if fields.get('revision', str(current['revision'])) != str(current['revision']):
        raise ValueError('Cấu hình vừa thay đổi. Mở lại để kiểm tra.')
    groups = {}
    for market in crm.MARKETS:
        prefix = market + '_'
        members = sorted(k[len(prefix):] for k, v in fields.items() if k.startswith(prefix) and v == '1')
        if not set(members) <= current['people'].keys():
            raise ValueError('Chỉ chọn nhân viên Kinh doanh đang hoạt động và được dùng CRM.')
        groups[market] = json.dumps(members)
    start, end = fields.get('start', ''), fields.get('end', '')
    days = ''.join(d for d in '1234567' if fields.get('day_' + d) == '1')
    if (not days or any(not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', t) for t in (start, end))
            or start >= end and not start == end == '00:00'):
        raise ValueError('Chọn ngày làm việc và giờ kết thúc sau giờ bắt đầu, hoặc cả hai là 00:00.')
    db.execute("""INSERT INTO web_lead_settings(actor,created_at,domestic,export,start,end,days)
                  VALUES (?,?,?,?,?,?,?)""", (actor, stamp, groups['domestic'], groups['export'], start, end, days))


def _stamp(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError('Thời điểm phải có múi giờ.')
    return value.astimezone(LOCAL).isoformat(timespec='seconds')


def _minutes(begin, finish, start, end, days):
    """Intersect the SLA window with local working days, including partial first and last days."""
    if finish <= begin:
        return 0
    if start == end and days == '1234567':
        return (finish - begin) // timedelta(minutes=1)
    opening = begin.replace(hour=int(start[:2]), minute=int(start[3:]), second=0, microsecond=0)
    closing = opening.replace(hour=int(end[:2]), minute=int(end[3:])) if start != end else opening + timedelta(days=1)
    weeks = max(0, ((finish.date() - begin.date()).days - 1) // 7)
    elapsed = weeks * len(days) * (closing - opening)
    while opening < finish:
        if str(opening.isoweekday()) in days:
            elapsed += max(timedelta(), min(finish, closing) - max(begin, opening))
        # Skip complete weeks after the first partial day.
        step = timedelta(days=1 + weeks * 7)
        weeks = 0
        opening, closing = opening + step, closing + step
    return elapsed // timedelta(minutes=1)


def elapsed(row, now):
    stopped = row['contacted_at'] or row['closed_at']
    finish = datetime.fromisoformat(stopped) if stopped else now.astimezone(LOCAL)
    return _minutes(datetime.fromisoformat(row['submitted_at']), finish, row['start'], row['end'], row['days'])


def _phone(raw):
    phone = re.sub(r'[\s().-]', '', raw or '')
    return '0' + phone[3:] if phone.startswith('+84') else phone


def _match(db, lead):
    """Compare both contacts, including legacy CRM formatting. Never update a pre-existing customer."""
    try:
        name, phone, email, _, _ = crm.customer_values(lead, require_contact=True)
    except ValueError as exc:
        return None, None, str(exc)
    # Legacy rows may differ only by spacing, +84 or email case. All matches must agree.
    match = None
    for identity, old_phone, old_email, owner in db.execute('SELECT id,phone,email,owner FROM customers'):
        old_phone = _phone(old_phone)
        old_email = (old_email or '').strip().casefold()
        if not (phone and phone == old_phone or email and email == old_email):
            continue
        if (match or phone and old_phone and phone != old_phone or email and old_email and email != old_email):
            return None, None, CONFLICT
        match = identity, owner
    if not match:
        # An extra contact seen only in past submissions is not a verified CRM identifier.
        # It can stop a duplicate, but cannot grant access or justify an automatic match.
        for old_phone, old_email in db.execute('SELECT phone,email FROM web_leads WHERE customer_id IS NOT NULL'):
            if phone and phone == _phone(old_phone) or email and email == old_email.strip().casefold():
                return None, None, CONFLICT
    return (name, phone, email), match, ''


def _private(db, contact):
    """Match only unambiguous contacts. Never join two independent private histories."""
    _, phone, email = contact
    thread, owner = None, ''
    for previous, person, old_phone, old_email in db.execute("""
            SELECT thread_id,owner,phone,email FROM web_leads WHERE customer_id IS NULL
            AND (thread_id IS NOT NULL OR reason IN (?,?))""", (NEED_MARKET, NEED_TEAM)):
        old_phone, old_email = _phone(old_phone), old_email.strip().casefold()
        if not (phone and phone == old_phone or email and email == old_email):
            continue
        if (phone and old_phone and phone != old_phone or email and old_email and email != old_email
                or previous and thread and previous != thread):
            return None, '', CONFLICT
        if previous:
            thread, owner = previous, person
    return thread, owner, ''


def _rotate(db, config, market):
    team = config[market]
    if not team:
        return ''
    last = db.execute('SELECT username FROM web_lead_rotation WHERE market=?', (market,)).fetchone()
    owner = next((u for u in team if not last or u > last[0]), team[0])
    db.execute("""INSERT INTO web_lead_rotation(market,username) VALUES(?,?)
                  ON CONFLICT(market) DO UPDATE SET username=excluded.username""", (market, owner))
    return owner


def _route(db, lead, config, manual=None):
    contact, match, reason = _match(db, lead)
    market = lead.get('market') or {'vi': 'domestic', 'en': 'export', 'zh': 'export'}.get(lead['lang'], '')
    customer, owner, thread = None, '', None
    if contact:
        previous, person, reason = _private(db, contact)
        if reason:
            match = None
        elif not match:
            thread, owner = previous, person
        elif previous and contact[1] and contact[2] and not lead.get('thread_id'):
            # One identifier may belong to CRM and the other to an unrelated private submission.
            phone, email = db.execute('SELECT phone,email FROM customers WHERE id=?', (match[0],)).fetchone()
            if not (phone and email) and person != match[1]:
                match, reason = None, CONFLICT
    if manual:
        market, selected = manual.get('market'), manual.get('owner')
        if (match or reason or market not in crm.MARKETS or selected not in config['people']
                or thread and lead.get('thread_id') != thread and selected != owner):
            raise ValueError('Kiểm tra lại liên hệ, người phụ trách CRM và thị trường trước khi phân công.')
        owner = selected
    if match:
        customer, owner = match
        if owner not in config['people']:
            owner, reason = '', NEED_OWNER
    elif not reason:
        if owner and owner not in config['people']:
            reason = NEED_PRIVATE
        elif not owner:
            owner = _rotate(db, config, market) if market else ''
            if not owner:
                reason = NEED_TEAM if market else NEED_MARKET
    return dict(market=market, customer_id=customer, thread_id=thread, new_customer=0, owner=owner,
                status='review' if reason else 'pending', reason=reason)


def _event(db, identity, action, actor, stamp, note):
    db.execute('INSERT INTO web_lead_events(lead_id,action,actor,created_at,note) VALUES (?,?,?,?,?)',
               (identity, action, actor, stamp, note))


def ingest(db, payload, now):
    """Only the authenticated bridge supplies this allow-listed submission. One transaction per event."""
    if (not isinstance(payload, dict) or set(payload) != set(FIELDS)
            or not all(isinstance(v, str) and '\0' not in v for v in payload.values())
            or payload['site'] not in SITES or payload['lang'] not in ('vi', 'en', 'zh', '')):
        raise ValueError('Dữ liệu yêu cầu tư vấn không hợp lệ.')
    try:
        event = UUID(payload['event_id'])
        submitted = datetime.fromisoformat(payload['submitted_at'].replace('Z', '+00:00'))
        if event.version != 4 or submitted.utcoffset() != timedelta():
            raise ValueError
        lead = dict(payload, event_id=str(event), submitted_at=_stamp(submitted))
    except (ValueError, OverflowError):
        raise ValueError('Mã sự kiện hoặc thời điểm gửi không hợp lệ.') from None
    stamp = _stamp(now)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = ','.join(FIELDS)
        saved = db.execute(f'SELECT id,{columns} FROM web_leads WHERE site=? AND event_id=?',
                           (lead['site'], lead['event_id'])).fetchone()
        if saved:
            if tuple(saved)[1:] != tuple(lead[k] for k in FIELDS):
                raise ValueError('Mã sự kiện đã được sử dụng với nội dung khác.')
            return saved[0]
        config = _settings(db)
        route = _route(db, lead, config)
        values = dict(lead, **route, received_at=stamp, start=config['start'], end=config['end'], days=config['days'])
        identity = db.execute(f"""INSERT INTO web_leads({columns},market,customer_id,thread_id,new_customer,owner,status,reason,
                                   received_at,start,end,days) VALUES ({','.join(':'+k for k in FIELDS)},:market,
                                   :customer_id,:thread_id,:new_customer,:owner,:status,:reason,:received_at,:start,:end,:days)""",
                              values).lastrowid
        if route['owner'] and not route['customer_id'] and not route['thread_id']:
            db.execute('UPDATE web_leads SET thread_id=id WHERE id=?', (identity,))
        _event(db, identity, 'ingest', None, stamp, route['reason'] or 'Phụ trách: ' + route['owner'])
        return identity


def _records(db, role, actor, now, *, identity=None, customer=None, thread=None, only_active=False):
    authorize(db, role, actor)
    manager = role == 'manager'
    people = _people(db)
    # Visibility follows CRM handovers immediately. A review remains private until rechecked.
    where, args = [], []
    if not manager:
        where.append("CASE WHEN l.customer_id IS NULL THEN l.owner ELSE c.owner END=? AND l.owner<>'' AND l.status<>'review'")
        args.append(actor)
    if identity is not None:
        where.append('l.id=?')
        args.append(identity)
    if customer is not None:
        where.append('l.customer_id=?')
        args.append(customer)
    if thread is not None:
        where.append('l.thread_id=? AND l.customer_id IS NULL')
        args.append(thread)
    if only_active:
        where.append("l.status IN ('pending','review') AND l.contacted_at IS NULL")
    query = """SELECT l.*,coalesce(c.name,'') AS customer,c.owner AS current_owner
               FROM web_leads l LEFT JOIN customers c ON c.id=l.customer_id"""
    if where:
        query += ' WHERE ' + ' AND '.join(where)
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    rows = []
    for record in cursor.execute(query + ' ORDER BY l.submitted_at DESC,l.id DESC', args):
        row = dict(record)
        review = row['status'] == 'review'
        owner = row.pop('current_owner')
        if not row['customer_id']:
            owner = row['owner']
        private = not row['customer_id'] and row['status'] in ('pending', 'contacted')
        row['owner'] = owner if row['owner'] and owner in people else ''
        row['owner_name'] = people.get(row['owner'], '')
        if not row['owner'] and row['status'] in ('pending', 'contacted'):
            row.update(status='review', reason=NEED_PRIVATE if private else NEED_OWNER)
        stopped = row['contacted_at'] or row['closed_at']
        minutes = elapsed(row, now)
        row.update(minutes=minutes, sla=0 if stopped else next((n for n in (120, 30, 15) if minutes >= n), 0),
                   can_recheck=manager and (review or private),
                   can_assign=manager and (private or review and row['reason'] in (NEED_TEAM, NEED_MARKET, NEED_PRIVATE)),
                   can_contact=row['status'] == 'pending', can_convert=row['status'] == 'contacted',
                   can_close=row['status'] in ('pending', 'contacted') or manager and row['status'] == 'review')
        rows.append(row)
    return rows


def records(db, role, actor, now, *, only_active=False):
    return _records(db, role, actor, now, only_active=only_active)


def _lead(db, role, actor, identity, now):
    if not re.fullmatch('[1-9][0-9]{0,17}', str(identity)):
        raise PermissionError
    rows = _records(db, role, actor, now, identity=identity)
    if not rows:
        raise PermissionError
    return rows[0]


def detail(db, role, actor, identity, now):
    row = _lead(db, role, actor, identity, now)
    row['events'] = [dict(action=action, actor=user or '', created_at=created, note=note)
                     for action, user, created, note in db.execute("""
                         SELECT action,actor,created_at,note FROM web_lead_events WHERE lead_id=? ORDER BY id DESC
                     """, (row['id'],))]
    row['history'] = []
    if row['customer_id'] or row['thread_id']:
        related = _records(db, role, actor, now, customer=row['customer_id'], thread=row['thread_id'])
        row['history'] = [item for item in related if item['id'] != row['id']]
    return row


def _convert(db, lead, fields):
    product = crm.clean(fields, 'product')
    market, country = crm.opportunity_market(fields)
    if not product:
        raise ValueError('Nhập tên sản phẩm đã xác nhận với khách.')
    if fields.get('confirm_need') != '1':
        raise ValueError('Vui lòng xác nhận nhu cầu và sản phẩm với khách trước khi tạo cơ hội.')
    # Recheck identities while holding the same write lock as the opportunity insert.
    # No customer name, owner or identifier from a different account enters an error response.
    contact, match, conflict = _match(db, lead)
    if (conflict or lead['customer_id'] and (not match or match[0] != lead['customer_id'])
            or match and match[1] != lead['owner']):
        raise ValueError('Thông tin khách hàng đã thay đổi. Nhờ quản lý đối chiếu lại trước khi tạo cơ hội.')
    if not lead['customer_id']:
        thread, owner, conflict = _private(db, contact)
        if conflict or thread != lead['thread_id'] or owner != lead['owner']:
            raise ValueError('Cần quản lý đối chiếu lại thông tin liên hệ.')
    if match:
        customer = match[0]
    else:
        customer = db.execute('INSERT INTO customers(name,phone,email,owner) VALUES(?,?,?,?)',
                              (*contact, lead['owner'])).lastrowid
    active = db.execute("""SELECT product FROM opportunities WHERE customer_id=?
                           AND stage NOT IN ('contracted','lost')""", (customer,))
    key = ' '.join(product.casefold().split())
    if any(' '.join(name.casefold().split()) == key for name, in active):
        raise ValueError('Khách đã có cơ hội đang mở cho sản phẩm này. Kiểm tra lại trong CRM.')
    opportunity = db.execute("""INSERT INTO opportunities(customer_id,product,market,country,order_type,stage)
                                VALUES (?,?,?,?,'new','new')""", (customer, product, market, country)).lastrowid
    if lead['thread_id']:
        # Do not publish other submissions. Link only directly matching history to follow CRM handovers.
        history = db.execute("""SELECT id,name,phone,email FROM web_leads WHERE thread_id=? AND id<>?
                               AND customer_id IS NULL AND owner=? AND status<>'review'""",
                             (lead['thread_id'], lead['id'], lead['owner'])).fetchall()
        for previous, name, phone, email in history:
            _, related, _ = _match(db, dict(name=name, phone=phone, email=email))
            if related and related[0] == customer:
                db.execute('UPDATE web_leads SET customer_id=?,thread_id=NULL WHERE id=?', (customer, previous))
    db.execute("""UPDATE web_leads SET status='converted',opportunity_id=?,customer_id=?,new_customer=?,thread_id=NULL
                  WHERE id=?""", (opportunity, customer, int(not match), lead['id']))
    return f'Cơ hội #{opportunity}'


def act(db, role, actor, fields, now):
    stamp = _stamp(now)
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if action == 'settings':
            authorize(db, role, actor)
            if role != 'manager':
                raise PermissionError
            _save_settings(db, actor, fields, stamp)
            return None
        row = _lead(db, role, actor, fields.get('id'), now)
        identity = row['id']
        if action not in ('assign', 'recheck', 'close', 'contact', 'convert'):
            raise ValueError('Thao tác không hợp lệ.')
        if action in ('assign', 'recheck') and role != 'manager':
            raise PermissionError
        if not row['can_' + action]:
            raise ValueError('Yêu cầu không còn ở trạng thái phù hợp. Mở lại để kiểm tra.')
        note = fields.get('note', '').strip()
        if action in ('contact', 'close', 'assign') and not 1 <= len(note) <= 600:
            raise ValueError('Nhập ghi chú từ 1 đến 600 ký tự.')
        if action in ('assign', 'recheck'):
            route = _route(db, row, _settings(db), fields if action == 'assign' else None)
            if row['customer_id'] and row['customer_id'] != route['customer_id']:
                raise ValueError('Thông tin khách hàng đã thay đổi. Cần kiểm tra lại trong CRM.')
            result = route['reason'] or 'Phụ trách: ' + route['owner']
            note = f'{result} · {note}' if action == 'assign' else result
            if action == 'assign' and row['thread_id'] and route['thread_id'] == row['thread_id']:
                # A manual private handover moves the history together, without resetting first contact.
                related = db.execute('SELECT id FROM web_leads WHERE thread_id=? AND id<>? AND customer_id IS NULL',
                                     (row['thread_id'], identity)).fetchall()
                for previous, in related:
                    db.execute("""UPDATE web_leads SET owner=?,reason='',status=CASE WHEN closed_at IS NOT NULL
                                  THEN 'closed' WHEN contacted_at IS NOT NULL THEN 'contacted' ELSE 'pending' END
                                  WHERE id=?""", (route['owner'], previous))
                    _event(db, previous, 'assign', actor, stamp, note)
            if route['status'] == 'pending' and row['contacted_at']:
                route['status'] = 'contacted'
            if route['owner'] and not route['customer_id'] and not route['thread_id']:
                route['thread_id'] = identity
            db.execute("""UPDATE web_leads SET market=:market,customer_id=:customer_id,thread_id=:thread_id,
                          owner=:owner,status=:status,reason=:reason WHERE id=:id""", dict(route, id=identity))
        elif action == 'contact':
            db.execute("UPDATE web_leads SET status='contacted',contacted_by=?,contacted_at=? WHERE id=?",
                       (actor, stamp, identity))
        elif action == 'close':
            db.execute("UPDATE web_leads SET status='closed',closed_at=? WHERE id=?", (stamp, identity))
        else:
            note = _convert(db, row, fields)
        _event(db, identity, action, actor, stamp, note)
        return identity
