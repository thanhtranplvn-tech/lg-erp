import re
import sqlite3
from datetime import datetime, timedelta, timezone

from records import field


VIETNAM = timezone(timedelta(hours=7))
MEETING_URL = '/meetings'
STATES = {'scheduled': 'Đã lên lịch', 'cancelled': 'Đã hủy', 'complete': 'Đã ghi kết quả'}
RESPONSES = {'pending': 'Chờ phản hồi', 'accept': 'Xác nhận tham dự',
             'reschedule': 'Đề nghị đổi lịch', 'decline': 'Từ chối'}
EVENTS = {'invite': 'Lời mời họp khách hàng', 'edit': 'Lịch họp đã thay đổi', 'cancel': 'Lịch họp đã hủy',
          'complete': 'Đã cập nhật kết quả họp', **{key: value for key, value in RESPONSES.items() if key != 'pending'}}


MEETING_SCHEMA = """
        CREATE TABLE IF NOT EXISTS {table} (
            id INTEGER PRIMARY KEY, customer INTEGER REFERENCES customers(id),
            opportunity INTEGER REFERENCES opportunities(id), organizer TEXT NOT NULL,
            title TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL, location TEXT NOT NULL,
            agenda TEXT NOT NULL, support TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'scheduled', revision INTEGER NOT NULL DEFAULT 0,
            outcome TEXT NOT NULL DEFAULT '', next_step TEXT NOT NULL DEFAULT '', cancel_reason TEXT NOT NULL DEFAULT ''
        )
"""


def allow_internal_meetings(db):
    if not any(name == 'customer' and required for _, name, _, required, *_ in db.execute('PRAGMA table_info(customer_meetings)')):
        return
    foreign_keys = db.execute('PRAGMA foreign_keys').fetchone()[0]
    db.execute('PRAGMA foreign_keys=OFF')
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute(MEETING_SCHEMA.format(table='customer_meetings_new'))
            db.execute('INSERT INTO customer_meetings_new SELECT * FROM customer_meetings')
            db.execute('DROP TABLE customer_meetings')
            db.execute('ALTER TABLE customer_meetings_new RENAME TO customer_meetings')
            for child in ('meeting_invitees', 'meeting_notifications'):
                if db.execute(f'PRAGMA foreign_key_check({child})').fetchone():
                    raise sqlite3.IntegrityError('Invalid meeting reference during migration')
    finally:
        db.execute(f'PRAGMA foreign_keys={foreign_keys}')


def initialize_meetings(db):
    db.execute(MEETING_SCHEMA.format(table='customer_meetings'))
    db.executescript("""
        CREATE TABLE IF NOT EXISTS meeting_invitees (
            meeting INTEGER NOT NULL REFERENCES customer_meetings(id), username TEXT NOT NULL,
            response TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '', PRIMARY KEY(meeting,username)
        );
        CREATE TABLE IF NOT EXISTS meeting_notifications (
            id INTEGER PRIMARY KEY, meeting INTEGER NOT NULL REFERENCES customer_meetings(id),
            recipient TEXT NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL, note TEXT NOT NULL,
            seen INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS meeting_notification_inbox ON meeting_notifications(recipient,seen,id);
        CREATE INDEX IF NOT EXISTS meeting_invitee_user ON meeting_invitees(username,meeting);
    """)
    allow_internal_meetings(db)


def invitation_candidates(db, organizer, meeting=None):
    return db.execute("""
        SELECT username,full_name,position,department,(role='admin' OR department='management') AS leadership
        FROM users WHERE active=1 AND username<>? AND NOT EXISTS (
            SELECT 1 FROM meeting_invitees WHERE meeting=? AND meeting_invitees.username=users.username
        )
        ORDER BY leadership DESC,department,full_name,username
    """, (organizer, meeting)).fetchall()


def add_invitees(db, identity, actor, fields):
    selected = {key.removeprefix('invite_') for key, value in fields.items() if key.startswith('invite_') and value == '1'}
    existing = db.execute('SELECT count(*) FROM meeting_invitees WHERE meeting=?', (identity,)).fetchone()[0]
    if not selected or len(selected) + existing > 12:
        raise ValueError('Chọn người tham gia. Mỗi cuộc họp mời tối đa 12 người.')
    if not selected <= {row[0] for row in invitation_candidates(db, actor, identity)}:
        raise ValueError('Chọn tài khoản đang hoạt động và chưa được mời.')
    recipients = sorted(selected)
    db.executemany('INSERT INTO meeting_invitees(meeting,username) VALUES (?,?)', [(identity, name) for name in recipients])
    notify(db, identity, recipients, actor, 'invite')


