import attachment_store
import task_checkpoints
from datetime import date, timedelta

from auth import DEPARTMENTS, has_department_membership, user_departments
from avatars import image_content
from records import field, validated_attachments


TASK_STATES = {'waiting': 'Chờ tiếp nhận', 'working': 'Đang xử lý', 'complete': 'Hoàn tất', 'closed': 'Đã kết thúc'}
ACTIVE_TASK_STATES = ('waiting', 'working')
EVENTS = {'create': 'Giao việc', 'receive': 'Tiếp nhận', 'update': 'Cập nhật tiến độ', 'forward': 'Chuyển tiếp', 'assign': 'Phân công',
          'complete': 'Hoàn tất', 'close': 'Kết thúc công việc', 'edit': 'Chỉnh sửa công việc'}
PARTICIPANT_ROLES = {'collaborator': 'Phối hợp', 'watcher': 'Theo dõi'}
MAX_PARTICIPANTS = 30
WORKPLACE_FILE_COUNT = 4


def initialize_workplace(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS workplace_tasks (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            origin TEXT NOT NULL,
            department TEXT NOT NULL,
            due TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'waiting' CHECK(status IN ('waiting','working','complete')),
            progress INTEGER NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 100),
            owner TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS workplace_events (
            id INTEGER PRIMARY KEY,
            task_id INTEGER NOT NULL REFERENCES workplace_tasks(id),
            action TEXT NOT NULL,
            actor TEXT NOT NULL,
            origin TEXT NOT NULL,
            destination TEXT NOT NULL,
            note TEXT NOT NULL,
            progress INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS workplace_events_task ON workplace_events(task_id, id);
        CREATE TABLE IF NOT EXISTS workplace_response_deadlines (
            task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id) ON DELETE CASCADE,
            response_due TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workplace_task_files (
            task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id),
            file_name TEXT NOT NULL, file_data BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workplace_event_files (
            id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES workplace_events(id),
            file_name TEXT NOT NULL, file_data BLOB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS workplace_event_files_event ON workplace_event_files(event_id,id);
        CREATE TABLE IF NOT EXISTS workplace_notice_reads (
            event_id INTEGER NOT NULL REFERENCES workplace_events(id),
            username TEXT NOT NULL,
            PRIMARY KEY(event_id,username)
        );
        CREATE TABLE IF NOT EXISTS workplace_removed_tasks (
            task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id),
            removed_by TEXT NOT NULL,
            removed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS workplace_comment_recipients (
            event_id INTEGER NOT NULL REFERENCES workplace_events(id),
            username TEXT NOT NULL,
            department TEXT NOT NULL,
            PRIMARY KEY(event_id,username,department)
        );
        CREATE TABLE IF NOT EXISTS workplace_task_participants (
            task_id INTEGER NOT NULL REFERENCES workplace_tasks(id),
            username TEXT NOT NULL REFERENCES users(username),
            role TEXT NOT NULL CHECK(role IN ('collaborator','watcher')),
            acknowledged INTEGER NOT NULL DEFAULT 0 CHECK(acknowledged IN (0,1)),
            progress INTEGER NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 100),
            PRIMARY KEY(task_id,username)
        );
        CREATE INDEX IF NOT EXISTS workplace_participants_username ON workplace_task_participants(username,task_id);
    """)
    task_checkpoints.initialize(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = {row[1] for row in db.execute('PRAGMA table_info(workplace_tasks)')}
        # Keep the existing terminal state for linked quotation and production records.
        if 'closed_without_completion' not in columns:
            db.execute('ALTER TABLE workplace_tasks ADD COLUMN closed_without_completion INTEGER NOT NULL DEFAULT 0')
        if 'requires_completion_report' not in columns:
            db.execute('ALTER TABLE workplace_tasks ADD COLUMN requires_completion_report INTEGER NOT NULL DEFAULT 0')


def department_input(fields):
    department = fields.get('department', '')
    if department not in DEPARTMENTS:
        raise ValueError('Chọn phòng ban tiếp nhận.')
    return department


def direct_recipients(db, scope='*'):
    return db.execute("""
        SELECT username, full_name, department FROM users
        WHERE active=1 AND locked=0 AND role='member'
          AND (modules IS NULL OR instr(',' || modules || ',', ',tasks,') > 0)
          AND (? = '*' OR department = ?)
        ORDER BY department, full_name, username
    """, (scope, scope)).fetchall()


def receiving_members(db):
    for person in db.execute("""
        SELECT username,role,modules,full_name,department,position FROM users
        WHERE active=1 AND locked=0 AND role='member' ORDER BY full_name,username
    """):
        if person[2] is not None and 'tasks' not in person[2].split(',') and not has_department_membership(person[2]):
            continue
        yield person


def department_recipients(db, scope='*'):
    return [(person[0], person[3], team) for person in receiving_members(db)
            for team in user_departments(person) if scope in ('*', team)]


def select_assignee(db, target, owner, direct_scope):
    if not owner:
        return ''
    if direct_scope not in ('*', target):
        raise PermissionError('Bạn chưa được cấp quyền phân công đích danh trong phòng này.')
    if not any(name == owner for name, _, _ in department_recipients(db, target)):
        raise ValueError('Chọn nhân viên có quyền nhận việc ở phòng ban đã chọn.')
    return owner


def team_scope(department):
    teams = (department,) if isinstance(department, str) else department or ()
    return ',' + ','.join(teams) + ','


def accepts_team(department, team):
    return department is None or (department == team if isinstance(department, str) else team in department)


def primary_team(department):
    return department if isinstance(department, str) else next(iter(department or ()), 'management')


def task_participants(db, identity):
    return db.execute("""
        SELECT p.username,coalesce(nullif(u.full_name,''),p.username),p.role,p.acknowledged,p.progress
        FROM workplace_task_participants p JOIN users u USING(username)
        WHERE p.task_id=? ORDER BY p.role,u.full_name,p.username
    """, (identity,)).fetchall()


def participant_role(db, identity, actor):
    row = db.execute('SELECT role FROM workplace_task_participants WHERE task_id=? AND username=?',
                     (identity, actor)).fetchone()
    return row[0] if row else ''


def selected_participants(db, fields, scope, owner, *excluded):
    selected = {}
    for key, value in fields.items():
        role, _, username = key.partition('_')
        if role not in PARTICIPANT_ROLES or value != '1':
            continue
        if username in selected or username in excluded or username == owner:
            raise ValueError('Mỗi người chỉ được chọn một vai trò trong công việc.')
        selected[username] = role
    if not selected:
        return selected
    if not scope:
        raise PermissionError('Bạn chưa được cấp quyền chọn người tham gia.')
    if not owner:
        raise ValueError('Chọn người chịu trách nhiệm chính trước khi thêm người tham gia.')
    if len(selected) > MAX_PARTICIPANTS:
        raise ValueError(f'Chọn tối đa {MAX_PARTICIPANTS} người phối hợp và theo dõi.')
    allowed = {person for person, _, _ in department_recipients(db, scope)}
    if not selected.keys() <= allowed:
        if scope != '*' and not (selected.keys() - allowed).isdisjoint(
            person for person, _, _ in department_recipients(db)
        ):
            raise PermissionError('Chỉ được chọn người tham gia trong phòng mình.')
        raise ValueError('Chọn nhân viên đang hoạt động và có quyền Workplace.')
    return selected


def task_event(db, identity, action, actor, origin, destination, note, progress):
    return db.execute("""
        INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress) VALUES (?,?,?,?,?,?,?)
    """, (identity, action, actor, origin, destination, note, progress)).lastrowid


def notify_people(db, event, actor, people):
    db.executemany('INSERT OR IGNORE INTO workplace_comment_recipients VALUES (?, ?, ?)',
                   [(event, username, '') for username in set(people) if username and username != actor])


def secondary_users(db, identity):
    return [username for username, in db.execute(
        """SELECT username FROM workplace_task_participants WHERE task_id=?
           UNION SELECT actor FROM workplace_events WHERE task_id=? AND action IN ('assign','forward')""",
        (identity, identity))]


def create_task(db, actor, department, fields, *, direct_scope='', attachment=None, standard=False):
    with db:
        db.execute('BEGIN IMMEDIATE')
        return insert_task(db, actor, department, fields, direct_scope=direct_scope, attachment=attachment,
                           standard=standard)


def suggested_response(db, current):
    """Next working day under the ERP production calendar. A suggestion, not a retroactive SLA."""
    day = date.fromisoformat(current) + timedelta(days=1)
    holidays = set()
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='manufacturing_holidays'").fetchone():
        holidays = {r[0] for r in db.execute('SELECT day FROM manufacturing_holidays WHERE day>?', (current,))}
    while day.weekday() >= 5 or day.isoformat() in holidays:
        day += timedelta(days=1)
    return day.isoformat()


def validate_new_due(due):
    from products import today

    current = today()
    if due < current:
        raise ValueError('Chọn hạn xử lý từ hôm nay trở đi.')
    return current


def response_deadline(value, due, previous=''):
    """Validate the separate first acknowledgement date, including legacy tasks without one."""
    from products import today

    if not value:
        return ''
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError('Chọn hạn phản hồi hợp lệ.') from None
    if value != previous and value < today():
        raise ValueError('Chọn hạn phản hồi từ hôm nay trở đi.')
    if value > due:
        raise ValueError('Hạn phản hồi không được sau hạn xử lý.')
    return value


def response_info(db, identity):
    return db.execute("""SELECT
        coalesce((SELECT response_due FROM workplace_response_deadlines WHERE task_id=?),''),
        (SELECT created_at FROM workplace_events WHERE task_id=? AND action='receive' ORDER BY id LIMIT 1)
    """, (identity,identity)).fetchone()


def pending_responses(db, tasks):
    ids = [row[0] for row in tasks if row[6] == 'waiting']
    pending = {}
    for start in range(0, len(ids), 800):
        batch = ids[start:start+800]
        marks = ','.join('?' for _ in batch)
        pending.update(db.execute(f"""SELECT task_id,response_due FROM workplace_response_deadlines d
                        WHERE task_id IN ({marks}) AND NOT EXISTS(
                            SELECT 1 FROM workplace_events e WHERE e.task_id=d.task_id AND e.action='receive')
                        """, batch))
    return pending


def insert_task(db, actor, department, fields, *, direct_scope='', attachment=None, standard=False):
    sender = department or 'management'
    title = field(fields, 'title', 180, required=True)
    files = validated_attachments(attachment)
    filename, data = files[0] if files else (None, None)
    description = field(fields, 'description', 4000, required=not filename) or 'Xem yêu cầu chi tiết trong tài liệu đính kèm.'
    try:
        due = date.fromisoformat(fields.get('due', '')).isoformat()
    except ValueError as error:
        raise ValueError('Chọn hạn xử lý hợp lệ.') from error
    response = fields.get('response_due')
    if standard:
        current = validate_new_due(due)
        # Old clients did not submit this input. The new form displays the suggestion
        # before posting and cannot silently replace a deliberately cleared date.
        if response is None:
            response = min(due, suggested_response(db, current))
        if not response:
            raise ValueError('Chọn hạn phản hồi lần đầu để người nhận biết khi nào cần tiếp nhận.')
    response = response_deadline(response, due)
    target_value = fields.get('department', '')
    owner = ''
    if target_value.startswith('person:'):
        if not direct_scope:
            raise PermissionError('Bạn chưa được cấp quyền giao việc đích danh.')
        recipient = target_value.removeprefix('person:')
        registered = next((row for row in direct_recipients(db) if row[0] == recipient and row[2] in DEPARTMENTS), None)
        if not registered:
            raise ValueError('Người nhận cần có tài khoản đang hoạt động, phòng ban và quyền Workplace.')
        owner, _, target = registered
        if direct_scope != '*' and target != direct_scope:
            raise PermissionError('Chỉ được giao đích danh cho nhân viên trong phòng mình.')
        if standard and fields.get('assignee') and fields['assignee'] != owner:
            raise ValueError('Chỉ chọn một người chịu trách nhiệm chính.')
    else:
        target = department_input(fields)
        owner = select_assignee(db, target, fields.get('assignee', ''), direct_scope)
        if standard and not owner:
            if not department_recipients(db, target):
                raise ValueError('Phòng này chưa có người đủ quyền nhận việc. Liên hệ quản trị viên để kiểm tra.')
            if direct_scope in ('*', target):
                raise ValueError('Chọn một người chịu trách nhiệm chính trong phòng tiếp nhận.')
    participants = selected_participants(db, fields, direct_scope, owner, actor)
    task_id = db.execute("""
        INSERT INTO workplace_tasks(title,description,origin,department,due,owner) VALUES (?,?,?,?,?,?)
    """, (title, description, sender, target, due, owner)).lastrowid
    db.executemany('INSERT INTO workplace_task_participants(task_id,username,role) VALUES (?,?,?)',
                   [(task_id, username, role) for username, role in participants.items()])
    notes = [f'Chỉ định người nhận: {owner}'] if owner else []
    if standard:
        if not owner:
            notes.append('Giao phòng tiếp nhận · Chờ phân công người phụ trách')
        notes.append(f'Hạn xử lý ban đầu · {due}')
    if response:
        db.execute('INSERT INTO workplace_response_deadlines(task_id,response_due) VALUES (?,?)', (task_id,response))
        notes.append(f'Hạn phản hồi lần đầu · {response}')
    notes.extend(f'{PARTICIPANT_ROLES[role]}: {username}' for username, role in sorted(participants.items()))
    event = task_event(db, task_id, 'create', actor, sender, target, '\n'.join(notes), 0)
    notify_people(db, event, actor, participants)
    if filename:
        db.execute('INSERT INTO workplace_task_files VALUES (?,?,?)', (task_id, filename, attachment_store.put(db, data)))
    save_event_files(db, event, files[1:])
    return task_id


# Shared by the detail route and the CEO summary. Membership in management alone
# does not grant access to private interdepartmental tasks.
VISIBLE_TASK = """
          NOT EXISTS (SELECT 1 FROM workplace_removed_tasks WHERE task_id=tasks.id)
          AND (:admin OR instr(:teams,',' || tasks.department || ',')>0 OR EXISTS (
              SELECT 1 FROM workplace_task_participants WHERE task_id=tasks.id AND username=:actor
          ) OR EXISTS (
              SELECT 1 FROM workplace_events
              WHERE task_id = tasks.id AND action NOT IN ('comment','edit')
              AND (instr(:teams,',' || origin || ',')>0 OR instr(:teams,',' || destination || ',')>0)
          ))"""


def task_list(db, department, task_id=None, *, assignee=None, creator=None, actor=None, include_delegated=False):
    return db.execute(f"""
        SELECT id,title,description,origin,department,due,
               CASE WHEN status='complete' AND closed_without_completion=1 THEN 'closed' ELSE status END,
               progress,owner,revision
        FROM workplace_tasks AS tasks
        WHERE {VISIBLE_TASK}
          AND (:task IS NULL OR tasks.id = :task)
          AND (:assignee IS NULL OR tasks.owner = :assignee OR EXISTS (
              SELECT 1 FROM workplace_task_participants WHERE task_id=tasks.id AND username=:assignee
          ) OR (:delegated AND EXISTS (
              SELECT 1 FROM workplace_events WHERE task_id=tasks.id AND actor=:assignee AND action IN ('assign','forward')
          )
          ) OR (
              tasks.owner = '' AND tasks.status = 'waiting' AND instr(:teams,',' || tasks.department || ',')>0
          ))
          AND (:creator IS NULL OR EXISTS (
              SELECT 1 FROM workplace_events WHERE task_id=tasks.id AND action='create' AND actor=:creator
          ))
        ORDER BY tasks.status = 'complete', tasks.due, tasks.id DESC
    """, dict(task=task_id, admin=department is None, teams=team_scope(department), assignee=assignee,
              creator=creator, actor=actor or assignee, delegated=include_delegated)).fetchall()


INCOMING_NOTICES = """
    WITH visible AS (
        SELECT t.*,p.role AS participant_role
        FROM workplace_tasks t LEFT JOIN workplace_task_participants p ON p.task_id=t.id AND p.username=:actor
        WHERE NOT EXISTS (SELECT 1 FROM workplace_removed_tasks r WHERE r.task_id=t.id)
          AND (:admin OR p.role IS NOT NULL OR instr(:teams,',' || t.department || ',')>0 OR EXISTS (
              SELECT 1 FROM workplace_events prior WHERE prior.task_id=t.id AND prior.action NOT IN ('comment','edit')
              AND (instr(:teams,',' || prior.origin || ',')>0 OR instr(:teams,',' || prior.destination || ',')>0)
          ))
    ), candidates AS (
        SELECT e.id,t.id AS task_id,CASE
            WHEN e.action='hold' THEN 'Tạm giữ · ' || t.title
            WHEN e.action='release_hold' THEN 'Tiếp tục gửi · ' || t.title
            ELSE t.title
        END AS title,e.actor,t.due
        FROM visible t JOIN workplace_events e ON e.id=(
            SELECT max(i.id) FROM workplace_events i
            WHERE i.task_id=t.id AND i.destination=t.department
              AND i.action IN ('create','forward','assign','clarify','reply','return','approve','reject','revise',
                               'submit_final','approve_final','return_final','attach_result','sales_propose',
                               'approve_content','attach_signed','publish_existing','request_pdf',
                               'hold','release_hold')
        )
        WHERE t.status<>'complete' AND (
            (t.owner=:actor AND (:admin OR instr(:teams,',' || t.department || ',')>0))
            OR (t.owner='' AND t.participant_role IS NULL AND instr(:teams,',' || t.department || ',')>0)
        )
        UNION ALL
        SELECT e.id,t.id,CASE
            WHEN e.action='create' AND t.participant_role='collaborator' THEN 'Mời phối hợp · '
            WHEN e.action='create' AND t.participant_role='watcher' THEN 'Theo dõi · '
            WHEN e.action='edit' THEN 'Đã sửa công việc · '
            WHEN e.action='comment' THEN 'Trao đổi · '
            WHEN e.action='complete' THEN 'Đã hoàn thành · '
            WHEN e.action='close' THEN 'Đã kết thúc · '
            ELSE 'Cập nhật công việc · '
        END || t.title,e.actor,t.due
        FROM workplace_events e JOIN visible t ON t.id=e.task_id
        WHERE (t.status<>'complete' OR e.action<>'create') AND EXISTS (
          SELECT 1 FROM workplace_comment_recipients c WHERE c.event_id=e.id
          AND (c.username=:actor OR (c.username='' AND c.department=t.department
               AND instr(:teams,',' || t.department || ',')>0 AND (t.owner='' OR t.owner=:actor)))
        )
    ), unread AS (
        SELECT * FROM candidates c WHERE c.actor<>:actor AND (:event IS NULL OR c.id=:event)
          AND NOT EXISTS (SELECT 1 FROM workplace_notice_reads r WHERE r.event_id=c.id AND r.username=:actor)
    )
"""


def incoming_notices(db, actor, department, event=None):
    return db.execute(INCOMING_NOTICES + 'SELECT id,task_id,title,actor,due FROM unread ORDER BY id DESC LIMIT 50',
                      dict(actor=actor, teams=team_scope(department), admin=department is None, event=event)).fetchall()


def incoming_notice_summary(db, actor, department):
    return db.execute(INCOMING_NOTICES + 'SELECT count(*),coalesce(max(id),0) FROM unread',
                      dict(actor=actor, teams=team_scope(department), admin=department is None, event=None)).fetchone()


def mark_notice_read(db, actor, department, event):
    with db:
        db.execute('BEGIN IMMEDIATE')
        notices = incoming_notices(db, actor, department, event)
        if not notices:
            return None
        db.execute('INSERT INTO workplace_notice_reads VALUES (?,?)', (event, actor))
        return notices[0][1]


def mark_all_task_notices_read(db, actor, department):
    db.execute(INCOMING_NOTICES + 'INSERT OR IGNORE INTO workplace_notice_reads SELECT id,:actor FROM unread',
               dict(actor=actor, teams=team_scope(department), admin=department is None, event=None))


def task_creator(db, task_id):
    creator = db.execute("SELECT actor FROM workplace_events WHERE task_id=? AND action='create' ORDER BY id LIMIT 1",
                         (task_id,)).fetchone()
    return creator[0] if creator else ''


def can_comment(task, actor, department, creator, *, role=''):
    current, owner = task[4], task[8]
    if role and actor != owner and department is not None:
        return role == 'collaborator'
    return department is None or actor == creator or (accepts_team(department, current) and (not owner or owner == actor))


def save_event_files(db, event, attachments):
    files = validated_attachments(list(attachments), max_files=WORKPLACE_FILE_COUNT)
    for name, data in files:
        if name.lower().endswith(('.png', '.jpg', '.jpeg')):
            image_content((name, data), 'Ảnh báo cáo')
    db.executemany('INSERT INTO workplace_event_files(event_id,file_name,file_data) VALUES (?,?,?)',
                   [(event, name, attachment_store.put(db, data)) for name, data in files])


def comment_on_task(db, task_id, actor, department, fields, *, attachments=()):
    with db:
        db.execute('BEGIN IMMEDIATE')
        insert_task_comment(db, task_id, actor, department, fields, attachments=attachments)


def insert_task_comment(db, task_id, actor, department, fields, *, attachments):
    found = task_list(db, department, task_id, actor=actor)
    if not found:
        raise PermissionError
    task = found[0]
    creator = task_creator(db, task_id)
    if not can_comment(task, actor, department, creator, role=participant_role(db, task_id, actor)):
        raise PermissionError
    note = field(fields, 'note', 4000, required=True)
    current, progress, owner = task[4], task[7], task[8]
    event = task_event(db, task_id, 'comment', actor, primary_team(department), current, note, progress)
    save_event_files(db, event, attachments)
    notify_people(db, event, actor, (creator, owner, *secondary_users(db, task_id)))
    if not owner and (actor == creator or department is None):
        db.execute('INSERT INTO workplace_comment_recipients VALUES (?,?,?)', (event, '', current))


def can_edit_task(task, actor, department, creator):
    return task[6] in ACTIVE_TASK_STATES and (department is None or actor == creator)


def edit_task(db, task_id, actor, department, revision, fields):
    title = field(fields, 'title', 180, required=True)
    description = field(fields, 'description', 4000, required=True)
    try:
        due = date.fromisoformat(fields.get('due', '')).isoformat()
    except ValueError as error:
        raise ValueError('Chọn hạn xử lý hợp lệ.') from error
    with db:
        db.execute('BEGIN IMMEDIATE')
        found = task_list(db, department, task_id)
        if not found or not can_edit_task(found[0], actor, department, task_creator(db, task_id)):
            raise PermissionError
        _, old_title, old_description, _, current, old_due, _, progress, owner, version = found[0]
        if revision != version:
            raise ValueError('Công việc vừa thay đổi. Kiểm tra lại trước khi lưu.')
        changes = []
        if old_title != title:
            changes.append(f'Tiêu đề trước khi sửa: {old_title}')
        if old_description != description:
            changes.append(f'Nội dung trước khi sửa: {old_description}')
        if old_due != due:
            if task_checkpoints.is_regular(db, task_id):
                validate_new_due(due)
            changes.append(f'Hạn xử lý trước khi sửa: {old_due} → {due}')
        previous, received = response_info(db, task_id)
        response = fields.get('response_due', previous)
        if received is not None and response != previous:
            raise ValueError('Đã tiếp nhận lần đầu. Giữ nguyên hạn phản hồi để đối chiếu.')
        if received is None:
            if previous and not response and task_checkpoints.is_regular(db, task_id):
                raise ValueError('Giữ hạn phản hồi đã đặt hoặc chọn một hạn phản hồi khác.')
            response = response_deadline(response, due, previous)
        if previous != response:
            changes.append(f'Hạn phản hồi lần đầu · {previous or "Chưa đặt"} → {response or "Bỏ hạn"}')
            if response:
                db.execute("""INSERT INTO workplace_response_deadlines(task_id,response_due) VALUES (?,?)
                              ON CONFLICT(task_id) DO UPDATE SET response_due=excluded.response_due""", (task_id,response))
            else:
                db.execute('DELETE FROM workplace_response_deadlines WHERE task_id=?', (task_id,))
        if not changes:
            return
        db.execute('UPDATE workplace_tasks SET title=?,description=?,due=?,revision=revision+1 WHERE id=?',
                   (title, description, due, task_id))
        event = db.execute("""
            INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress)
            VALUES (?,'edit',?,?,?,?,?)
        """, (task_id, actor, primary_team(department), current, '\n'.join(changes), progress)).lastrowid
        notify_people(db, event, actor, (owner, *secondary_users(db, task_id)))
        if not owner:
            db.execute('INSERT INTO workplace_comment_recipients VALUES (?,?,?)', (event, '', current))


def can_manage_participants(task, actor, department, creator, direct_scope):
    return bool(direct_scope and task[8] and can_edit_task(task, actor, department, creator))


def update_participants(db, task, actor, department, creator, fields, direct_scope):
    identity, _, _, _, current, _, _, progress, owner, _ = task
    if not can_manage_participants(task, actor, department, creator, direct_scope):
        raise PermissionError
    current_roles = {username: role for username, _, role, _, _ in task_participants(db, identity)}
    selected = selected_participants(db, fields, direct_scope, owner, actor, creator)
    if direct_scope != '*':
        eligible = {username for username, _, _ in department_recipients(db, direct_scope)}
        selected.update({username: role for username, role in current_roles.items() if username not in eligible})
    if len(selected) > MAX_PARTICIPANTS:
        raise ValueError(f'Chọn tối đa {MAX_PARTICIPANTS} người phối hợp và theo dõi.')
    changed = {username: role for username, role in selected.items() if current_roles.get(username) != role}
    removed = current_roles.keys() - selected.keys()
    if not (changed or removed):
        return
    db.executemany('DELETE FROM workplace_task_participants WHERE task_id=? AND username=?',
                   [(identity, username) for username in removed])
    db.executemany("""
        INSERT INTO workplace_task_participants(task_id,username,role) VALUES (?,?,?)
        ON CONFLICT(task_id,username) DO UPDATE SET role=excluded.role,acknowledged=0,progress=0
    """, [(identity, username, role) for username, role in changed.items()])
    notes = [f'Bỏ {PARTICIPANT_ROLES[current_roles[username]].casefold()}: {username}' for username in sorted(removed)]
    notes.extend(f'{PARTICIPANT_ROLES[role]}: {username}' for username, role in sorted(changed.items()))
    db.execute('UPDATE workplace_tasks SET revision=revision+1 WHERE id=?', (identity,))
    event = task_event(db, identity, 'edit', actor, primary_team(department), current,
                       'Cập nhật người tham gia\n' + '\n'.join(notes), progress)
    notify_people(db, event, actor, (owner, *changed))


def update_collaboration(db, task, actor, department, creator, action, fields, attachments, role):
    identity, _, _, _, current, _, status, progress, owner, _ = task
    if role != 'collaborator' or status not in ACTIVE_TASK_STATES:
        raise PermissionError
    acknowledged = db.execute(
        'SELECT acknowledged FROM workplace_task_participants WHERE task_id=? AND username=?', (identity, actor)
    ).fetchone()[0]
    if action == 'collaborator_receive':
        if attachments or acknowledged:
            raise ValueError('Chỉ được xác nhận phối hợp một lần.')
        db.execute('UPDATE workplace_task_participants SET acknowledged=1 WHERE task_id=? AND username=?', (identity, actor))
        note = 'Xác nhận phối hợp'
        recipients = (creator, owner)
    else:
        if not acknowledged:
            raise ValueError('Xác nhận phối hợp trước khi báo cáo phần việc.')
        value = fields.get('progress', '')
        if value not in {str(number) for number in range(101)}:
            raise ValueError('Tiến độ phần việc phải từ 0 đến 100%.')
        report = field(fields, 'note', 4000, required=True)
        db.execute('UPDATE workplace_task_participants SET progress=? WHERE task_id=? AND username=?',
                   (int(value), identity, actor))
        note = f'Báo cáo phần việc phối hợp · {value}%\n{report}'
        recipients = (creator, owner, *secondary_users(db, identity))
    db.execute('UPDATE workplace_tasks SET revision=revision+1 WHERE id=?', (identity,))
    event = task_event(db, identity, 'comment', actor, primary_team(department), current, note, progress)
    save_event_files(db, event, attachments)
    notify_people(db, event, actor, recipients)


def can_move(task, actor, department, *, role=''):
    _, _, _, _, current, _, status, _, owner, _ = task
    if status not in ACTIVE_TASK_STATES or (role and actor != owner and department is not None):
        return False
    if status == 'waiting' and owner:
        return actor == owner and accepts_team(department, current)
    return department is None or (accepts_team(department, current) and (not owner or owner == actor))


def can_complete(task, actor, department, creator, *, role=''):
    return task[6] in ACTIVE_TASK_STATES and (
        department is None or actor == creator or can_move(task, actor, department, role=role)
    )



def quality_incident_task(db, identity):
    row = db.execute('SELECT requires_completion_report FROM workplace_tasks WHERE id=?', (identity,)).fetchone()
    return bool(row and row[0])


def move_task(db, task_id, actor, department, revision, fields, *, direct_scope='', attachments=(), access_for_task=None):
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        found = task_list(db, department, task_id, actor=actor)
        if not found:
            raise PermissionError('Bạn không có quyền cập nhật công việc này.')
        task = found[0]
        _, _, _, _, current, _, status, progress, owner, version = task
        managed = quality_incident_task(db, task_id)
        if managed and (action in ('assign', 'forward', 'set_participants') or
                        (action in ('receive', 'update', 'close', 'complete') and actor != owner)):
            raise PermissionError('Công việc hồ sơ chất lượng do người được giao xử lý và báo cáo.')
        role = participant_role(db, task_id, actor)
        creator = task_creator(db, task_id)
        if action == 'set_participants':
            permitted = can_manage_participants(task, actor, department, creator, direct_scope)
        elif action in ('collaborator_receive', 'collaborator_update'):
            permitted = role == 'collaborator' and status in ACTIVE_TASK_STATES
        elif action in ('complete', 'close'):
            permitted = can_complete(task, actor, department, creator, role=role)
        else:
            permitted = (action == 'assign' and not role) or can_move(task, actor, department, role=role)
        if not permitted:
            raise PermissionError('Bạn không có quyền cập nhật công việc này.')
        if revision != version:
            raise ValueError('Công việc vừa thay đổi. Kiểm tra lại trước khi tiếp tục.')
        if action == 'set_participants':
            if attachments:
                raise ValueError('Bỏ tệp đính kèm trước khi cập nhật người tham gia.')
            update_participants(db, task, actor, department, creator, fields, direct_scope)
            return
        if action in ('collaborator_receive', 'collaborator_update'):
            update_collaboration(db, task, actor, department, creator, action, fields, attachments, role)
            return
        target = current
        note = field(fields, 'note', 4000, required=action in ('forward', 'update'))
        if action == 'close' and not note:
            raise ValueError('Nhập lý do kết thúc công việc.')
        if managed and action == 'complete' and not note and not db.execute(
                """SELECT 1 FROM workplace_events WHERE task_id=? AND action='update' AND actor=? AND note<>''
                   LIMIT 1""", (task_id, actor)).fetchone():
            raise ValueError('Nhập báo cáo kết quả trước khi hoàn thành công việc.')
        if attachments and action not in ('update', 'complete'):
            raise ValueError('Chỉ đính kèm tệp khi gửi báo cáo tiến độ hoặc kết quả hoàn thành.')
        if (status == 'waiting' or (status == 'working' and owner == actor)) and action == 'assign' and direct_scope in ('*', current):
            owner = select_assignee(db, current, fields.get('assignee', ''), direct_scope)
            if not owner:
                raise ValueError('Chọn nhân viên phụ trách.')
            if owner == task[8]:
                raise ValueError('Người này đang phụ trách công việc.')
            status = 'waiting'
            note = f'Chỉ định người nhận: {owner}'
        elif action == 'assign':
            raise PermissionError
        elif status == 'waiting' and action == 'receive':
            status, owner = 'working', actor
        elif status == 'working' and action == 'forward':
            target = department_input(fields)
            if target == current:
                raise ValueError('Chọn một phòng ban khác để chuyển tiếp.')
            status, owner = 'waiting', select_assignee(db, target, fields.get('assignee', ''), direct_scope)
        elif action == 'complete':
            status, progress = 'complete', 100
            owner = owner or actor
        elif action == 'close':
            status = 'complete'
        elif status == 'working' and action == 'update':
            value = fields.get('progress', '')
            if value not in {str(number) for number in range(100)}:
                raise ValueError('Tiến độ đang xử lý phải từ 0 đến 99%.')
            progress = int(value)
        else:
            raise ValueError('Thao tác chưa phù hợp với trạng thái công việc.')
        if access_for_task:
            access = access_for_task()
            if access:
                access.validate(action, target, owner)
        db.execute("""
            UPDATE workplace_tasks SET department=?,status=?,progress=?,owner=?,revision=revision+1,
                closed_without_completion=? WHERE id=?
        """, (target, status, progress, owner, int(action == 'close'), task_id))
        event = task_event(db, task_id, action, actor, current, target, note, progress)
        if action in ('receive', 'update') and task_checkpoints.is_regular(db, task_id):
            task_checkpoints.record(db, task_id, fields, event)
        save_event_files(db, event, attachments)
        if owner:
            db.execute('DELETE FROM workplace_task_participants WHERE task_id=? AND username=?', (task_id, owner))
        recipients = secondary_users(db, task_id)
        if action in ('complete', 'close'):
            recipients.extend((creator, owner))
            if managed:
                assigned_qa = db.execute("""
                    SELECT incident.owner FROM quality_incident_children child
                    JOIN quality_incidents incident ON incident.id=child.incident_id
                    WHERE child.task_id=?
                """, (task_id,)).fetchone()
                if assigned_qa:
                    recipients.append(assigned_qa[0])
        notify_people(db, event, actor, recipients)
