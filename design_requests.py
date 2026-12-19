import attachment_store
import re
import sqlite3
from datetime import date
from pathlib import PurePath

from auth import DEPARTMENTS
from production_plans import PLAN_EDITORS, get_plan, plan_role
from records import EXTENSIONS, MAX_FILE, field


DESIGN_URL = '/records/design/requests'
TYPES = {'internal': 'Thiết kế nội bộ', 'customer': 'Thiết kế cho khách hàng'}
CATEGORIES = {'packaging': 'Bao bì / nhãn', 'brand': 'Nhận diện thương hiệu',
              'print': 'Ấn phẩm in', 'digital': 'Thiết kế kỹ thuật số', 'event': 'Sự kiện', 'other': 'Hạng mục khác'}
PRIORITIES = {'normal': 'Bình thường', 'high': 'Ưu tiên cao', 'urgent': 'Gấp'}
STATES = {'waiting': 'Chờ tiếp nhận', 'doing': 'Đang thiết kế', 'review': 'Chờ duyệt',
          'changes': 'Cần chỉnh sửa', 'approved': 'Đã duyệt', 'handed': 'Đã bàn giao'}
ACTION_LABELS = {'create': 'Gửi yêu cầu', 'assign': 'Phân công', 'add_reviewer': 'Thêm người duyệt',
                 'remove_reviewer': 'Bỏ người duyệt', 'version': 'Gửi bản thiết kế', 'approve': 'Duyệt phiên bản',
                 'changes': 'Yêu cầu chỉnh sửa', 'comment': 'Góp ý', 'hand': 'Bàn giao phiên bản',
                 'brief': 'Bổ sung thông số'}
TEXT_FIELDS = {'purpose': ('Mục đích sử dụng', 200), 'project': ('Dự án / chiến dịch', 200),
               'product': ('Sản phẩm', 200), 'channel': ('Kênh sử dụng', 120),
               'package_level': ('Cấp bao bì', 80), 'dimensions': ('Kích thước / file khuôn', 200),
               'label_copy': ('Nội dung nhãn', 1500), 'ra_ref': ('Mã hồ sơ RA', 120)}


def initialize_design(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS design_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, category TEXT NOT NULL,
            title TEXT NOT NULL, description TEXT NOT NULL, priority TEXT NOT NULL, due TEXT NOT NULL,
            requester TEXT NOT NULL REFERENCES users(username), department TEXT NOT NULL,
            customer_id INTEGER REFERENCES customers(id), plan_id INTEGER REFERENCES production_plans(id),
            sales TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '',
            purpose TEXT NOT NULL, project TEXT NOT NULL, product TEXT NOT NULL, channel TEXT NOT NULL,
            package_level TEXT NOT NULL, dimensions TEXT NOT NULL, label_copy TEXT NOT NULL, ra_ref TEXT NOT NULL,
            customer_due TEXT NOT NULL, print_due TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'waiting', version INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0,
            reference_name TEXT, reference_data BLOB
        );
        CREATE TABLE IF NOT EXISTS design_reviewers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER NOT NULL REFERENCES design_requests(id),
            username TEXT NOT NULL REFERENCES users(username), UNIQUE(request_id,username)
        );
        CREATE TABLE IF NOT EXISTS design_versions (
            request_id INTEGER NOT NULL REFERENCES design_requests(id), number INTEGER NOT NULL,
            author TEXT NOT NULL, filename TEXT NOT NULL, data BLOB NOT NULL, note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(request_id,number)
        );
        CREATE TABLE IF NOT EXISTS design_reviews (
            request_id INTEGER NOT NULL, version INTEGER NOT NULL, step INTEGER NOT NULL,
            reviewer TEXT NOT NULL, kind TEXT NOT NULL, decision TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(request_id,version,step),
            FOREIGN KEY(request_id,version) REFERENCES design_versions(request_id,number)
        );
        CREATE TABLE IF NOT EXISTS design_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER NOT NULL REFERENCES design_requests(id),
            version INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS design_history ON design_events(request_id,id);
        CREATE TABLE IF NOT EXISTS design_notice_reads (
            event_id INTEGER NOT NULL REFERENCES design_events(id), recipient TEXT NOT NULL REFERENCES users(username),
            PRIMARY KEY(event_id,recipient)
        );
    """)


def design_scope(user, allowed):
    return {
        'actor': user[0],
        'design': user[1] == 'admin' or 'design' in allowed,
        'ra': user[4] == 'ra' and 'ra' in allowed,
        'customer': 'crm' in allowed or (user[4] == 'sales' and 'sales' in allowed),
    }


def directory(db, department=''):
    return dict(db.execute("""
        SELECT username,COALESCE(NULLIF(full_name,''),username) FROM users
        WHERE active=1 AND (?='' OR department=?)
        ORDER BY 2,1
    """, (department, department)))


def design_rows(db, query, parameters=()):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(query, parameters)


BASE = """SELECT d.id,d.kind,d.category,d.title,d.description,d.priority,d.due,d.requester,d.department,
    d.customer_id,d.plan_id,d.sales,d.owner,d.purpose,d.project,d.product,d.channel,d.package_level,d.dimensions,
    d.label_copy,d.ra_ref,d.customer_due,d.print_due,d.state,d.version,d.revision,d.reference_name,
    c.name AS customer,
    COALESCE(NULLIF(o.full_name,''),o.username,'') AS owner_name,
    COALESCE(NULLIF(u.full_name,''),u.username,'') AS requester_name
    FROM design_requests d LEFT JOIN customers c ON c.id=d.customer_id
    LEFT JOIN users o ON o.username=d.owner LEFT JOIN users u ON u.username=d.requester
