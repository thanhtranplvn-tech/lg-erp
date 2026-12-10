from auth import DEPARTMENTS, is_ceo, user_departments
from production_plans import PLAN_RELATED_DEPARTMENTS, PLAN_RELATED_MODULES, ROADMAP, TEAMS, get_plan, rows
from records import field


TARGETS = {f'team-{team}': DEPARTMENTS[team] for team in TEAMS} | {
    f'milestone-{key}': label for key, (label, _) in ROADMAP.items()
}
STATUSES = {'assigned': 'Đã giao', 'working': 'Đang theo dõi',
            'blocked': 'Có vướng mắc', 'complete': 'Đã hoàn tất'}
REPORT_STATES = ('working', 'blocked', 'complete')
NOTICE_LABELS = {
    'assign_collaborator': 'Được giao phối hợp',
    'collaboration_blocked': 'Phối hợp có vướng mắc',
    'collaboration_complete': 'Đã hoàn tất phối hợp',
}
ACCOUNT_FIELDS = 'username,role,modules,full_name,department,position'


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS production_collaborators (
            plan_id INTEGER NOT NULL, version INTEGER NOT NULL, target TEXT NOT NULL,
            username TEXT NOT NULL REFERENCES users(username), assigned_by TEXT NOT NULL REFERENCES users(username),
            status TEXT NOT NULL DEFAULT 'assigned', note TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL,
            PRIMARY KEY(plan_id,version,target),
            FOREIGN KEY(plan_id,version) REFERENCES production_plan_versions(plan_id,number)
        );
        CREATE TABLE IF NOT EXISTS production_collaboration_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL, version INTEGER NOT NULL, target TEXT NOT NULL,
            status TEXT NOT NULL, actor TEXT NOT NULL REFERENCES users(username), note TEXT NOT NULL,
            recipient TEXT NOT NULL DEFAULT '', seen INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(plan_id,version,target) REFERENCES production_collaborators(plan_id,version,target)
        );
        CREATE INDEX IF NOT EXISTS production_collaboration_history
            ON production_collaboration_events(plan_id,version,target,id DESC);
        CREATE INDEX IF NOT EXISTS production_collaboration_inbox
            ON production_collaboration_events(recipient,seen,id DESC);
    """)


def may_assign(user):
    return user[1] == 'admin' or is_ceo(user)


def active_user(db, username):
    return db.execute(f'SELECT {ACCOUNT_FIELDS} FROM users WHERE username=? AND active=1 AND locked=0',
                      (username,)).fetchone()


def eligible(user, company_view):
    modules = set((user[2] or '').split(','))
    return (company_view or user[1] == 'admin' or user[2] is None
            or bool(modules & {'quality', 'production_plan_view'})
            or bool(PLAN_RELATED_DEPARTMENTS.intersection(user_departments(user)) or PLAN_RELATED_MODULES & modules))


def eligible_people(db, plan):
    if plan['version'] != plan['published_version']:
        return []
    users = db.execute(f"""SELECT {ACCOUNT_FIELDS} FROM users WHERE active=1 AND locked=0
                           ORDER BY department,full_name,username""")
    return [(user[0], user[3] or user[0], user[4]) for user in users if eligible(user, plan['company_view'])]


def assignments(db, plan):
    key = (plan['id'], plan['version'])
    result = {
        row['target']: dict(row, history=[])
        for row in rows(db, """SELECT c.*,coalesce(nullif(u.full_name,''),u.username) AS name
                              FROM production_collaborators c JOIN users u ON u.username=c.username
                              WHERE c.plan_id=? AND c.version=?""", key)
    }
    if result:
        for target, status, actor, note, stamp in db.execute("""
            SELECT e.target,e.status,coalesce(nullif(u.full_name,''),u.username),e.note,e.created_at
            FROM production_collaboration_events e JOIN users u ON u.username=e.actor
            WHERE e.plan_id=? AND e.version=? ORDER BY e.id DESC
        """, key):
            result[target]['history'].append((status, actor, note, stamp))
    return result


def post_collaboration(db, identity, user, fields):
    action = fields.get('action', '')
    target = fields.get('target', '')
    assigning = action == 'assign_collaborator'
    if target not in TARGETS or action not in ('assign_collaborator', 'report_collaboration'):
        raise PermissionError
    with db:
        db.execute('BEGIN IMMEDIATE')
        actor = active_user(db, user[0])
        plan = get_plan(db, identity, published=True)
        if not actor or not plan:
            raise PermissionError
        permitted = may_assign(actor) if assigning else eligible(actor, plan['company_view'])
        if not permitted:
            raise PermissionError
        version = plan['version']
        if fields.get('version') != str(version):
            raise ValueError('Phiên bản kế hoạch đã thay đổi. Tải lại trước khi cập nhật.')
        if target.startswith('team-') and not db.execute("""SELECT 1 FROM production_coordination
                  WHERE plan_id=? AND version=? AND department=?""", (identity, version, target[5:])).fetchone():
            raise PermissionError
        key = (identity, version, target)
        current = rows(db, 'SELECT * FROM production_collaborators WHERE (plan_id,version,target)=(?,?,?)', key).fetchone()
        if not assigning and (not current or current['username'] != actor[0]):
            raise PermissionError
        revision = current['revision'] if current else 0
        if fields.get('revision') != str(revision):
            raise ValueError('Người phối hợp hoặc tiến độ vừa thay đổi. Tải lại để xem thông tin mới nhất.')
        if assigning:
            assignee = active_user(db, field(fields, 'assignee', 40))
            if not assignee or not eligible(assignee, plan['company_view']):
                raise ValueError('Chọn người đang hoạt động và có quyền theo dõi kế hoạch.')
            if current and current['username'] == assignee[0]:
                return version, target
            db.execute("""INSERT INTO production_collaborators(plan_id,version,target,username,assigned_by,revision)
                         VALUES (?,?,?,?,?,?)
                         ON CONFLICT(plan_id,version,target) DO UPDATE
                         SET username=excluded.username, assigned_by=excluded.assigned_by,
                             status='assigned', note='', revision=excluded.revision""",
                       (*key, assignee[0], actor[0], revision + 1))
            status, note, recipient = 'assigned', f'Giao cho {assignee[3] or assignee[0]}', assignee[0]
        else:
            status = fields.get('status', '')
            if status not in REPORT_STATES:
                raise ValueError('Chọn trạng thái phối hợp.')
            note = field(fields, 'note', 2000)
            if status == 'blocked' and not note:
                raise ValueError('Nhập nội dung vướng mắc cần xử lý.')
            if (status, note) == (current['status'], current['note']):
                return version, target
            db.execute("""UPDATE production_collaborators SET status=?, note=?, revision=revision+1
                          WHERE (plan_id,version,target)=(?,?,?)""", (status, note, *key))
            recipient = current['assigned_by'] if status in ('blocked', 'complete') else ''
        db.execute("""INSERT INTO production_collaboration_events(plan_id,version,target,status,actor,note,recipient)
                      VALUES (?,?,?,?,?,?,?)""", (*key, status, actor[0], note, recipient))
    return version, target


def notices(db, actor, event=None):
    user = active_user(db, actor)
    if not user:
        return []
    entries = db.execute("""
        SELECT e.id,e.plan_id,e.version,e.target,v.product,
            CASE e.status WHEN 'assigned' THEN 'assign_collaborator'
                          WHEN 'blocked' THEN 'collaboration_blocked'
                          WHEN 'complete' THEN 'collaboration_complete' END,
            v.company_view
        FROM production_collaboration_events e
        JOIN production_plans p ON p.id=e.plan_id AND p.published_version=e.version
        JOIN production_plan_versions v ON v.plan_id=e.plan_id AND v.number=e.version
        WHERE e.recipient=:actor AND e.actor<>:actor AND e.seen=0 AND (:event IS NULL OR e.id=:event)
          AND (e.status<>'assigned' OR NOT EXISTS (
              SELECT 1 FROM production_collaboration_events newer
              WHERE newer.plan_id=e.plan_id AND newer.version=e.version AND newer.target=e.target
                AND newer.status='assigned' AND newer.id>e.id
          ))
        ORDER BY e.id DESC
    """, dict(actor=actor, event=event))
    return [row[:-1] for row in entries if eligible(user, row[-1])]


def read_notices(db, actor, event=None):
    entries = notices(db, actor, event)
    if not entries:
        return None
    db.executemany('UPDATE production_collaboration_events SET seen=1 WHERE id=? AND recipient=?',
                   ((row[0], actor) for row in entries))
    return entries[0][1:4]
