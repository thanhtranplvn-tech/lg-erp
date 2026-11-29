import re
import sqlite3
from datetime import date

from records import field


TEAMS = {
    'planning': 'Xác nhận nguyên liệu, bao bì và ngày sẵn sàng cấp phát.',
    'qa': 'Xác nhận hồ sơ lô, nhãn và điều kiện chất lượng trước sản xuất.',
    'qc': 'Xác nhận lịch lấy mẫu và thời gian trả kết quả kiểm nghiệm.',
    'maintenance': 'Xác nhận tình trạng thiết bị, dây chuyền và lịch bảo trì.',
    'sales': 'Kiểm tra lịch và phản hồi nếu ảnh hưởng ngày giao đã cam kết.',
}
STATES = {'draft': 'Bản nháp', 'review': 'Chờ Ban Tổng giám đốc duyệt', 'returned': 'Yêu cầu chỉnh sửa',
          'approved': 'Đã duyệt, chờ phát hành', 'published': 'Đã phát hành'}
RESULTS = {'waiting': 'Chờ phản hồi', 'ready': 'Sẵn sàng', 'blocked': 'Có vướng mắc'}
ACTIONS = {'create': 'Lập kế hoạch', 'save': 'Lưu chỉnh sửa', 'submit': 'Trình duyệt',
           'return': 'Trả lại', 'approve': 'Duyệt kế hoạch', 'publish': 'Phát hành',
           'revise': 'Lập phiên bản mới'}