"""
VISIBLE = """(:design OR d.requester=:actor OR d.sales=:actor OR (:ra AND d.category='packaging')
    OR EXISTS(SELECT 1 FROM design_reviews r WHERE r.request_id=d.id AND r.reviewer=:actor))"""


def visible_designs(db, scope, identity=None):
    return design_rows(db, BASE + ' WHERE ' + VISIBLE + ' AND (:id IS NULL OR d.id=:id) ORDER BY d.id DESC',
                       dict(scope, id=identity))


def identifier(value, label):
    if not re.fullmatch(r'[1-9][0-9]{0,17}', value):
        raise ValueError(f'{label} không hợp lệ.')
    return int(value)


def design_date(fields, key, label, *, required=False):
    raw = fields.get(key, '').strip()
    if not raw and not required:
        return ''
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        raise ValueError(f'{label} không hợp lệ.') from None


def file_content(attachment):
    if not attachment:
        return None, None
    filename, data = attachment
    filename = PurePath(filename.replace('\\', '/')).name
    if (not data or len(data) > MAX_FILE or len(filename) > 160 or
            PurePath(filename).suffix.lower() not in EXTENSIONS | {'.ai', '.psd', '.cdr', '.svg', '.zip'}):
        raise ValueError('Chọn tệp thiết kế, ảnh hoặc tài liệu hợp lệ, tối đa 10 MB.')
    return filename, data


def log_event(db, identity, version, actor, action, note=''):
    db.execute('INSERT INTO design_events(request_id,version,actor,action,note) VALUES (?,?,?,?,?)',
               (identity, version, actor, action, note))


def create_design(db, user, allowed, scope, fields, attachment):
    kind, category, priority = (fields.get(key, '') for key in ('kind', 'category', 'priority'))
    if kind not in TYPES or category not in CATEGORIES or priority not in PRIORITIES:
        raise ValueError('Chọn loại yêu cầu, hạng mục và mức ưu tiên hợp lệ.')
    customer = plan = None
    sales, customer_due = '', ''
    if kind == 'customer':
        if not scope['customer']:
            raise PermissionError
        customer = identifier(fields.get('customer_id', ''), 'Mã khách hàng')
        if not db.execute('SELECT 1 FROM customers WHERE id=?', (customer,)).fetchone():
            raise ValueError('Chọn khách hàng trong CRM.')
        sales = fields.get('sales', '') or (user[0] if user[4] == 'sales' else '')
        if sales not in directory(db, 'sales'):
            raise ValueError('Chọn nhân viên Kinh doanh phụ trách lấy phản hồi.')
        customer_due = design_date(fields, 'customer_due', 'Ngày cần khách chốt')
        if fields.get('plan_id', ''):
            plan = identifier(fields['plan_id'], 'Mã kế hoạch')
            role = plan_role(user, allowed)
            linked = get_plan(db, plan, published=role not in (*PLAN_EDITORS, 'management')) if role else None
            if not linked or linked['customer_id'] != customer:
                raise ValueError('Chọn kế hoạch có thể xem và thuộc đúng khách hàng đã chọn.')
    values = [field(fields, 'title', 180, required=True), field(fields, 'description', 3000, required=True)]
    due = design_date(fields, 'due', 'Hạn cần', required=True)
    specs = [field(fields, key, limit) for key, (_, limit) in TEXT_FIELDS.items()]
    print_due = design_date(fields, 'print_due', 'Ngày bàn giao file in') if category == 'packaging' else ''
    filename, data = file_content(attachment)
    with db:
        identity = db.execute("""
            INSERT INTO design_requests(kind,category,title,description,priority,due,requester,department,
                customer_id,plan_id,sales,purpose,project,product,channel,package_level,dimensions,label_copy,ra_ref,
                customer_due,print_due,reference_name,reference_data)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (kind, category, *values, priority, due, user[0], user[4], customer, plan, sales,
              *specs, customer_due, print_due, filename, attachment_store.put(db, data))).lastrowid
        log_event(db, identity, 0, scope['actor'], 'create')
    return identity


