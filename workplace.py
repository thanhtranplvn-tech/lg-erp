from datetime import date

from auth import DEPARTMENTS, has_department_membership, user_departments
from avatars import image_content
from records import MAX_FILE, field, validated_attachment


TASK_STATES = {'waiting': 'Chờ tiếp nhận', 'working': 'Đang xử lý', 'complete': 'Hoàn tất'}
EVENTS = {'create': 'Giao việc', 'receive': 'Tiếp nhận', 'update': 'Cập nhật tiến độ', 'forward': 'Chuyển tiếp', 'assign': 'Phân công',
          'complete': 'Hoàn tất', 'edit': 'Chỉnh sửa công việc'}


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
    """)


def department_input(fields):
    department = fields.get('department', '')
    if department not in DEPARTMENTS:
        raise ValueError('Chọn phòng ban tiếp nhận.')
    return department


def direct_recipients(db, scope='*'):
    return db.execute("""
        SELECT username, full_name, department FROM users
        WHERE active=1 AND role='member'
          AND (modules IS NULL OR instr(',' || modules || ',', ',tasks,') > 0)
          AND (? = '*' OR department = ?)
        ORDER BY department, full_name, username
    """, (scope, scope)).fetchall()


def department_recipients(db, scope='*'):
    result = []
    for person in db.execute("""
        SELECT username,role,modules,full_name,department,position FROM users
        WHERE active=1 AND role='member' ORDER BY full_name,username
    """):
        if person[2] is not None and 'tasks' not in person[2].split(',') and not has_department_membership(person[2]):
            continue
        result.extend((person[0], person[3], team) for team in user_departments(person) if scope in ('*', team))
    return result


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


def create_task(db, actor, department, fields, *, direct_scope='', attachment=None):
    sender = department or 'management'
    title = field(fields, 'title', 180, required=True)
    filename, data = validated_attachment(attachment)
    description = field(fields, 'description', 4000, required=not filename) or 'Xem yêu cầu chi tiết trong tài liệu đính kèm.'
    try:
        due = date.fromisoformat(fields.get('due', '')).isoformat()
    except ValueError as error:
        raise ValueError('Chọn hạn xử lý hợp lệ.') from error
    with db:
        db.execute('BEGIN IMMEDIATE')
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
        else:
            target = department_input(fields)
            owner = select_assignee(db, target, fields.get('assignee', ''), direct_scope)
        task_id = db.execute("""
            INSERT INTO workplace_tasks(title,description,origin,department,due,owner) VALUES (?,?,?,?,?,?)
        """, (title, description, sender, target, due, owner)).lastrowid
        db.execute("""
            INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress) VALUES (?,?,?,?,?,?,0)
        """, (task_id, 'create', actor, sender, target, f'Chỉ định người nhận: {owner}' if owner else ''))
        if filename:
            db.execute('INSERT INTO workplace_task_files VALUES (?,?,?)', (task_id, filename, data))
        return task_id


def task_list(db, department, task_id=None, *, assignee=None, creator=None):
    return db.execute("""
        SELECT id,title,description,origin,department,due,status,progress,owner,revision
        FROM workplace_tasks AS tasks
        WHERE NOT EXISTS (SELECT 1 FROM workplace_removed_tasks WHERE task_id=tasks.id)
          AND (:task IS NULL OR tasks.id = :task) AND
          (:admin OR instr(:teams,',' || tasks.department || ',')>0 OR EXISTS (
              SELECT 1 FROM workplace_events
              WHERE task_id = tasks.id AND action NOT IN ('comment','edit')
              AND (instr(:teams,',' || origin || ',')>0 OR instr(:teams,',' || destination || ',')>0)
          )) AND (:assignee IS NULL OR tasks.owner = :assignee OR (
              tasks.owner = '' AND tasks.status = 'waiting' AND instr(:teams,',' || tasks.department || ',')>0
          ))
          AND (:creator IS NULL OR EXISTS (
              SELECT 1 FROM workplace_events WHERE task_id=tasks.id AND action='create' AND actor=:creator
          ))
        ORDER BY tasks.status = 'complete', tasks.due, tasks.id DESC
    """, dict(task=task_id, admin=department is None, teams=team_scope(department), assignee=assignee, creator=creator)).fetchall()


INCOMING_NOTICES = """
    WITH candidates AS (
        SELECT e.id,t.id AS task_id,t.title,e.actor,t.due
        FROM workplace_tasks t JOIN workplace_events e ON e.id=(
            SELECT max(i.id) FROM workplace_events i
            WHERE i.task_id=t.id AND i.destination=t.department
              AND i.action IN ('create','forward','assign','clarify','reply','return','approve','reject','revise',
                               'submit_final','approve_final','return_final','attach_result')
        )
        WHERE t.status<>'complete' AND (
            (t.owner=:actor AND (:admin OR instr(:teams,',' || t.department || ',')>0))
            OR (t.owner='' AND instr(:teams,',' || t.department || ',')>0)
        )
        UNION ALL
        SELECT e.id,t.id,CASE e.action WHEN 'edit' THEN 'Đã sửa công việc · ' ELSE 'Trao đổi · ' END || t.title,e.actor,t.due
        FROM workplace_events e JOIN workplace_tasks t ON t.id=e.task_id
        WHERE e.action IN ('comment','edit') AND EXISTS (
          SELECT 1 FROM workplace_comment_recipients c WHERE c.event_id=e.id
          AND (c.username=:actor OR (c.username='' AND c.department=t.department AND instr(:teams,',' || t.department || ',')>0
                                     AND (t.owner='' OR t.owner=:actor)))
        ) AND (:admin OR instr(:teams,',' || t.department || ',')>0 OR EXISTS (
          SELECT 1 FROM workplace_events prior WHERE prior.task_id=t.id AND prior.action NOT IN ('comment','edit')
          AND (instr(:teams,',' || prior.origin || ',')>0 OR instr(:teams,',' || prior.destination || ',')>0)
        ))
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


def can_comment(task, actor, department, creator):
    current, owner = task[4], task[8]
    return department is None or actor == creator or (accepts_team(department, current) and (not owner or owner == actor))


def save_event_files(db, event, attachments):
    files = [validated_attachment(file) for file in attachments]
    if len(files) > 4 or sum(len(data) for _, data in files) > MAX_FILE:
        raise ValueError('Mỗi lượt chỉ gửi tối đa 4 tệp, tổng dung lượng không quá 4 MB.')
    for name, data in files:
        if name.lower().endswith(('.png', '.jpg', '.jpeg')):
            image_content((name, data), 'Ảnh báo cáo', max_size=MAX_FILE)
    db.executemany('INSERT INTO workplace_event_files(event_id,file_name,file_data) VALUES (?,?,?)',
                   [(event, name, data) for name, data in files])


def comment_on_task(db, task_id, actor, department, fields, *, attachments=()):
    with db:
        db.execute('BEGIN IMMEDIATE')
        found = task_list(db, department, task_id)
        if not found:
            raise PermissionError
        task = found[0]
        creator = task_creator(db, task_id)
        if not can_comment(task, actor, department, creator):
            raise PermissionError
        note = field(fields, 'note', 4000, required=True)
        current, progress, owner = task[4], task[7], task[8]
        event = db.execute("""
            INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress)
            VALUES (?,'comment',?,?,?,?,?)
        """, (task_id, actor, primary_team(department), current, note, progress)).lastrowid
        save_event_files(db, event, attachments)
        recipients = {(person, '') for person in (creator, owner) if person and person != actor}
        if not owner and (actor == creator or department is None):
            recipients.add(('', current))
        db.executemany('INSERT INTO workplace_comment_recipients VALUES (?,?,?)',
                       [(event, person, team) for person, team in recipients])


def can_edit_task(task, actor, department, creator):
    return task[6] != 'complete' and (department is None or actor == creator)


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
            changes.append(f'Hạn xử lý trước khi sửa: {old_due}')
        if not changes:
            return
        db.execute('UPDATE workplace_tasks SET title=?,description=?,due=?,revision=revision+1 WHERE id=?',
                   (title, description, due, task_id))
        event = db.execute("""
            INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress)
            VALUES (?,'edit',?,?,?,?,?)
        """, (task_id, actor, primary_team(department), current, '\n'.join(changes), progress)).lastrowid
        if owner != actor:
            db.execute('INSERT INTO workplace_comment_recipients VALUES (?,?,?)',
                       (event, owner, '' if owner else current))

def can_move(task, actor, department):
    _, _, _, _, current, _, status, _, owner, _ = task
    if status == 'waiting' and owner:
        return actor == owner and accepts_team(department, current)
    return status != 'complete' and (department is None or (accepts_team(department, current) and (not owner or owner == actor)))


def can_complete(task, actor, department, creator):
    return can_move(task, actor, department) or (task[6] == 'working' and actor == creator)


def move_task(db, task_id, actor, department, revision, fields, *, direct_scope='', attachments=()):
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        found = task_list(db, department, task_id)
        if not found:
            raise PermissionError('Bạn không có quyền cập nhật công việc này.')
        task = found[0]
        permitted = (can_complete(task, actor, department, task_creator(db, task_id)) if action == 'complete'
                     else action == 'assign' or can_move(task, actor, department))
        if not permitted:
            raise PermissionError('Bạn không có quyền cập nhật công việc này.')
        _, _, _, _, current, _, status, progress, owner, version = task
        if revision != version:
            raise ValueError('Công việc vừa thay đổi. Kiểm tra lại trước khi tiếp tục.')
        target = current
        note = field(fields, 'note', 4000, required=action in ('forward', 'update', 'complete'))
        if attachments and action not in ('update', 'complete'):
            raise ValueError('Chỉ đính kèm tệp khi gửi báo cáo tiến độ hoặc kết quả hoàn thành.')
        if status == 'waiting' and action == 'assign' and direct_scope in ('*', current):
            owner = select_assignee(db, current, fields.get('assignee', ''), direct_scope)
            if not owner:
                raise ValueError('Chọn nhân viên phụ trách.')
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
        elif status == 'working' and action == 'update':
            value = fields.get('progress', '')
            if value not in {str(number) for number in range(100)}:
                raise ValueError('Tiến độ đang xử lý phải từ 0 đến 99%.')
            progress = int(value)
        else:
            raise ValueError('Thao tác chưa phù hợp với trạng thái công việc.')
        db.execute("""
            UPDATE workplace_tasks SET department=?,status=?,progress=?,owner=?,revision=revision+1 WHERE id=?
        """, (target, status, progress, owner, task_id))
        event = db.execute("""
            INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress) VALUES (?,?,?,?,?,?,?)
        """, (task_id, action, actor, current, target, note, progress)).lastrowid
        save_event_files(db, event, attachments)