def meeting_rows(db, actor, identity=None, customer=None, *, admin=False, day=None, limit=-1):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute("""
        SELECT m.*,c.name AS customer_name,i.response AS my_response
        FROM customer_meetings m LEFT JOIN customers c ON c.id=m.customer
        LEFT JOIN meeting_invitees i ON i.meeting=m.id AND i.username=?
        WHERE m.state<>'deleted' AND (? OR m.organizer=? OR i.username IS NOT NULL)
          AND (? IS NULL OR m.id=?) AND (? IS NULL OR m.customer=?)
          AND (? IS NULL OR (m.state='scheduled' AND m.start LIKE ? AND COALESCE(i.response,'')<>'decline'))
        ORDER BY m.state<>'scheduled', m.start, m.id DESC LIMIT ?
    """, (actor, admin, actor, identity, identity, customer, customer, day, f'{day}T%', limit))


def get_meeting(db, identity, actor, *, admin=False):
    return meeting_rows(db, actor, identity, admin=admin).fetchone()


def notifications(db, actor, *, limit=30):
    return db.execute("""
        SELECT n.meeting,n.actor,n.event,n.note,m.title,m.customer IS NULL
        FROM meeting_notifications n JOIN customer_meetings m ON m.id=n.meeting
        WHERE n.recipient=? AND n.seen=0 ORDER BY n.id DESC LIMIT ?
    """, (actor, limit)).fetchall()


def pending_meetings(db, actor):
    now = datetime.now(VIETNAM).strftime('%Y-%m-%dT%H:%M')
    for identity, title, start in db.execute("""SELECT m.id,m.title,m.start FROM meeting_invitees i
        JOIN customer_meetings m ON m.id=i.meeting
        WHERE i.username=? AND i.response='pending' AND m.state='scheduled' AND m.end>?""", (actor, now)):
        yield f'{MEETING_URL}/{identity}', title, 'Phản hồi lời mời họp', start


def notify(db, identity, recipients, actor, event, note=''):
    db.executemany("""
        INSERT INTO meeting_notifications(meeting,recipient,actor,event,note) VALUES (?,?,?,?,?)
    """, [(identity, recipient, actor, event, note) for recipient in recipients])


def meeting_time(value):
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}', value):
        raise ValueError('Chọn ngày và giờ họp hợp lệ.')
    return datetime.fromisoformat(value).replace(tzinfo=VIETNAM)


def meeting_fields(fields):
    start, end = (meeting_time(fields.get(key, '')) for key in ('start', 'end'))
    if start < datetime.now(VIETNAM).replace(second=0, microsecond=0) or end <= start:
        raise ValueError('Giờ bắt đầu phải từ hiện tại trở đi và giờ kết thúc phải sau giờ bắt đầu.')
    return (
        field(fields, 'title', 160, required=True), start.strftime('%Y-%m-%dT%H:%M'), end.strftime('%Y-%m-%dT%H:%M'),
        field(fields, 'location', 400, required=True), field(fields, 'agenda', 2500, required=True),
        field(fields, 'support', 1500),
    )