def pending_review(db, request):
    return design_rows(db, """
        SELECT * FROM design_reviews WHERE request_id=? AND version=? AND decision='' ORDER BY step LIMIT 1
    """, (request['id'], request['version'])).fetchone()


def can_review(scope, step):
    return bool(step and (step['reviewer'] == scope['actor'] or step['kind'] == 'ra' and not step['reviewer'] and scope['ra']))


def assigned_reviewers(db, identity):
    return db.execute("""
        SELECT r.username,COALESCE(NULLIF(u.full_name,''),u.username),u.department,u.modules,u.role
        FROM design_reviewers r JOIN users u ON u.username=r.username
        WHERE r.request_id=? AND u.active=1 ORDER BY r.id
    """, (identity,)).fetchall()


def update_design(db, scope, identity, fields, attachment):
    actor, action = scope['actor'], fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        request = visible_designs(db, scope, identity).fetchone()
        if not request:
            raise PermissionError
        if str(request['revision']) != fields.get('revision'):
            raise ValueError('Hồ sơ đã được cập nhật. Kiểm tra lại trước khi thao tác.')
        state, version = request['state'], request['version']
        note = field(fields, 'note', 2000, required=action in ('comment', 'changes'))
        designer = scope['design']
        if action == 'comment' and state != 'handed':
            pass
        elif action == 'brief' and (designer or request['requester'] == actor) and state in ('waiting','doing','changes'):
            values = [field(fields, key, limit) for key, (_, limit) in TEXT_FIELDS.items()]
            print_due = design_date(fields, 'print_due', 'Ngày bàn giao file in')
            db.execute("""
                UPDATE design_requests SET purpose=?,project=?,product=?,channel=?,package_level=?,dimensions=?,
                label_copy=?,ra_ref=?,print_due=? WHERE id=?
            """, (*values, print_due, identity))
        elif action == 'assign' and designer and state in ('waiting', 'doing', 'changes'):
            owner = fields.get('owner', '')
            if owner not in directory(db, 'design') and owner != actor:
                raise ValueError('Chọn người phụ trách đang hoạt động.')
            db.execute('UPDATE design_requests SET owner=? WHERE id=?', (owner, identity))
            state = 'doing' if state == 'waiting' else state
            note = owner
        elif action in ('add_reviewer', 'remove_reviewer') and designer and state in ('waiting', 'doing', 'changes'):
            reviewer = fields.get('reviewer', '')
            if reviewer not in directory(db) or reviewer == request['owner']:
                raise ValueError('Chọn người duyệt đang hoạt động và khác người phụ trách thiết kế.')
            if action == 'add_reviewer':
                db.execute('INSERT OR IGNORE INTO design_reviewers(request_id,username) VALUES (?,?)', (identity, reviewer))
            else:
                db.execute('DELETE FROM design_reviewers WHERE request_id=? AND username=?', (identity, reviewer))
            note = reviewer
        elif action == 'version' and designer and state in ('doing', 'changes') and request['owner']:
            name, data = file_content(attachment)
            if not name:
                raise ValueError('Đính kèm tệp phiên bản thiết kế.')
            version += 1
            db.execute('INSERT INTO design_versions(request_id,number,author,filename,data,note) VALUES (?,?,?,?,?,?)',
                       (identity, version, actor, name, attachment_store.put(db, data), note))
            selected = assigned_reviewers(db, identity)
            steps = []
            if request['category'] == 'packaging':
                ra = next((username for username, _, team, modules, _ in selected
                           if team == 'ra' and (modules is None or 'ra' in modules.split(','))), '')
                steps.append((ra, 'ra'))
            final = request['sales'] if request['kind'] == 'customer' else request['requester']
            steps.extend((name, 'named') for name, *_ in selected if name not in {final, request['owner'], *(name for name, _ in steps)})
            steps.append((final, 'customer' if request['kind'] == 'customer' else 'internal'))
            db.executemany('INSERT INTO design_reviews(request_id,version,step,reviewer,kind) VALUES (?,?,?,?,?)',
                           [(identity, version, index, name, kind) for index, (name, kind) in enumerate(steps, 1)])
            state = 'review'
        elif action in ('approve', 'changes') and state == 'review':
            step = pending_review(db, request)
            if not can_review(scope, step):
                raise PermissionError
            if step['kind'] == 'customer' and action == 'approve' and not note:
                raise ValueError('Ghi nhận phản hồi hoặc xác nhận của khách hàng cho phiên bản này.')
            db.execute('UPDATE design_reviews SET decision=? WHERE request_id=? AND version=? AND step=?',
                       (action, identity, version, step['step']))
            state = 'changes' if action == 'changes' else 'review' if pending_review(db, request) else 'approved'
        elif action == 'hand' and designer and state == 'approved':
            state = 'handed'
        else:
            raise PermissionError
        db.execute('UPDATE design_requests SET state=?,version=?,revision=revision+1 WHERE id=?', (state, version, identity))
        log_event(db, identity, version, actor, action, note)


