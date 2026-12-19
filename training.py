import attachment_store
import re
from datetime import date, datetime
from typing import NamedTuple
from urllib.parse import urlsplit

from auth import DEPARTMENTS, job_title, user_departments
from meetings import VIETNAM, meeting_time
from production_plans import rows
from records import EXTENSIONS, field, validated_attachments
from research_intakes import read_id


URL = '/records/training'
ROUTE = re.compile(URL + r'(?:/(new|propose|[1-9][0-9]{0,17})(?:/files/([1-9][0-9]{0,17}))?)?')
ASSIGNED_PERMISSION = 'training_manage'
MATERIAL_FORMATS = EXTENSIONS | {'.ppt', '.pptx'}
RECORD_FILE_LIMIT = 20
FORM_FIELDS = 320
STATES = {'pending': 'Chờ trưởng phòng xử lý', 'returned': 'Cần bổ sung', 'converted': 'Đã lên lịch',
          'scheduled': 'Đã lên lịch', 'cancelled': 'Đã hủy lịch'}
RESPONSES = {'pending': 'Chờ phản hồi', 'accept': 'Đã xác nhận', 'decline': 'Không tham gia'}
OUTCOMES = {'present': 'Có mặt', 'absent': 'Vắng', 'pass': 'Đạt đánh giá', 'retry': 'Cần đào tạo lại'}
NOTICES = {'assess': 'Kết quả đào tạo', 'propose': 'Đề xuất bồi dưỡng mới', 'resubmit': 'Đề xuất đã bổ sung', 'return': 'Đề xuất cần bổ sung',
           'invite': 'Lời mời đào tạo', 'scheduled': 'Đề xuất đào tạo đã được lên lịch',
           'edit': 'Lịch đào tạo đã thay đổi', 'cancel': 'Lịch đào tạo đã hủy', 'materials': 'Có tài liệu đào tạo mới'}


class TrainingScope(NamedTuple):
    actor: str
    teams: tuple
    leads: tuple
    company_management: bool

    @property
    def can_schedule(self):
        return bool(self.leads) or self.company_management

    @property
    def schedule_teams(self):
        return tuple(DEPARTMENTS) if self.company_management else self.leads

    @property
    def proposal_teams(self):
        return self.teams or ('management',)


def scope_for(user):
    teams = user_departments(user)
    head = re.match(r'^(?:truong phong|pho phong|truong bo phan|pho bo phan)(?: |$)', job_title(user))
    assigned = ASSIGNED_PERMISSION in (user[2] or '').split(',')
    leads = teams if assigned else (user[4],) if head and user[4] in DEPARTMENTS else ()
    return TrainingScope(user[0], teams, leads, user[1] == 'admin' or 'management' in teams)