def create_meeting(db, actor, fields):
    values = meeting_fields(fields)
    kind = fields.get('kind', 'customer')
    if kind not in ('customer', 'internal'):
        raise ValueError('Chọn loại cuộc họp hợp lệ.')
    customer = fields.get('customer', '') or None
    opportunity = fields.get('opportunity', '') or None
    with db:
        db.execute('BEGIN IMMEDIATE')
        if kind == 'internal' and (customer or opportunity):
            raise ValueError('Họp nội bộ không gắn với khách hàng hoặc cơ hội CRM.')
        if kind == 'customer' and not db.execute('SELECT 1 FROM customers WHERE id=?', (customer,)).fetchone():
            raise ValueError('Chọn khách hàng hợp lệ.')
        if opportunity and not db.execute('SELECT 1 FROM opportunities WHERE id=? AND customer_id=?',
                                          (opportunity, customer)).fetchone():
            raise ValueError('Cơ hội không thuộc khách hàng đã chọn.')
        identity = db.execute("""
            INSERT INTO customer_meetings(customer,opportunity,organizer,title,start,end,location,agenda,support)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (customer, opportunity, actor, *values)).lastrowid
        add_invitees(db, identity, actor, fields)
    return identity


def update_meeting(db, identity, actor, fields, *, admin=False):
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        meeting = get_meeting(db, identity, actor, admin=admin)
        if not meeting:
            raise PermissionError
        if action == 'read':
            db.execute('UPDATE meeting_notifications SET seen=1 WHERE meeting=? AND recipient=?', (identity, actor))
            return
        if action == 'delete' and admin:
            if str(meeting['revision']) != fields.get('revision', ''):
                raise ValueError('Lịch vừa thay đổi. Kiểm tra lại trước khi xóa.')
            code = f'LH-{meeting["id"]:06d}'
            if fields.get('confirm_code', '').strip().upper() != code:
                raise ValueError(f'Nhập đúng mã {code} để xóa lịch.')
            db.execute('DELETE FROM meeting_invitees WHERE meeting=?', (identity,))
            db.execute('DELETE FROM meeting_notifications WHERE meeting=?', (identity,))
            db.execute("""
                UPDATE customer_meetings SET customer=NULL,opportunity=NULL,organizer='',title='',start='',end='',
                    location='',agenda='',support='',state='deleted',outcome='',next_step='',cancel_reason=''
                WHERE id=?
            """, (identity,))
            return
        organizer = actor == meeting['organizer']
        allowed = set()
        if organizer:
            allowed.update(('edit', 'cancel', 'complete', 'invite'))
        if admin:
            allowed.update(('edit', 'cancel'))
        if meeting['my_response']:
            allowed.update(('accept', 'reschedule', 'decline'))
        if meeting['state'] != 'scheduled' or action not in allowed:
            raise PermissionError
        if str(meeting['revision']) != fields.get('revision', ''):
            raise ValueError('Lịch vừa thay đổi. Vui lòng xem lại trước khi gửi.')
        if action == 'invite':
            if meeting_time(meeting['end']) <= datetime.now(VIETNAM):
                raise ValueError('Cuộc họp đã qua giờ kết thúc.')
            add_invitees(db, identity, actor, fields)
            db.execute('UPDATE customer_meetings SET revision=revision+1 WHERE id=?', (identity,))
            return
        note = ''
        recipients = [row[0] for row in db.execute('SELECT username FROM meeting_invitees WHERE meeting=?', (identity,))]
        if action == 'edit':
            schedule = meeting_fields(fields)
            db.execute("""
                UPDATE customer_meetings SET title=?,start=?,end=?,location=?,agenda=?,support=? WHERE id=?
            """, (*schedule, identity))
            if schedule[1:3] != (meeting['start'], meeting['end']):
                db.execute("UPDATE meeting_invitees SET response='pending',note='' WHERE meeting=?", (identity,))
                note = f'Giờ mới: {schedule[1].replace("T", " ")} – {schedule[2].replace("T", " ")} (giờ Việt Nam).'
        elif action == 'cancel':
            note = field(fields, 'note', 1000, required=True)
            db.execute("UPDATE customer_meetings SET state='cancelled',cancel_reason=? WHERE id=?", (note, identity))
        elif action == 'complete':
            if meeting_time(meeting['end']) > datetime.now(VIETNAM):
                raise ValueError('Chỉ ghi kết quả sau giờ kết thúc cuộc họp.')
            outcome = field(fields, 'outcome', 3000, required=True)
            next_step = field(fields, 'next_step', 2000, required=True)
            db.execute("UPDATE customer_meetings SET state='complete',outcome=?,next_step=? WHERE id=?",
                       (outcome, next_step, identity))
        else:
            if meeting_time(meeting['end']) <= datetime.now(VIETNAM):
                raise ValueError('Cuộc họp đã qua giờ kết thúc.')
            note = field(fields, 'note', 1000, required=action != 'accept')
            db.execute('UPDATE meeting_invitees SET response=?,note=? WHERE meeting=? AND username=?',
                       (action, note, identity, actor))
            db.execute('UPDATE meeting_notifications SET seen=1 WHERE meeting=? AND recipient=?', (identity, actor))
            recipients = [meeting['organizer']]
        if admin and not organizer and action in ('edit', 'cancel'):
            recipients.append(meeting['organizer'])
        db.execute('UPDATE customer_meetings SET revision=revision+1 WHERE id=?', (identity,))
        notify(db, identity, sorted(set(recipients) - {actor}), actor, action, note)