PENDING_NOTICE = """
    FROM design_requests d JOIN design_reviews r ON r.request_id=d.id AND r.version=d.version
    JOIN design_events e ON e.id=(SELECT max(id) FROM design_events
        WHERE request_id=d.id AND version=d.version AND action IN ('version','approve'))
    WHERE d.state='review' AND r.decision='' AND r.step=(
        SELECT min(step) FROM design_reviews WHERE request_id=d.id AND version=d.version AND decision=''
    ) AND (r.reviewer=:actor OR (:ra AND r.reviewer='' AND r.kind='ra'))
"""
UNREAD_NOTICE = PENDING_NOTICE + """
    AND NOT EXISTS(SELECT 1 FROM design_notice_reads n WHERE n.event_id=e.id AND n.recipient=:actor)
"""


def design_notice_summary(db, scope):
    return db.execute('SELECT count(*),coalesce(max(e.id),0) ' + UNREAD_NOTICE, scope).fetchone()


def read_design_notices(db, scope, event=None):
    params = dict(scope, event=event)
    with db:
        if event is not None:
            target = db.execute('SELECT d.id ' + PENDING_NOTICE + ' AND e.id=:event', params).fetchone()
            if not target:
                return None
        db.execute('INSERT OR IGNORE INTO design_notice_reads SELECT e.id,:actor '
                   + UNREAD_NOTICE + ' AND (:event IS NULL OR e.id=:event)', params)
    return target[0] if event is not None else None