def initialize_training(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS training_records (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('proposal','session')),
            state TEXT NOT NULL, department TEXT NOT NULL, author TEXT NOT NULL REFERENCES users(username),
            title TEXT NOT NULL, agenda TEXT NOT NULL, trainer TEXT NOT NULL DEFAULT '',
            start TEXT NOT NULL DEFAULT '', end TEXT NOT NULL DEFAULT '', location TEXT NOT NULL DEFAULT '',
            suggested_date TEXT NOT NULL DEFAULT '', reference_url TEXT NOT NULL DEFAULT '',
            source_id INTEGER UNIQUE REFERENCES training_records(id), revision INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS training_schedule ON training_records(kind,state,start);
        CREATE INDEX IF NOT EXISTS training_department ON training_records(department,kind,state);
        CREATE TABLE IF NOT EXISTS training_attendees (
            record_id INTEGER NOT NULL REFERENCES training_records(id), username TEXT NOT NULL REFERENCES users(username),
            role TEXT NOT NULL CHECK(role IN ('learner','observer')), response TEXT NOT NULL DEFAULT 'pending',
            PRIMARY KEY(record_id,username)
        );
        CREATE INDEX IF NOT EXISTS training_attendee_by_user ON training_attendees(username,record_id);
        CREATE TABLE IF NOT EXISTS training_assessments (
            id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL, username TEXT NOT NULL,
            result TEXT NOT NULL CHECK(result IN ('present','absent','pass','retry')),
            note TEXT NOT NULL, actor TEXT NOT NULL REFERENCES users(username),
            logged_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(record_id,username) REFERENCES training_attendees(record_id,username)
        );
        CREATE INDEX IF NOT EXISTS training_results ON training_assessments(record_id,username,id);
        CREATE TABLE IF NOT EXISTS training_materials (
            id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL REFERENCES training_records(id),
            name TEXT NOT NULL, data BLOB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS training_material_record ON training_materials(record_id,id);
        CREATE TABLE IF NOT EXISTS training_notices (
            id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL REFERENCES training_records(id),
            recipient TEXT NOT NULL REFERENCES users(username), actor TEXT NOT NULL REFERENCES users(username),
            action TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS training_notice_inbox ON training_notices(recipient,seen,id);
    """)


VISIBLE = """(:management OR r.author=:actor OR a.username IS NOT NULL
          OR instr(:leads, ',' || r.department || ',') > 0)"""


def parameters(scope):
    return {'actor': scope.actor, 'management': scope.company_management, 'leads': ',' + ','.join(scope.leads) + ','}


def training_rows(db, scope, identity=None, *, calendar=False):
    return rows(db, f"""SELECT r.*,a.role AS my_role,a.response AS my_response,u.full_name AS author_name
        FROM training_records r JOIN users u ON u.username=r.author
        LEFT JOIN training_attendees a ON a.record_id=r.id AND a.username=:actor
        WHERE (:identity IS NULL OR r.id=:identity) AND {VISIBLE}
        AND (NOT :calendar OR (r.kind='session' AND r.state='scheduled' AND r.end>:now
             AND ((a.username IS NOT NULL AND a.response<>'decline') OR r.author=:actor)))
        ORDER BY CASE WHEN r.kind='session' THEN r.start ELSE '' END, r.id DESC""",
                dict(parameters(scope), identity=identity, calendar=calendar, now=local_now()))


def local_now():
    return datetime.now(VIETNAM).strftime('%Y-%m-%dT%H:%M')


def upcoming_sessions(db, scope, now, limit):
    return rows(db, f"""SELECT r.id,r.title,r.start,r.department
        FROM training_records r LEFT JOIN training_attendees a ON a.record_id=r.id AND a.username=:actor
        WHERE r.kind='session' AND r.state='scheduled' AND r.end>:now AND {VISIBLE}
        ORDER BY r.start,r.id DESC LIMIT :limit""", dict(parameters(scope), now=now, limit=limit))


def active_people(db):
    return {user[0]: (user[3] or user[0], scope_for(user)) for user in db.execute("""
        SELECT username,role,modules,full_name,department,position
        FROM users WHERE active=1 ORDER BY full_name,username""")}


def reviewers(people, department, author):
    local = {name for name, (_, scope) in people.items() if department in scope.leads and name != author}
    return local or {name for name, (_, scope) in people.items() if scope.company_management and name != author}


def can_manage(scope, record):
    return (scope.company_management or record['department'] in scope.leads
            or (record['kind'] == 'session' and record['author'] == scope.actor and scope.can_schedule))


def notify(db, identity, people, actor, action):
    db.executemany('INSERT INTO training_notices(record_id,recipient,actor,action) VALUES (?,?,?,?)',
                   ((identity, name, actor, action) for name in sorted(set(people) - {actor})))


def invitees(db, identity):
    return db.execute("""SELECT a.username,coalesce(nullif(u.full_name,''),u.username),a.role,a.response
        FROM training_attendees a JOIN users u ON u.username=a.username
        WHERE a.record_id=? ORDER BY a.role,u.full_name,u.username""", (identity,)).fetchall()


def choose_invitees(people, fields, department, actor):
    company = department == 'all'
    team = {name for name, (_, scope) in people.items() if name != actor and (company or department in scope.teams)}
    if company and fields.get('company_selected') != '1':
        return dict.fromkeys(team, 'learner')
    leadership = {name for name, (_, scope) in people.items() if scope.can_schedule and name != actor and name not in team}
    trainees = {key[9:] for key, value in fields.items() if key.startswith('attendee_') and value == '1'}
    observers = {key[6:] for key, value in fields.items() if key.startswith('guest_') and value == '1'}
    if not trainees <= team or not observers <= leadership:
        if company:
            raise ValueError('Chọn nhân viên đang hoạt động trong danh sách.')
        raise ValueError('Chọn người học thuộc phòng và lãnh đạo phòng khác để dự thính.')
    if not company and fields.get('entire_department') == '1':
        trainees = team
    return {**dict.fromkeys(trainees, 'learner'), **dict.fromkeys(observers, 'observer')}


def add_invitees(db, identity, selected, actor):
    db.executemany('INSERT INTO training_attendees(record_id,username,role) VALUES (?,?,?)',
                   ((identity, member, role) for member, role in selected.items()))
    notify(db, identity, selected, actor, 'invite')


def material_rows(db, record):
    return db.execute('SELECT id,name FROM training_materials WHERE record_id IN (?,?) ORDER BY id',
                      (record['id'], record['source_id'])).fetchall()


def add_materials(db, identity, attachments):
    files = validated_attachments(attachments, extensions=MATERIAL_FORMATS)
    count = db.execute('SELECT count(*) FROM training_materials WHERE record_id=?', (identity,)).fetchone()[0]
    if count + len(files) > RECORD_FILE_LIMIT:
        raise ValueError(f'Mỗi hồ sơ lưu tối đa {RECORD_FILE_LIMIT} tài liệu tải lên.')
    db.executemany('INSERT INTO training_materials(record_id,name,data) VALUES (?,?,?)',
                   ((identity, name, attachment_store.put(db, data)) for name, data in files))
    return bool(files)


def title_agenda(fields):
    return field(fields, 'title', 160, required=True), field(fields, 'agenda', 2500, required=True)


def reference_url(fields):
    href = field(fields, 'reference_url', 500)
    if href:
        parsed = urlsplit(href)
        if parsed.scheme not in ('https','http') or not parsed.hostname or any(ch.isspace() for ch in href):
            raise ValueError('Dùng liên kết tài liệu bắt đầu bằng https:// hoặc http://.')
    return href


def proposal_values(fields):
    suggested = fields.get('suggested_date', '')
    if suggested:
        try:
            suggested = date.fromisoformat(suggested).isoformat()
        except ValueError as error:
            raise ValueError('Kiểm tra ngày đào tạo đề xuất.') from error
    return (*title_agenda(fields), suggested, reference_url(fields))


def session_values(fields):
    try:
        start, end = (meeting_time(fields.get(key, '')) for key in ('start','end'))
    except ValueError as error:
        raise ValueError('Chọn ngày và giờ đào tạo hợp lệ.') from error
    if start.strftime('%Y-%m-%dT%H:%M') < local_now() or end <= start:
        raise ValueError('Giờ bắt đầu phải từ hiện tại và giờ kết thúc phải sau giờ bắt đầu.')
    return (*title_agenda(fields), field(fields, 'trainer', 150), start.strftime('%Y-%m-%dT%H:%M'),
            end.strftime('%Y-%m-%dT%H:%M'), field(fields, 'location', 400, required=True), reference_url(fields))


def new_training(db, scope, kind, fields, attachments):
    department = fields.get('department', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        people = active_people(db)
        if kind == 'propose':
            if department not in scope.proposal_teams:
                raise PermissionError
            identity = db.execute("""INSERT INTO training_records(kind,state,department,author,title,agenda,suggested_date,reference_url)
                VALUES ('proposal','pending',?,?,?,?,?,?)""", (department, scope.actor, *proposal_values(fields))).lastrowid
            notify(db, identity, reviewers(people, department, scope.actor), scope.actor, 'propose')
        else:
            if not scope.can_schedule or department not in (*scope.schedule_teams, 'all'):
                raise PermissionError
            source = read_id(fields.get('proposal_id', ''))
            proposal = training_rows(db, scope, source).fetchone() if source else None
            if source and (not proposal or proposal['kind'] != 'proposal' or not can_manage(scope, proposal)):
                raise PermissionError
            if proposal and (proposal['state'] != 'pending' or department not in (proposal['department'], 'all')):
                raise ValueError('Chọn đề xuất đang chờ xử lý và đúng phòng đề xuất.')
            selected = choose_invitees(people, fields, department, scope.actor)
            if proposal and proposal['author'] != scope.actor and proposal['author'] in people:
                selected[proposal['author']] = 'learner'
            if not selected:
                raise ValueError('Chọn ít nhất một người tham gia.')
            identity = db.execute("""INSERT INTO training_records(kind,state,department,author,source_id,title,agenda,trainer,start,end,location,reference_url)
                VALUES ('session','scheduled',?,?,?,?,?,?,?,?,?,?)""", (department, scope.actor, source, *session_values(fields))).lastrowid
            add_invitees(db, identity, selected, scope.actor)
            if proposal:
                db.execute("UPDATE training_records SET state='converted',revision=revision+1 WHERE id=?", (source,))
                notify(db, source, [proposal['author']], scope.actor, 'scheduled')
        add_materials(db, identity, attachments)
    return identity


def update_training(db, scope, identity, fields, attachments):
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        record = training_rows(db, scope, identity).fetchone()
        if not record:
            raise PermissionError
        if action == 'read':
            db.execute('UPDATE training_notices SET seen=1 WHERE record_id=? AND recipient=?', (identity, scope.actor))
            return
        if str(record['revision']) != fields.get('revision'):
            raise ValueError('Hồ sơ vừa thay đổi. Tải lại trước khi tiếp tục.')
        if record['kind'] == 'proposal':
            if action == 'return' and record['state'] == 'pending' and can_manage(scope, record):
                note = field(fields, 'note', 1000, required=True)
                db.execute("UPDATE training_records SET state='returned',note=?,revision=revision+1 WHERE id=?", (note, identity))
                notify(db, identity, [record['author']], scope.actor, 'return')
            elif action == 'resubmit' and record['state'] == 'returned' and record['author'] == scope.actor:
                values = proposal_values(fields)
                db.execute("""UPDATE training_records SET title=?,agenda=?,suggested_date=?,reference_url=?,state='pending',
                    revision=revision+1 WHERE id=?""", (*values, identity))
                add_materials(db, identity, attachments)
                notify(db, identity, reviewers(active_people(db), record['department'], scope.actor), scope.actor, 'resubmit')
            else:
                raise PermissionError
            return
        if record['state'] != 'scheduled':
            raise PermissionError
        if action in ('accept','decline') and record['my_role'] and record['end'] > local_now():
            db.execute('UPDATE training_attendees SET response=? WHERE record_id=? AND username=?', (action, identity, scope.actor))
            db.execute('UPDATE training_notices SET seen=1 WHERE record_id=? AND recipient=?', (identity, scope.actor))
            return
        if not can_manage(scope, record):
            raise PermissionError
        if action == 'assess':
            if record['end'] > local_now():
                raise ValueError('Chỉ ghi nhận kết quả sau khi buổi học kết thúc.')
            student = fields.get('student', '')
            person = db.execute('SELECT role FROM training_attendees WHERE record_id=? AND username=?',
                                (identity, student)).fetchone()
            result = fields.get('result', '')
            if not person or result not in OUTCOMES:
                raise ValueError('Chọn người được mời và kết quả.')
            if result in ('pass', 'retry') and (person[0] != 'learner' or student == scope.actor):
                raise ValueError('Chỉ đánh giá người học khác. Người dự thính chỉ ghi nhận có mặt hoặc vắng.')
            note = field(fields, 'evidence', 500)
            if not note:
                raise ValueError('Ghi căn cứ điểm danh, đánh giá hoặc lý do cập nhật.')
            db.execute('INSERT INTO training_assessments(record_id,username,result,note,actor) VALUES(?,?,?,?,?)',
                       (identity, student, result, note, scope.actor))
            db.execute('UPDATE training_records SET revision=revision+1 WHERE id=?', (identity,))
            notify(db, identity, [student], scope.actor, action)
            return
        if action in ('edit', 'cancel') and record['end'] <= local_now():
            raise PermissionError
        current = {username for username, *_ in invitees(db, identity)}
        if action == 'edit':
            values = session_values(fields)
            if values == tuple(record[key] for key in ('title','agenda','trainer','start','end','location','reference_url')):
                return
            if values[3:6] != (record['start'], record['end'], record['location']):
                db.execute("UPDATE training_attendees SET response='pending' WHERE record_id=?", (identity,))
            db.execute("""UPDATE training_records SET title=?,agenda=?,trainer=?,start=?,end=?,location=?,reference_url=?,
                revision=revision+1 WHERE id=?""", (*values, identity))
        elif action == 'cancel':
            note = field(fields, 'note', 1000, required=True)
            db.execute("UPDATE training_records SET state='cancelled',note=?,revision=revision+1 WHERE id=?", (note, identity))
        elif action == 'materials':
            if not add_materials(db, identity, attachments):
                raise ValueError('Chọn tài liệu cần đính kèm.')
        elif action == 'invite' and record['end'] > local_now():
            selected = {name: role for name, role in choose_invitees(active_people(db), fields, record['department'],
                                                                     record['author']).items() if name not in current}
            if not selected:
                raise ValueError('Chọn người chưa được mời.')
            add_invitees(db, identity, selected, scope.actor)
            return
        else:
            raise PermissionError
        notify(db, identity, current | {record['author']}, scope.actor, action)


NOTICE_QUERY = f"""FROM training_notices n JOIN training_records r ON r.id=n.record_id
    LEFT JOIN training_attendees a ON a.record_id=r.id AND a.username=:actor
    WHERE n.recipient=:actor AND n.seen=0 AND {VISIBLE}"""


def notices(db, scope):
    return db.execute('SELECT n.record_id,n.action,r.title ' + NOTICE_QUERY + ' ORDER BY n.id DESC LIMIT 40', parameters(scope)).fetchall()


def notice_summary(db, scope):
    return db.execute('SELECT count(*),coalesce(max(n.id),0) ' + NOTICE_QUERY, parameters(scope)).fetchone()


def pending_training(db, scope):
    now = local_now()
    for record in training_rows(db, scope):
        if record['state'] == 'pending' and can_manage(scope, record):
            yield f'{URL}/{record["id"]}', record['title'], 'Xem đề xuất đào tạo', record['suggested_date']
        elif record['kind'] == 'session' and record['state'] == 'scheduled' and record['my_response'] == 'pending' and record['end'] > now:
            yield f'{URL}/{record["id"]}', record['title'], 'Phản hồi lời mời đào tạo', record['start']
