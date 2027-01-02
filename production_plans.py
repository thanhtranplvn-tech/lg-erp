import attachment_store
import re
import sqlite3
import json
from collections import defaultdict
from datetime import date
from typing import NamedTuple

from auth import DEPARTMENTS, is_ceo, user_departments
from records import field, validated_attachment


TEAMS = {
    'planning': 'Xác nhận nguyên liệu, bao bì và ngày sẵn sàng cấp phát.',
    'qa': 'Xác nhận hồ sơ lô, nhãn và điều kiện chất lượng trước sản xuất.',
    'qc': 'Xác nhận lịch lấy mẫu và thời gian trả kết quả kiểm nghiệm.',
    'maintenance': 'Xác nhận tình trạng thiết bị, dây chuyền và lịch bảo trì.',
    'sales': 'Kiểm tra lịch và phản hồi nếu ảnh hưởng ngày giao đã cam kết.',
}
PLAN_EDITORS = ('production', 'planning_lead', 'admin')
PLAN_LEADS = (*PLAN_EDITORS, 'management')
PLAN_VIEW_MODULES = {
    'planning': {'purchasing', 'warehouse', 'delivery'}, 'qa': {'qa'}, 'qc': {'qc'},
    'maintenance': {'maintenance'}, 'sales': {'sales', 'crm', 'orders'}, 'finance-hr': {'finance'},
}
PLAN_RELATED_MODULES = set().union(*PLAN_VIEW_MODULES.values(), {'production', 'rnd', 'ra', 'design', 'reports'})
PLAN_RELATED_DEPARTMENTS = set(PLAN_VIEW_MODULES) | {'management', 'production', 'rnd', 'ra', 'design'}
REVIEWING_VERSION = "p.state IN ('review','approved')"
SHARED_VERSION = f"CASE WHEN {REVIEWING_VERSION} THEN p.version ELSE p.published_version END"


def plan_delegated_teams(user):
    return tuple(team for team in user_departments(user) if team != user[4]
                 and team in (*TEAMS, 'rnd', 'ra', 'design', 'production'))
DECLARATION = ('ra_submit', 'ra_follow', 'ra_result')
ROADMAP = {
    'research': ('Nghiên cứu R&D', 'rnd'), 'sample_material': ('Chuẩn bị nguyên liệu làm mẫu', 'planning'),
    'sales_confirm': ('Kinh doanh chốt thông tin', 'sales'), 'sample_ready': ('Hoàn tất mẫu', 'rnd'),
    'ra_confirm': ('RA chốt thông tin', 'ra'), 'sample_test': ('Gửi mẫu và kiểm nghiệm mẫu', 'qc'),
    'design_primary': ('Chốt file thiết kế bao bì cấp 1', 'design'),
    'design_secondary': ('Chốt file thiết kế bao bì cấp 2', 'design'),
    'ra_submit': ('Nộp công bố sản phẩm', 'ra'),
    'ra_follow': ('Theo dõi kết quả công bố', 'ra'),
    'ra_result': ('Cập nhật hồ sơ được chấp thuận', 'ra'),
    'raw_delivery': ('Giao nguyên liệu', 'planning'), 'primary_delivery': ('Giao bao bì cấp 1', 'planning'),
    'secondary_delivery': ('Giao bao bì cấp 2', 'planning'), 'manufacture': ('Sản xuất thành phẩm', 'production'),
    'finished_test': ('Kiểm nghiệm thành phẩm', 'qc'),
    'production_process': ('Quá trình sản xuất', 'production'),
    'release': ('Duyệt xuất xưởng', 'qa'), 'delivery': ('Giao thành phẩm', 'planning'),
}
ROADMAP_STATES = {'pending': 'Chưa thực hiện', 'doing': 'Đang thực hiện', 'done': 'Hoàn tất',
                  'blocked': 'Có vướng mắc', 'skip': 'Không áp dụng'}