def initialize_plans(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS production_plans (
            id INTEGER PRIMARY KEY, author TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
            version INTEGER NOT NULL DEFAULT 1, published_version INTEGER
        );
        CREATE TABLE IF NOT EXISTS production_plan_versions (
            plan_id INTEGER NOT NULL REFERENCES production_plans(id), number INTEGER NOT NULL,
            source TEXT NOT NULL, product TEXT NOT NULL, quantity INTEGER NOT NULL, unit TEXT NOT NULL,
            lot TEXT NOT NULL, line TEXT NOT NULL, start TEXT NOT NULL, finish TEXT NOT NULL,
            delivery TEXT NOT NULL, response_due TEXT NOT NULL, note TEXT NOT NULL, PRIMARY KEY(plan_id,number)
        );
        CREATE TABLE IF NOT EXISTS production_plan_events (
            id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES production_plans(id),
            version INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS production_coordination (
            task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id),
            plan_id INTEGER NOT NULL, version INTEGER NOT NULL, department TEXT NOT NULL,
            result TEXT NOT NULL DEFAULT 'waiting', actor TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '', expected TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(plan_id,version) REFERENCES production_plan_versions(plan_id,number),
            UNIQUE(plan_id,version,department)
        );
    """)


def plan_role(user, allowed):
    if user[1] == 'admin':
        return 'admin'
    department = user[4]
    if department == 'production' and 'production' in allowed:
        return department
    if department == 'management' and 'reports' in allowed:
        return department
    if department in TEAMS and 'tasks' in allowed:
        return department
    return ''


def rows(db, query, args=()):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(query, args)


def get_plan(db, identity, *, published=False, version=None):
    return rows(db, """
        SELECT p.id,p.author,p.state,p.revision,p.version AS working_version,p.published_version,
               v.number AS version,v.source,v.product,v.quantity,v.unit,v.lot,v.line,v.start,v.finish,
               v.delivery,v.response_due,v.note
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
          AND v.number=coalesce(?,CASE WHEN ? THEN p.published_version ELSE p.version END)
        WHERE p.id=? AND (?=0 OR v.number<=p.published_version)
    """, (version, published, identity, published)).fetchone()


def source_options(db):
    orders = db.execute("""
        SELECT o.id,op.product,c.name FROM contract_orders o
        JOIN opportunities op ON op.id=o.opportunity_id JOIN customers c ON c.id=op.customer_id ORDER BY o.id DESC
    """)
    choices = {f'order:{identity}': f'Đơn gia công #{identity} · {product} · {customer}'
               for identity, product, customer in orders}
    choices.update({f'sku:{identity}': f'{sku} · {name}' for identity, sku, name in
                    db.execute('SELECT id,sku,name FROM own_skus ORDER BY sku')})
    return choices


def calendar_day(fields, key, label, *, optional=False):
    value = fields.get(key, '')
    if optional and not value:
        return ''
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError(f'{label} không hợp lệ.') from error


def plan_values(db, fields):
    source = fields.get('source', '')
    if source and source not in source_options(db):
        raise ValueError('Chọn đơn gia công hoặc mã sản phẩm hợp lệ.')
    quantity = fields.get('quantity', '')
    if not re.fullmatch(r'[1-9][0-9]{0,8}', quantity):
        raise ValueError('Số lượng phải là số nguyên dương, tối đa 999.999.999.')
    start = calendar_day(fields, 'start', 'Ngày bắt đầu')
    finish = calendar_day(fields, 'finish', 'Ngày kết thúc')
    delivery = calendar_day(fields, 'delivery', 'Ngày giao dự kiến')
    response_due = calendar_day(fields, 'response_due', 'Hạn xác nhận')
    if not response_due <= start <= finish <= delivery:
        raise ValueError('Kiểm tra thứ tự ngày: hạn xác nhận, bắt đầu, kết thúc và giao dự kiến.')
    return (
        source, field(fields, 'product', 150, required=True), int(quantity), field(fields, 'unit', 40, required=True),
        field(fields, 'lot', 100, required=True), field(fields, 'line', 100, required=True),
        start, finish, delivery, response_due, field(fields, 'note', 2000),
    )


def save_version(db, identity, version, values):
    db.execute("""
        INSERT INTO production_plan_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(plan_id,number) DO UPDATE SET source=excluded.source,product=excluded.product,
          quantity=excluded.quantity,unit=excluded.unit,lot=excluded.lot,line=excluded.line,start=excluded.start,
          finish=excluded.finish,delivery=excluded.delivery,response_due=excluded.response_due,note=excluded.note
    """, (identity, version, *values))


def plan_event(db, identity, version, action, actor, note=''):
    db.execute("""
        INSERT INTO production_plan_events(plan_id,version,action,actor,note) VALUES (?,?,?,?,?)
    """, (identity, version, action, actor, note))


def create_plan(db, actor, fields):
    with db:
        db.execute('BEGIN IMMEDIATE')
        values = plan_values(db, fields)
        identity = db.execute("INSERT INTO production_plans(author,state) VALUES (?,'draft')", (actor,)).lastrowid
        save_version(db, identity, 1, values)
        plan_event(db, identity, 1, 'create', actor)
    return identity


def plan_actions(state, role):
    if role in ('production', 'admin'):
        if state in ('draft', 'returned'):
            return ('save', 'submit')
        if state == 'approved':
            return ('publish',)
        if state == 'published':
            return ('revise',)
    if role in ('management', 'admin') and state == 'review':
        return ('approve', 'return')
    return ()


def workplace_event(db, task, action, actor, team, note, progress):
    db.execute("""
        INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress)
        VALUES (?,?,?,'production',?,?,?)
    """, (task, action, actor, team, note, progress))


def publish_plan(db, plan, actor):
    identity, version = plan['id'], plan['version']
    db.execute("""
        UPDATE workplace_tasks SET status='complete', progress=100, revision=revision+1
        WHERE status<>'complete' AND id IN (SELECT task_id FROM production_coordination WHERE plan_id=?)
    """, (identity,))
    for department, description in TEAMS.items():
        task = db.execute("""
            INSERT INTO workplace_tasks(title,description,origin,department,due)
            VALUES (?,?,'production',?,?)
        """, (f'KHSX-{identity:06d} · V{version} · {plan["product"]}', description, department,
              plan['response_due'])).lastrowid
        db.execute("""
            INSERT INTO production_coordination(task_id,plan_id,version,department) VALUES (?,?,?,?)
        """, (task, identity, version, department))
        workplace_event(db, task, 'create', actor, department, description, 0)


def update_plan(db, identity, actor, role, revision, fields):
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        plan = get_plan(db, identity)
        if not plan or action not in plan_actions(plan['state'], role):
            raise PermissionError
        if str(plan['revision']) != revision:
            raise ValueError('Kế hoạch vừa thay đổi. Tải lại trước khi tiếp tục.')
        state, version, published_version = plan['state'], plan['version'], plan['published_version']
        note = ''
        if action in ('save', 'revise'):
            if action == 'revise':
                version += 1
                note = field(fields, 'change_reason', 1000, required=True)
            save_version(db, identity, version, plan_values(db, fields))
            state = 'draft'
        elif action == 'submit':
            state = 'review'
        elif action == 'return':
            state, note = 'returned', field(fields, 'note', 1000, required=True)
        elif action == 'approve':
            state = 'approved'
        elif action == 'publish':
            publish_plan(db, plan, actor)
            state, published_version = 'published', version
        db.execute("""
            UPDATE production_plans SET state=?,version=?,published_version=?,revision=revision+1 WHERE id=?
        """, (state, version, published_version, identity))
        plan_event(db, identity, version, action, actor, note)


def coordination_rows(db, identity, version):
    return rows(db, """
        SELECT c.*,t.revision FROM production_coordination c JOIN workplace_tasks t ON t.id=c.task_id
        WHERE c.plan_id=? AND c.version=? ORDER BY c.task_id
    """, (identity, version))


def report_readiness(db, identity, actor, role, task, revision, fields):
    result = fields.get('result', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        plan = get_plan(db, identity, published=True)
        if not plan or role not in TEAMS:
            raise PermissionError
        row = next((item for item in coordination_rows(db, identity, plan['version'])
                    if str(item['task_id']) == str(task) and item['department'] == role), None)
        if not row:
            raise PermissionError
        if str(row['revision']) != revision:
            raise ValueError('Phòng ban vừa cập nhật phản hồi. Tải lại trước khi tiếp tục.')
        if result not in ('ready', 'blocked'):
            raise ValueError('Chọn Sẵn sàng hoặc Có vướng mắc.')
        note = field(fields, 'note', 2000, required=result == 'blocked')
        expected = calendar_day(fields, 'expected', 'Ngày dự kiến xử lý', optional=result == 'ready')
        status, progress = ('complete', 100) if result == 'ready' else ('working', 50)
        db.execute('UPDATE production_coordination SET result=?,actor=?,note=?,expected=? WHERE task_id=?',
                   (result, actor, note, expected, task))
        db.execute('UPDATE workplace_tasks SET status=?,progress=?,owner=?,revision=revision+1 WHERE id=?',
                   (status, progress, actor, task))
        workplace_event(db, task, 'complete' if result == 'ready' else 'update', actor, role,
                        ' · '.join(value for value in (RESULTS[result], note, expected) if value), progress)
