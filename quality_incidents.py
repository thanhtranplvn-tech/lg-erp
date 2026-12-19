import attachment_store
import re
from datetime import date, datetime, timedelta, timezone

from auth import DEPARTMENTS, is_ceo, job_title, user_departments
from production_plans import rows as named_rows
from records import MAX_ATTACHMENTS, validated_attachments
from workplace import department_recipients, insert_task


URL = '/records/quality-incidents'
ROUTE = re.compile(URL + r'(?:/(new|[1-9][0-9]{0,17}))?')
FILE_ROUTE = re.compile(URL + r'/([1-9][0-9]{0,17})/files/([1-9][0-9]{0,17})')
TITLE = 'Sự cố, sai lệch và khiếu nại'
KINDS = {'incident': 'Sự cố', 'deviation': 'Sai lệch', 'complaint': 'Khiếu nại', 'change': 'Thay đổi'}
STATES = {
    'draft': 'Bản nháp', 'assignment': 'Chờ QA phân công', 'processing': 'QA đang xử lý',
    'qa_review': 'Chờ Trưởng phòng QA duyệt', 'final_review': 'Chờ Ban Giám đốc duyệt', 'complete': 'Đã hoàn tất',
}
ACTIONS = {
    'save_draft': 'Lưu bản nháp', 'submit': 'Gửi QA tiếp nhận', 'assign': 'Phân công xử lý',
    'reassign': 'Đổi người xử lý QA', 'add_task': 'Giao công việc', 'submit_review': 'Trình Trưởng phòng QA',
    'follow_up': 'CAPA chưa hiệu quả · Yêu cầu theo dõi tiếp',
    'approve_qa': 'QA duyệt và chuyển Ban Giám đốc', 'approve_final': 'Duyệt và hoàn tất',
}
ASSIGN_PERMISSION = 'quality_incident_assign'
REVIEW_PERMISSION = 'quality_incident_review'
PERMISSIONS = {
    ASSIGN_PERMISSION: 'Phân công xử lý sự cố, sai lệch, khiếu nại và thay đổi (QA)',
    REVIEW_PERMISSION: 'Duyệt hồ sơ sự cố, sai lệch, khiếu nại và thay đổi (QA)',
}
VIETNAM = timezone(timedelta(hours=7))


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS quality_incidents (
            id INTEGER PRIMARY KEY,
            kind TEXT NOT NULL CHECK(kind IN ('incident','deviation','complaint','change') OR (kind='' AND state='draft')),
            description TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('draft','assignment','processing','qa_review','final_review','complete')),
            creator TEXT NOT NULL REFERENCES users(username),
            department TEXT NOT NULL,
            owner TEXT REFERENCES users(username),
            due TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL DEFAULT 0,
            summary TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS quality_incidents_creator ON quality_incidents(creator,id DESC);
        CREATE TABLE IF NOT EXISTS quality_incident_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id INTEGER NOT NULL REFERENCES quality_incidents(id),
            name TEXT NOT NULL, data BLOB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS quality_incident_files_parent ON quality_incident_files(incident_id,id);
        CREATE TABLE IF NOT EXISTS quality_incident_events (
            id INTEGER PRIMARY KEY,
            incident_id INTEGER NOT NULL REFERENCES quality_incidents(id),
            action TEXT NOT NULL,
            actor TEXT NOT NULL REFERENCES users(username),
            note TEXT NOT NULL,
            due TEXT NOT NULL,
            happened TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS quality_incident_history ON quality_incident_events(incident_id,id DESC);
        CREATE TABLE IF NOT EXISTS quality_incident_children (
            incident_id INTEGER NOT NULL REFERENCES quality_incidents(id),
            task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id),
            replaces INTEGER UNIQUE REFERENCES quality_incident_children(task_id)
        );
        CREATE INDEX IF NOT EXISTS quality_incident_children_case ON quality_incident_children(incident_id,task_id);
        CREATE TABLE IF NOT EXISTS quality_incident_notices (
            event_id INTEGER NOT NULL REFERENCES quality_incident_events(id),
            username TEXT NOT NULL REFERENCES users(username),
            seen INTEGER NOT NULL DEFAULT 0 CHECK(seen IN (0,1)),
            PRIMARY KEY(event_id,username)
        );
        CREATE INDEX IF NOT EXISTS quality_incident_inbox ON quality_incident_notices(username,seen,event_id DESC);
    """)


def code(identity):
    return f'CL-{identity:06d}'


def person_tokens(user):
    return set((user[2] or '').split(','))


def qa_member(user):
    return 'qa' in user_departments(user) and (
        user[1] == 'admin' or user[2] is None or bool(person_tokens(user) & {'qa', 'quality', *PERMISSIONS}))


def is_head(user):
    return job_title(user).startswith(('truong phong', 'truong bo phan'))


def can_approve_qa(user):
    return qa_member(user) and (
        REVIEW_PERMISSION in person_tokens(user) or (user[4] == 'qa' and is_head(user))
    )


def can_assign(user):
    return qa_member(user) and (
        ASSIGN_PERMISSION in person_tokens(user)
        or (user[4] == 'qa' and (is_head(user) or job_title(user).startswith(('pho phong', 'pho bo phan')))))


def can_approve_final(user):
    return is_ceo(user) or (
        user[4] == 'management' and bool(re.match(r'^(?:pho )?(?:(?:tong )?giam doc|tgd)(?:$| )', job_title(user))))


def people(db):
    return db.execute("""
        SELECT username,role,modules,full_name,department,position
        FROM users WHERE active=1 AND locked=0 ORDER BY full_name,username
    """).fetchall()


def qa_people(db):
    recipients = {username for username, _, _ in department_recipients(db, 'qa')}
    return [(person[0], person[3] or person[0]) for person in people(db)
            if (person[0] in recipients or person[1] == 'admin') and qa_member(person)]


def department_leads(db):
    recipients = {(username, department) for username, _, department in department_recipients(db)}
    return [(person[0], person[3] or person[0], person[4]) for person in people(db)
            if (person[0], person[4]) in recipients and is_head(person)]


def rows(db, user, identity=None):
    return named_rows(db, """
        SELECT i.*, coalesce(nullif(c.full_name,''),i.creator) AS creator_name,
               coalesce(nullif(o.full_name,''),i.owner,'') AS owner_name
        FROM quality_incidents i
        JOIN users c ON c.username=i.creator
        LEFT JOIN users o ON o.username=i.owner
        WHERE (? IS NULL OR i.id=?)
            AND (i.creator=? OR (i.state<>'draft' AND ?))
        ORDER BY i.id DESC
    """, (identity, identity, user[0], qa_member(user) or user[4] == 'management')).fetchall()


def actions(user, row):
    state = row['state']
    if state == 'draft' and row['creator'] == user[0]:
        return ('save_draft', 'submit')
    if state == 'assignment' and can_assign(user):
        return ('assign',)
    if state == 'processing':
        assigned = ('add_task', 'submit_review') if row['owner'] == user[0] and qa_member(user) else ()
        return assigned + (('reassign',) if can_assign(user) else ())
    if state == 'qa_review' and can_approve_qa(user):
        return ('approve_qa', 'follow_up')
    if state == 'final_review' and can_approve_final(user):
        return ('approve_final',)
    return ()


def attention(db, user):
    return [row for row in rows(db, user) if row['state'] != 'draft'
            and any(action != 'reassign' for action in actions(user, row))]


def children(db, identity):
    return named_rows(db, """
        SELECT t.id,t.title,t.description,t.owner,t.department,t.due,
               CASE WHEN successor.task_id IS NOT NULL THEN 'superseded'
                    WHEN removed.task_id IS NOT NULL THEN 'removed'
                    WHEN t.closed_without_completion=1 THEN 'closed' ELSE t.status END AS status,
               coalesce((SELECT group_concat(note,char(10)) FROM
                    (SELECT note FROM workplace_events
                     WHERE task_id=t.id AND action IN ('update','complete','close') AND note<>''
                     ORDER BY id)), '') AS report
        FROM quality_incident_children child
        JOIN workplace_tasks t ON t.id=child.task_id
        LEFT JOIN workplace_removed_tasks removed ON removed.task_id=t.id
        LEFT JOIN quality_incident_children successor ON successor.replaces=t.id
        WHERE child.incident_id=? ORDER BY t.id
    """, (identity,)).fetchall()


def history(db, identity):
    return named_rows(db, """
        SELECT e.action,e.actor,coalesce(nullif(u.full_name,''),e.actor) AS actor_name,e.note,e.happened,e.due
        FROM quality_incident_events e JOIN users u ON u.username=e.actor
        WHERE e.incident_id=? ORDER BY e.id DESC
    """, (identity,)).fetchall()


def read_text(fields, key, label, limit, *, required=False):
    value = fields.get(key, '').strip()
    if required and not value:
        raise ValueError(f'Nhập {label}.')
    if len(value) > limit:
        raise ValueError(f'{label.capitalize()} tối đa {limit} ký tự.')
    return value


def event(db, identity, action, actor, note, due, now, recipients=()):
    key = db.execute("""
        INSERT INTO quality_incident_events(incident_id,action,actor,note,due,happened)
        VALUES (?,?,?,?,?,?)
    """, (identity, action, actor, note, due, now.isoformat(timespec='seconds'))).lastrowid
    db.executemany('INSERT INTO quality_incident_notices(event_id,username) VALUES (?,?)',
                   ((key, username) for username in set(recipients) if username and username != actor))


def create_child(db, row, user, fields):
    assignee = fields.get('assignee', '')
    lead = next((lead for lead in department_leads(db) if lead[0] == assignee and assignee != user[0]), None)
    if not lead:
        raise ValueError('Chọn trưởng phòng đang hoạt động để nhận việc.')
    description = read_text(fields, 'task_description', 'yêu cầu công việc', 4000, required=True)
    try:
        due = date.fromisoformat(fields.get('task_due', '')).isoformat()
    except ValueError as error:
        raise ValueError('Chọn hạn hoàn thành công việc hợp lệ.') from error
    replaces = None
    if replacement := fields.get('replaces', ''):
        if not re.fullmatch(r'[1-9][0-9]{0,17}', replacement):
            raise ValueError('Chọn công việc đã kết thúc hoặc đã xóa trong hồ sơ này.')
        replaces = int(replacement)
        if not any(child['id'] == replaces and child['status'] in ('closed', 'removed')
                   for child in children(db, row['id'])):
            raise ValueError('Chọn công việc đã kết thúc hoặc đã xóa trong hồ sơ này.')
    title = f'{code(row["id"])} · {KINDS[row["kind"]]}'
    task = insert_task(db, user[0], 'qa', {
        'title': title, 'description': description, 'department': lead[2], 'assignee': assignee, 'due': due,
    }, direct_scope='*')
    db.execute('UPDATE workplace_tasks SET requires_completion_report=1 WHERE id=?', (task,))
    db.execute('INSERT INTO quality_incident_children VALUES (?,?,?)', (row['id'], task, replaces))
    previous = f' · Thay công việc #{replaces}' if replaces else ''
    return f'{lead[1]} · {DEPARTMENTS[lead[2]]} · Công việc #{task}{previous}'


def attached_files(db, identity):
    return db.execute('SELECT id,name FROM quality_incident_files WHERE incident_id=? ORDER BY id',
                      (identity,)).fetchall()


def update_files(db, identity, attachments, removed):
    incoming = validated_attachments(attachments)
    saved = dict(attached_files(db, identity))
    if not removed.issubset({str(key) for key in saved}):
        raise ValueError('Tệp cần xóa không còn trong hồ sơ. Mở lại hồ sơ để kiểm tra.')
    if len(saved) - len(removed) + len(incoming) > MAX_ATTACHMENTS:
        raise ValueError(f'Hồ sơ chỉ lưu tối đa {MAX_ATTACHMENTS} tệp. Chọn tệp cần bỏ trước khi lưu.')
    db.executemany('DELETE FROM quality_incident_files WHERE incident_id=? AND id=?',
                   [(identity, key) for key in removed])
    db.executemany('INSERT INTO quality_incident_files(incident_id,name,data) VALUES(?,?,?)',
                   [(identity, name, attachment_store.put(db, data)) for name, data in incoming])
    changes = [f'Bỏ tệp: {name}' for key, name in saved.items() if str(key) in removed]
    changes.extend(f'Thêm tệp: {name}' for name, _ in incoming)
    return '\n'.join(changes)


def save(db, user, identity, fields, now=None, *, attachments=None):
    action, actor = fields.get('action'), user[0]
    now = now or datetime.now(VIETNAM)
    now = now.astimezone(VIETNAM) if now.tzinfo else now.replace(tzinfo=VIETNAM)
    with db:
        db.execute('BEGIN IMMEDIATE')
        user = db.execute("""
            SELECT username,role,modules,full_name,department,position FROM users
            WHERE username=? AND active=1 AND locked=0
        """, (actor,)).fetchone()
        if user is None:
            raise PermissionError
        available = rows(db, user, identity) if identity is not None else []
        if identity is not None and not available:
            raise LookupError
        row = available[0] if available else None
        if action not in (actions(user, row) if row else ('save_draft',)):
            raise PermissionError
        if row and fields.get('revision') != str(row['revision']):
            raise ValueError('Hồ sơ vừa thay đổi. Kiểm tra lại trước khi tiếp tục.')
        recipients = []
        note = read_text(fields, 'note', 'ghi chú', 2000)
        due = row['due'] if row else ''
        removed = {key.removeprefix('remove_file_') for key, value in fields.items()
                   if key.startswith('remove_file_') and value == '1'}
        if (attachments or removed) and action != 'save_draft':
            raise ValueError('Chỉnh sửa tệp trong bản nháp trước khi gửi QA.')
        if action == 'save_draft':
            kind = fields.get('kind', '').strip()
            if kind and kind not in KINDS:
                raise ValueError('Chọn loại hồ sơ sự cố, sai lệch, khiếu nại hoặc thay đổi.')
            description = read_text(fields, 'description', 'nội dung hồ sơ', 4000)
            if row:
                db.execute("""
                    UPDATE quality_incidents SET kind=?,description=?,revision=revision+1 WHERE id=?
                """, (kind, description, identity))
            else:
                identity = db.execute("""
                    INSERT INTO quality_incidents(kind,description,state,creator,department) VALUES (?,?,'draft',?,?)
                """, (kind, description, actor, user[4])).lastrowid
            if attachments or removed:
                note = update_files(db, identity, attachments, removed)
        elif action == 'submit':
            if row['kind'] not in KINDS or not row['description'].strip():
                raise ValueError('Bổ sung loại hồ sơ và nội dung trước khi gửi QA.')
            due = (now + timedelta(hours=3)).isoformat(timespec='seconds')
            recipients = [person[0] for person in people(db) if can_assign(person) or person[4] == 'management']
            db.execute("""
                UPDATE quality_incidents SET state='assignment',due=?,revision=revision+1 WHERE id=?
            """, (due, identity))
        else:
            state, owner, summary = row['state'], row['owner'], row['summary']
            if action in ('assign', 'reassign'):
                owner = fields.get('assignee', '')
                person_name = dict(qa_people(db)).get(owner)
                if not person_name:
                    raise ValueError('Chọn nhân viên QA đang hoạt động để xử lý.')
                if owner == row['owner']:
                    raise ValueError('Chọn người xử lý khác trong phòng QA.')
                state = 'processing'
                due = (now + timedelta(days=1)).isoformat(timespec='seconds')
                recipients = [owner]
                note = f'Người xử lý · {person_name}'
                if action == 'reassign':
                    note = f'Người xử lý · {row["owner_name"]} → {person_name}'
                    recipients.append(row['owner'])
            elif action == 'add_task':
                note = create_child(db, row, user, fields)
            elif action == 'submit_review':
                if any(child['status'] not in ('complete', 'superseded') for child in children(db, identity)):
                    raise ValueError('Hoàn thành các công việc đang giao trước khi trình Trưởng phòng QA.')
                summary = read_text(fields, 'summary', 'tổng hợp xử lý và tình trạng hồ sơ giấy', 4000, required=True)
                state = 'qa_review'
                recipients = [person[0] for person in people(db) if can_approve_qa(person)]
            elif action == 'follow_up':
                assignee = fields.get('assignee', '')
                if assignee not in dict(qa_people(db)):
                    raise ValueError('Chọn nhân viên QA theo dõi tiếp.')
                if not note:
                    raise ValueError('Ghi kết quả chưa đạt và yêu cầu cần kiểm tra lại.')
                try:
                    deadline = datetime.strptime(fields.get('follow_due', ''), '%Y-%m-%d').replace(
                        hour=23, minute=59, tzinfo=VIETNAM)
                except ValueError:
                    raise ValueError('Chọn ngày đánh giá lại.') from None
                if deadline <= now:
                    raise ValueError('Hạn đánh giá lại phải sau thời điểm hiện tại.')
                due = deadline.isoformat(timespec='seconds')
                recipients = [owner, assignee]
                state, owner = 'processing', assignee
                note = f'Giao {assignee} · {note}'
            elif action == 'approve_qa':
                outcome = {'effective': 'CAPA có hiệu quả', 'na': 'Không áp dụng CAPA'}.get(fields.get('effect'))
                if not outcome or not note:
                    raise ValueError('Chọn kết quả CAPA và ghi căn cứ. Nếu chưa hiệu quả, chọn Theo dõi tiếp.')
                note = f'{outcome} · {note}'
                state = 'final_review'
                recipients = [person[0] for person in people(db) if can_approve_final(person)]
            elif action == 'approve_final':
                state = 'complete'
                recipients = [row['creator'], owner]
            db.execute("""
                UPDATE quality_incidents SET state=?,owner=?,due=?,summary=?,revision=revision+1 WHERE id=?
            """, (state, owner, due, summary, identity))
        event(db, identity, action, actor, note, due if action in ('submit', 'assign', 'reassign', 'follow_up') else '', now, recipients)
    return identity


def notices(db, user):
    events = db.execute("""
        SELECT e.id,i.id,i.kind,e.action,e.happened
        FROM quality_incident_notices n
        JOIN quality_incident_events e ON e.id=n.event_id
        JOIN quality_incidents i ON i.id=e.incident_id
        WHERE n.username=? AND n.seen=0
            AND (i.creator=? OR (i.state<>'draft' AND ?))
        ORDER BY e.id DESC
    """, (user[0], user[0], qa_member(user) or user[4] == 'management')).fetchall()
    return [(key, identity, f'{code(identity)} · {KINDS[kind]} · {ACTIONS[action]}', happened)
            for key, identity, kind, action, happened in events]


def mark_notices(db, user, event=None):
    eligible = [(key, identity) for key, identity, _, _ in notices(db, user) if event is None or key == event]
    db.executemany('UPDATE quality_incident_notices SET seen=1 WHERE event_id=? AND username=?',
                   ((key, user[0]) for key, _ in eligible))
    return eligible[0][1] if eligible and event is not None else None