PLAN_METADATA = {'contract_date': 'Ngày ký hợp đồng', 'classification': 'Phân loại',
                 'dosage': 'Dạng bào chế', 'packaging': 'Quy cách đóng gói'}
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
            delivery TEXT NOT NULL, response_due TEXT NOT NULL, note TEXT NOT NULL,
            customer_id INTEGER REFERENCES customers(id), PRIMARY KEY(plan_id,number)
        );
        CREATE TABLE IF NOT EXISTS production_plan_events (
            id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES production_plans(id),
            version INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS plan_event_history ON production_plan_events(plan_id,id);
        CREATE TABLE IF NOT EXISTS production_plan_notice_reads (
            event INTEGER NOT NULL REFERENCES production_plan_events(id), username TEXT NOT NULL,
            PRIMARY KEY(event,username)
        );
        CREATE TABLE IF NOT EXISTS production_coordination (
            task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id),
            plan_id INTEGER NOT NULL, version INTEGER NOT NULL, department TEXT NOT NULL,
            result TEXT NOT NULL DEFAULT 'waiting', actor TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '', expected TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(plan_id,version) REFERENCES production_plan_versions(plan_id,number),
            UNIQUE(plan_id,version,department)
        );
        CREATE TABLE IF NOT EXISTS production_roadmap (
            plan_id INTEGER NOT NULL REFERENCES production_plans(id), milestone TEXT NOT NULL,
            expected_start TEXT NOT NULL DEFAULT '', expected_end TEXT NOT NULL DEFAULT '',
            actual_start TEXT NOT NULL DEFAULT '', actual_end TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '',
            actor TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            revision INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(plan_id,milestone)
        );
        CREATE TABLE IF NOT EXISTS production_ra_files (
            id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL, milestone TEXT NOT NULL,
            name TEXT NOT NULL, data BLOB NOT NULL, actor TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(plan_id,milestone) REFERENCES production_roadmap(plan_id,milestone)
        );
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = {row[1] for row in db.execute('PRAGMA table_info(production_plan_versions)')}
        if 'details' not in columns:
            db.execute("ALTER TABLE production_plan_versions ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
        if 'company_view' not in columns:
            db.execute('ALTER TABLE production_plan_versions ADD COLUMN company_view INTEGER NOT NULL DEFAULT 0')
        if 'customer_id' not in columns:
            db.execute('ALTER TABLE production_plan_versions ADD COLUMN customer_id INTEGER REFERENCES customers(id)')
            db.execute("""
                UPDATE production_plan_versions AS v SET customer_id=(
                    SELECT op.customer_id FROM contract_orders o JOIN opportunities op ON op.id=o.opportunity_id
                    WHERE v.source='order:' || o.id
                ) WHERE v.source LIKE 'order:%'
            """)


def plan_role(user, allowed):
    if user[1] == 'admin':
        return 'admin'
    department = user[4]
    if department == 'production' and 'production' in allowed:
        return department
    if department == 'management' and ('reports' in allowed or is_ceo(user)):
        return department
    if department == 'planning' and {'purchasing', 'warehouse'} & allowed and 'production_plan' in (user[2] or '').split(','):
        return 'planning_lead'
    if department in ('rnd', 'ra', 'design') and department in allowed:
        return department
    if department in TEAMS and 'tasks' in allowed:
        return department
    if PLAN_RELATED_MODULES & allowed or plan_delegated_teams(user) or 'production_plan_view' in (user[2] or '').split(','):
        return 'viewer'
    return ''


def plan_read_role(user, allowed):
    role = plan_role(user, allowed)
    if role:
        return role
    return 'viewer' if PLAN_RELATED_DEPARTMENTS.intersection(user_departments(user)) else ''


def plan_version_sql(role):
    if role in PLAN_LEADS:
        return 'p.version'
    if role == 'company':
        return 'p.published_version'
    return SHARED_VERSION


class ScheduleRisk(NamedTuple):
    version: int
    target: str
    label: str
    detail: str
    exceeds_delivery: bool


def schedule_checks(plan, milestones, coordination, current, published_on=''):
    """Compare one visible version with the shared roadmap and only its own responses."""
    version, published = plan['version'], plan['published_version'] or 0
    if version < published or ('delivery' in milestones and milestones['delivery']['state'] in ('done', 'skip')):
        return []
    delivery, due = plan['delivery'], plan['response_due']
    active = version == published
    checks = []

    def day(value):
        return '/'.join(reversed(value.split('-')))

    def add(target, label, detail, *, exceeds_delivery=False):
        checks.append(ScheduleRisk(version, target, label, detail, exceeds_delivery))

    if not active and due and due < current:
        add('plan-info', 'Hạn phản hồi đã qua', f'Hạn {day(due)}. Rà lại lịch với phòng lập kế hoạch trước khi phát hành.')
    if active and delivery and delivery < current:
        add('milestone-delivery', 'Mốc giao đã qua', f'Chưa chốt giao ngày {day(delivery)}. Đối chiếu tình trạng thực tế.')
    if active and due and published_on and due < published_on and any(r['result'] == 'waiting' for r in coordination):
        add('plan-coordination', 'Phát hành sau hạn phản hồi',
            f'Bản này phát hành {day(published_on)}, sau hạn {day(due)}. Xác nhận lại hạn với các phòng còn chờ.')
    for row in coordination:
        team, expected = row['department'], row['expected']
        if not active or team not in TEAMS or row['result'] != 'blocked' or not expected:
            continue
        if delivery and expected > delivery:
            add('team-' + team, 'Xử lý vượt hạn giao',
                f'{DEPARTMENTS[team]} dự kiến xử lý {day(expected)}, sau ngày giao {day(delivery)}.',
                exceeds_delivery=True)
        elif expected < current:
            add('team-' + team, 'Quá ngày dự kiến xử lý',
                f'{DEPARTMENTS[team]} còn báo vướng. Xác minh kết quả hẹn ngày {day(expected)}.')
    ready = active and any(r['department'] == 'planning' and r['result'] == 'ready' for r in coordination)
    for key, (title, _) in ROADMAP.items():
        item = milestones.get(key)
        if not item or item['state'] in ('done', 'skip'):
            continue
        end = item['expected_end']
        if delivery and end and end > delivery and not (active and key == 'delivery' and delivery < current):
            add('milestone-' + key, 'Công đoạn vượt hạn giao',
                f'{title} dự kiến {day(end)}, sau ngày giao {day(delivery)}.', exceeds_delivery=True)
        elif active and key in ('raw_delivery', 'primary_delivery', 'secondary_delivery') and end and end < current:
            hint = 'KHVT đã báo sẵn sàng. ' if ready else ''
            add('milestone-' + key, 'Đối chiếu vật tư',
                f'{title} chưa chốt mốc {day(end)}. {hint}Kiểm tra ngày nhận thực tế.')
    return sorted(checks, key=lambda item: not item.exceeds_delivery)


def schedule_index(db, role, current):
    """Include any still-applicable version while a replacement is prepared. Count each plan once."""
    if role not in (*PLAN_LEADS, *TEAMS, 'rnd', 'ra', 'design', 'viewer', 'company'):
        return {}
    milestones, responses = defaultdict(dict), defaultdict(list)
    for r in rows(db, 'SELECT plan_id,milestone,state,expected_end FROM production_roadmap'):
        milestones[r['plan_id']][r['milestone']] = r
    for r in rows(db, """SELECT c.plan_id,c.version,c.department,c.result,c.expected
                         FROM production_coordination c JOIN production_plans p
                         ON p.id=c.plan_id AND c.version=p.published_version"""):
        responses[r['plan_id'], r['version']].append(r)
    risks = {}
    for p in rows(db, f"""SELECT p.id,p.published_version,v.number AS version,v.response_due,v.delivery,
                         (SELECT date(max(e.created_at),'+7 hours') FROM production_plan_events e
                          WHERE e.plan_id=p.id AND e.version=v.number AND e.action='publish') AS published_on
                         FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
                         AND v.number IN (p.published_version,{plan_version_sql(role)})
                         WHERE (?=0 OR v.company_view=1) ORDER BY p.id,v.number""", (role == 'company',)):
        identity = p['id']
        checks = schedule_checks(p, milestones[identity], responses[identity, p['version']], current, p['published_on'])
        if checks:
            risks.setdefault(identity, []).extend(checks)
    return risks


def rows(db, query, args=()):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(query, args)


def company_plans_available(db):
    return db.execute("""
        SELECT 1 FROM production_plans p JOIN production_plan_versions v
        ON v.plan_id=p.id AND v.number=p.published_version WHERE v.company_view=1 LIMIT 1
    """).fetchone() is not None


def get_plan(db, identity, *, published=False, version=None, company_only=False, shared=False):
    selected = SHARED_VERSION if shared else 'p.published_version' if published else 'p.version'
    return rows(db, f"""
        SELECT p.id,p.author,p.state,p.revision,p.version AS working_version,p.published_version,
               v.number AS version,v.source,v.product,v.quantity,v.unit,v.lot,v.line,v.start,v.finish,
               v.delivery,v.response_due,v.note,v.details,v.customer_id,v.company_view
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id
          AND v.number=coalesce(?,{selected})
        WHERE p.id=? AND (?=0 OR v.number<=p.published_version OR (? AND v.number=p.version AND {REVIEWING_VERSION}))
          AND (?=0 OR (v.number=p.published_version AND v.company_view=1))
    """, (version, identity, published or shared, shared, company_only)).fetchone()


def tracked_plan(db, identity, role, version=None):
    if not role:
        return None
    return get_plan(db, identity, version=version, published=role == 'company', company_only=role == 'company',
                    shared=role not in (*PLAN_LEADS, 'company'))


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


def plan_customer(db, fields, source):
    selected = fields.get('customer_id', '')
    if selected:
        if not re.fullmatch(r'[0-9]{1,18}', selected) or not db.execute('SELECT 1 FROM customers WHERE id=?', (selected,)).fetchone():
            raise ValueError('Chọn mã khách hàng hợp lệ từ CRM.')
        selected = int(selected)
    if source.startswith('order:'):
        customer = db.execute("""
            SELECT op.customer_id FROM contract_orders o JOIN opportunities op ON op.id=o.opportunity_id WHERE o.id=?
        """, (source.removeprefix('order:'),)).fetchone()[0]
        if selected and selected != customer:
            raise ValueError('Mã khách hàng phải khớp với đơn gia công. Bỏ chọn để ERP tự lấy khách của đơn.')
        return customer
    return selected or None


def validate_release_schedule(lot, line, response_due, start, finish, delivery):
    missing = [label for value, label in (
        (lot, 'Mã lô hoặc lệnh sản xuất'), (line, 'Dây chuyền'), (response_due, 'Hạn các phòng xác nhận'),
        (start, 'Ngày bắt đầu sản xuất'), (finish, 'Ngày kết thúc sản xuất'), (delivery, 'Ngày giao thành phẩm dự kiến'),
    ) if not value]
    if missing:
        raise ValueError(f'Trước khi trình duyệt, bổ sung: {", ".join(missing)}.')
    if not response_due <= start <= finish <= delivery:
        raise ValueError('Kiểm tra thứ tự ngày: hạn xác nhận, bắt đầu, kết thúc và giao dự kiến.')


def plan_values(db, fields, *, legacy_customer=''):
    source = fields.get('source', '')
    if source and source not in source_options(db):
        raise ValueError('Chọn đơn gia công hoặc mã sản phẩm hợp lệ.')
    quantity = fields.get('quantity', '')
    if not re.fullmatch(r'[1-9][0-9]{0,8}', quantity):
        raise ValueError('Số lượng phải là số nguyên dương, tối đa 999.999.999.')
    start = calendar_day(fields, 'start', 'Ngày bắt đầu', optional=True)
    finish = calendar_day(fields, 'finish', 'Ngày kết thúc', optional=True)
    delivery = calendar_day(fields, 'delivery', 'Ngày giao dự kiến', optional=True)
    response_due = calendar_day(fields, 'response_due', 'Hạn xác nhận', optional=True)
    specified_dates = [value for value in (response_due, start, finish, delivery) if value]
    if specified_dates != sorted(specified_dates):
        raise ValueError('Kiểm tra thứ tự ngày: hạn xác nhận, bắt đầu, kết thúc và giao dự kiến.')
    customer = plan_customer(db, fields, source)
    details = {key: calendar_day(fields, key, label, optional=True) if key == 'contract_date' else field(fields, key, 200)
               for key, label in PLAN_METADATA.items()}
    if legacy_customer and not customer:
        details['customer_name'] = legacy_customer
    return (
        source, field(fields, 'product', 150, required=True), int(quantity), field(fields, 'unit', 40, required=True),
        field(fields, 'lot', 100), field(fields, 'line', 100),
        start, finish, delivery, response_due, field(fields, 'note', 2000),
        json.dumps(details, ensure_ascii=False), customer, int(fields.get('company_view') == '1'),
    )


def save_version(db, identity, version, values):
    db.execute("""
        INSERT INTO production_plan_versions
          (plan_id,number,source,product,quantity,unit,lot,line,start,finish,delivery,response_due,note,details,customer_id,company_view)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(plan_id,number) DO UPDATE SET source=excluded.source,product=excluded.product,
          quantity=excluded.quantity,unit=excluded.unit,lot=excluded.lot,line=excluded.line,start=excluded.start,
          finish=excluded.finish,delivery=excluded.delivery,response_due=excluded.response_due,note=excluded.note,
          details=excluded.details,customer_id=excluded.customer_id,company_view=excluded.company_view
    """, (identity, version, *values))


def plan_event(db, identity, version, action, actor, note=''):
    db.execute("""
        INSERT INTO production_plan_events(plan_id,version,action,actor,note) VALUES (?,?,?,?,?)
    """, (identity, version, action, actor, note))


def create_plan(db, actor, fields, *, order_scope=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        values = plan_values(db, fields)
        identity = db.execute("INSERT INTO production_plans(author,state) VALUES (?,'draft')", (actor,)).lastrowid
        save_version(db, identity, 1, values)
        if fields.get('so_line'):
            from so_plan_links import record_draft
            record_draft(db, order_scope, fields, identity)
        save_initial_roadmap(db, identity, actor, fields)
        plan_event(db, identity, 1, 'create', actor)
    return identity


def save_initial_roadmap(db, identity, actor, fields):
    for key, (label, _) in ROADMAP.items():
        dates = tuple(calendar_day(fields, f'{key}_{column}', label, optional=True)
                      for column in ('expected_start', 'expected_end', 'actual_start', 'actual_end'))
        if any(start and end and end < start for start, end in (dates[:2], dates[2:])):
            raise ValueError(f'{label}: ngày kết thúc không thể trước ngày bắt đầu.')
        state = fields.get(f'{key}_state', 'pending') or 'pending'
        if state not in ROADMAP_STATES:
            raise ValueError('Chọn trạng thái công đoạn hợp lệ.')
        if any(dates) or state != 'pending':
            db.execute("""
                INSERT INTO production_roadmap
                  (plan_id,milestone,expected_start,expected_end,actual_start,actual_end,state,actor,revision)
                VALUES (?,?,?,?,?,?,?,?,1)
            """, (identity, key, *dates, state, actor))


def plan_actions(state, role):
    if role in PLAN_EDITORS:
        if state in ('draft', 'returned'):
            return ('save', 'submit')
        if state == 'approved':
            return ('publish',)
        if state == 'published':
            return ('revise',)
    if role in ('management', 'admin') and state == 'review':
        return ('approve', 'return')
    return ()


PLAN_NOTICE_LABELS = {'submit': 'Duyệt kế hoạch sản xuất', 'approve': 'Phát hành kế hoạch sản xuất',
                      'return': 'Bổ sung kế hoạch sản xuất'}


def production_plan_notices(db, actor, role, event=None):
    review = 'approve' in plan_actions('review', role)
    publish = 'publish' in plan_actions('approved', role)
    if not review and not publish:
        return []
    return db.execute("""SELECT e.id,p.id,v.product,e.action
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.version
        JOIN production_plan_events e ON e.id=(SELECT max(id) FROM production_plan_events WHERE plan_id=p.id)
        WHERE (:event IS NULL OR e.id=:event) AND e.actor<>:actor
          AND NOT EXISTS (SELECT 1 FROM production_plan_notice_reads r WHERE r.event=e.id AND r.username=:actor)
          AND ((:review AND p.state='review' AND e.action='submit')
            OR (:publish AND p.state='approved' AND e.action='approve')
            OR (:publish AND p.state='returned' AND e.action='return' AND p.author=:actor))
        ORDER BY e.id DESC""", dict(event=event, actor=actor, review=review, publish=publish)).fetchall()


def read_production_plan_notices(db, actor, role, event=None):
    entries = production_plan_notices(db, actor, role, event)
    db.executemany('INSERT OR IGNORE INTO production_plan_notice_reads(event,username) VALUES (?,?)',
                   ((identity, actor) for identity, *_ in entries))
    return entries[0][1] if entries else None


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
            legacy = json.loads(plan['details']).get('customer_name', '')
            save_version(db, identity, version, plan_values(db, fields, legacy_customer=legacy))
            state = 'draft'
        elif action == 'submit':
            if fields.get('plan_form') == '1':
                legacy = json.loads(plan['details']).get('customer_name', '')
                values = plan_values(db, fields, legacy_customer=legacy)
                lot, line, start, finish, delivery, response_due = values[4:10]
                validate_release_schedule(lot, line, response_due, start, finish, delivery)
                save_version(db, identity, version, values)
            else:
                validate_release_schedule(*(plan[key] for key in ('lot', 'line', 'response_due', 'start', 'finish', 'delivery')))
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
        if action == 'publish' and plan['customer_id']:
            from production_collaboration import sync_sales
            sync_sales(db, plan_id=identity, actor=actor)


def coordination_rows(db, identity, version):
    return rows(db, """
        SELECT c.*,t.revision FROM production_coordination c JOIN workplace_tasks t ON t.id=c.task_id
        WHERE c.plan_id=? AND c.version=? ORDER BY c.task_id
    """, (identity, version))


def report_readiness(db, identity, actor, role, task, revision, fields):
    role = 'planning' if role == 'planning_lead' else role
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


def roadmap_access(role, key, published, *, delegated=()):
    owner = ROADMAP[key][1]
    actual = (role in PLAN_EDITORS if not published else
              role == 'admin' or role == owner or owner in delegated or (role == 'planning_lead' and owner == 'planning'))
    return role in PLAN_EDITORS, actual


def save_milestone(db, identity, role, actor, fields, *, delegated=(), attachment=None):
    key = fields.get('milestone', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        plan = get_plan(db, identity)
        if not plan or key not in ROADMAP:
            raise PermissionError
        schedule_access, actual_access = roadmap_access(role, key, bool(plan['published_version']), delegated=delegated)
        if attachment and (not actual_access or key not in DECLARATION):
            raise PermissionError
        filename, data = validated_attachment(attachment)
        if not (schedule_access or actual_access):
            raise PermissionError
        previous = rows(db, 'SELECT * FROM production_roadmap WHERE plan_id=? AND milestone=?', (identity, key)).fetchone()
        revision = previous['revision'] if previous else 0
        if fields.get('revision') != str(revision):
            raise ValueError('Công đoạn vừa thay đổi. Tải lại trước khi cập nhật.')
        values = dict(previous) if previous else dict(expected_start='', expected_end='', actual_start='', actual_end='',
                                                       state='pending', note='', actor='')
        for prefix, permitted in (('expected', schedule_access), ('actual', actual_access)):
            if permitted:
                for suffix in ('start', 'end'):
                    name = f'{prefix}_{suffix}'
                    values[name] = calendar_day(fields, name, 'Ngày công đoạn', optional=True)
                start, end = (values[f'{prefix}_{suffix}'] for suffix in ('start', 'end'))
                if start and end and end < start:
                    raise ValueError('Ngày kết thúc không thể trước ngày bắt đầu.')
        if actual_access:
            values['state'] = fields.get('state', '')
            if values['state'] not in ROADMAP_STATES:
                raise ValueError('Chọn trạng thái công đoạn hợp lệ.')
            values['note'] = field(fields, 'note', 1000, required=values['state'] in ('blocked', 'skip'))
        keys = ('expected_start', 'expected_end', 'actual_start', 'actual_end', 'state', 'note')
        db.execute("""
            INSERT INTO production_roadmap
            (plan_id,milestone,expected_start,expected_end,actual_start,actual_end,state,note,actor,revision)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(plan_id,milestone) DO UPDATE SET expected_start=excluded.expected_start,
              expected_end=excluded.expected_end,actual_start=excluded.actual_start,actual_end=excluded.actual_end,
              state=excluded.state,note=excluded.note,actor=excluded.actor,revision=excluded.revision,updated_at=CURRENT_TIMESTAMP
        """, (identity, key, *(values[k] for k in keys), actor, revision + 1))
        if filename:
            db.execute('INSERT INTO production_ra_files(plan_id,milestone,name,data,actor) VALUES(?,?,?,?,?)',
                       (identity, key, filename, attachment_store.put(db, data), actor))
