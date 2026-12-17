from auth import DEPARTMENTS, has_department_membership, is_ceo, user_departments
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
SALES_TARGETS = {'team-sales': 'Phản hồi kế hoạch · Kinh doanh',
                 'milestone-sales_confirm': ROADMAP['sales_confirm'][0]}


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
        CREATE INDEX IF NOT EXISTS production_collaboration_owner
            ON production_collaborators(username,target,status);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'from_crm' not in {row[1] for row in db.execute('PRAGMA table_info(production_collaborators)')}:
            # Existing assignments were all explicit. Only fill gaps on open plans.
            db.execute('ALTER TABLE production_collaborators ADD COLUMN from_crm INTEGER NOT NULL DEFAULT 0')
            sync_sales(db)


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


def assign(db, key, assignee, actor, revision, *, from_crm=False):
    username, _, modules, name, *_ = assignee
    db.execute("""INSERT INTO production_collaborators
                     (plan_id,version,target,username,assigned_by,revision,from_crm)
                  VALUES (?,?,?,?,?,?,?)
                  ON CONFLICT(plan_id,version,target) DO UPDATE SET
                     username=excluded.username, assigned_by=excluded.assigned_by,
                     status='assigned', note='', revision=excluded.revision, from_crm=excluded.from_crm""",
               (*key, username, actor, revision + 1, from_crm))
    note = ('Tự giao theo CRM cho ' if from_crm else 'Giao cho ') + (name or username)
    db.execute("""INSERT INTO production_collaboration_events(plan_id,version,target,status,actor,note,recipient)
                  VALUES (?,?,?,'assigned',?,?,?)""", (*key, actor, note, username))
    if key[2] != 'team-sales':
        return
    # A collaborator without sales response rights cannot take the department's official task.
    can_reply = 'sales' in user_departments(assignee) and (
        modules is None or 'tasks' in modules.split(',') or has_department_membership(modules))
    task = db.execute("""SELECT task_id FROM production_coordination WHERE plan_id=? AND version=?
                         AND department='sales' AND result='waiting'""", key[:2]).fetchone()
    if task:
        db.execute("""UPDATE workplace_tasks SET owner=?, revision=revision+?
                      WHERE id=? AND status='waiting'""", (username if can_reply else '', int(revision > 0), task[0]))
        if can_reply:
            # The targeted collaboration alert replaces the generic department notice.
            db.execute("""INSERT OR IGNORE INTO workplace_notice_reads(event_id,username)
                          SELECT id,? FROM workplace_events WHERE task_id=? AND action='create'""", (username, task[0]))


def sync_sales(db, *, plan_id=None, customer_id=None, actor=None):
    """Run inside publication, upgrade or customer handover, never on page views."""
    plans = db.execute("""
        SELECT p.id,v.number,c.owner,t.result,coalesce(m.state,'pending'),
               (SELECT e.actor FROM production_plan_events e JOIN users u ON u.username=e.actor
                WHERE e.plan_id=p.id AND e.version=v.number
                AND e.action='publish' ORDER BY e.id DESC LIMIT 1)
        FROM production_plans p
        JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        JOIN customers c ON c.id=v.customer_id
        JOIN production_coordination t ON t.plan_id=p.id AND t.version=v.number AND t.department='sales'
        LEFT JOIN production_roadmap m ON m.plan_id=p.id AND m.milestone='sales_confirm'
        WHERE (:plan IS NULL OR p.id=:plan) AND (:customer IS NULL OR c.id=:customer)
          AND c.owner IS NOT NULL AND c.owner<>''
          AND NOT EXISTS (SELECT 1 FROM production_roadmap d WHERE d.plan_id=p.id
                          AND d.milestone='delivery' AND d.state='done')
    """, dict(plan=plan_id, customer=customer_id))
    for identity, version, owner, response, milestone, publisher in plans:
        person = active_user(db, owner)
        if not person or 'sales' not in user_departments(person) or not (actor or publisher):
            continue
        for target, pending in (('team-sales', response == 'waiting'), ('milestone-sales_confirm', milestone == 'pending')):
            if not pending:
                continue
            key = (identity, version, target)
            current = rows(db, """SELECT * FROM production_collaborators
                                  WHERE (plan_id,version,target)=(?,?,?)""", key).fetchone()
            if current and (current['username'] == owner or not current['from_crm'] or current['status'] != 'assigned'):
                continue
            assign(db, key, person, actor or publisher, current['revision'] if current else 0, from_crm=True)


def sales_followups(db, user):
    """Keep the assigned steps visible after the employee reads the notification."""
    for identity, version, target, product, shared, due in db.execute("""
        SELECT a.plan_id,a.version,a.target,v.product,v.company_view,
               CASE WHEN a.target='team-sales' THEN v.response_due ELSE m.expected_end END
        FROM production_collaborators a
        JOIN production_plans p ON p.id=a.plan_id AND p.published_version=a.version
        JOIN production_plan_versions v ON v.plan_id=a.plan_id AND v.number=a.version
        JOIN production_coordination c ON c.plan_id=a.plan_id AND c.version=a.version AND c.department='sales'
        LEFT JOIN production_roadmap m ON m.plan_id=a.plan_id AND m.milestone='sales_confirm'
        WHERE a.username=? AND a.status<>'complete' AND (
            (a.target='team-sales' AND c.result<>'ready') OR
            (a.target='milestone-sales_confirm' AND coalesce(m.state,'pending') NOT IN ('done','skip')))
    """, (user[0],)):
        if eligible(user, shared):
            yield (f'/production-plans/{identity}?version={version}#{target}', product,
                   'Phối hợp · ' + SALES_TARGETS[target], due or '')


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
            assign(db, key, assignee, actor[0], revision)
            return version, target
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
