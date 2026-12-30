import re
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import lot_requirements as specs
import delivery_control
from auth import job_title, user_departments
from qc import QC_RESULTS, qc_files, record_attempt, register_qc_record
from records import field
from work_actions import DecisionAction


URL = '/records/quality-lots'
ROUTE = re.compile(URL + r'(?:/([1-9][0-9]{0,17})(?:/files/([1-9][0-9]{0,17}))?)?')
TITLE = 'Chất lượng theo lô'
PERMISSIONS = {
    'quality_material_release': 'Xác nhận xuất dùng lô nguyên liệu (QC)',
    'quality_qa_disposition': 'Duyệt chất lượng và xuất xưởng theo lô (QA)',
}
STATES = {
    'pending': ('Chờ sản xuất', 'Sản xuất'),
    'running': ('Đang sản xuất', 'Sản xuất'),
    'testing': ('Cách ly · Chờ QC kiểm', 'QC'),
    'qa_pass': ('QC đạt · Chờ QA rà soát', 'QA'),
    'qa_fail': ('QC không đạt · Cách ly', 'QA'),
    'retest': ('Cách ly · Chờ QC kiểm lại', 'QC'),
    'reviewed': ('QA đã rà soát · Chờ QC xuất dùng', 'QC'),
    'released': ('Đã duyệt', 'Kho'),
    'rejected': ('Không được sử dụng', 'Đã kết thúc'),
    'held': ('Tạm giữ · Chờ QA xử lý', 'QA'),
}
ACTIONS = {
    **specs.ACTIONS,
    'tag_stock': 'Xác nhận chủ hàng lô cũ',
    'receive': 'Nhập lô và cách ly', 'enable': 'Bắt đầu theo dõi chất lượng',
    'allocate': 'Ghi vật tư cấp cho lô', 'unallocate': 'Bỏ dòng cấp vật tư',
    'start': 'Bắt đầu sản xuất', 'finish': 'Chốt sản lượng và chuyển QC',
    'test': 'Ghi kết quả và chuyển QA', 'review': 'Xác nhận đã rà soát',
    'retest': 'Cho phép kiểm lại', 'reject': 'Không chấp nhận lô',
    'release': 'Xác nhận xuất dùng', 'release_finished': 'Duyệt xuất xưởng',
    'hold': 'Tạm giữ lô', 'upstream_hold': 'Tạm giữ do nguyên liệu liên quan',
    'allow_source': 'Duyệt ngoại lệ cho riêng lô này',
    'ship': 'Ghi nhận giao hàng',
}
NEXT_STEP = {'pending': 'Chuẩn bị vật tư và bắt đầu', 'running': 'Chốt sản lượng và chuyển QC',
             'testing': 'Chờ QC ghi kết quả kiểm', 'qa_pass': 'Rà soát kết quả QC',
             'qa_fail': 'Xử lý kết quả QC không đạt', 'retest': 'Kiểm lại mẫu đã được QA duyệt',
             'reviewed': 'Xác nhận xuất dùng lô nguyên liệu', 'held': 'Xử lý lô đang tạm giữ',
             'released': 'Ghi nhận giao hàng'}


def initialize_quality(db):
    specs.initialize(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS quality_lots (
            id INTEGER PRIMARY KEY,
            material_lot_id INTEGER UNIQUE REFERENCES material_lots(id),
            order_id INTEGER,
            lot_code TEXT COLLATE NOCASE,
            qc_record_id INTEGER UNIQUE REFERENCES work_records(id),
            latest_attempt_id INTEGER REFERENCES qc_attempts(id),
            supplier_id INTEGER REFERENCES suppliers(id),
            own_sku_id INTEGER REFERENCES own_skus(id),
            own_lot_key TEXT,
            material_opening_quantity TEXT,
            receipt_ref TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            manufactured TEXT NOT NULL DEFAULT '',
            expiry TEXT NOT NULL DEFAULT '',
            output INTEGER NOT NULL DEFAULT 0 CHECK(output>=0),
            revision INTEGER NOT NULL DEFAULT 0,
            UNIQUE(order_id,lot_code),
            FOREIGN KEY(order_id,lot_code) REFERENCES manufacturing_lots(order_id,code),
            CHECK((own_sku_id IS NULL) = (own_lot_key IS NULL)),
            CHECK((order_id IS NULL AND lot_code IS NULL AND material_lot_id IS NOT NULL)
               OR (order_id IS NOT NULL AND lot_code IS NOT NULL AND material_lot_id IS NULL))
        );
        CREATE TABLE IF NOT EXISTS quality_lot_events (
            id INTEGER PRIMARY KEY,
            lot_id INTEGER NOT NULL REFERENCES quality_lots(id),
            attempt_id INTEGER REFERENCES qc_attempts(id),
            action TEXT NOT NULL,
            actor TEXT NOT NULL REFERENCES users(username),
            note TEXT NOT NULL,
            happened TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS quality_lot_history ON quality_lot_events(lot_id,id DESC);
        CREATE TABLE IF NOT EXISTS quality_lot_reads (
            event_id INTEGER NOT NULL REFERENCES quality_lot_events(id),
            username TEXT NOT NULL REFERENCES users(username),
            PRIMARY KEY(event_id,username)
        );
        CREATE INDEX IF NOT EXISTS quality_lot_status ON quality_lots(status,id);
        CREATE UNIQUE INDEX IF NOT EXISTS quality_own_lot_code
            ON quality_lots(own_sku_id,own_lot_key) WHERE own_sku_id IS NOT NULL;
        CREATE TABLE IF NOT EXISTS quality_material_use (
            lot_id INTEGER NOT NULL REFERENCES quality_lots(id),
            material_id INTEGER NOT NULL REFERENCES quality_lots(id),
            quantity TEXT NOT NULL,
            actor TEXT NOT NULL REFERENCES users(username),
            PRIMARY KEY(lot_id,material_id),
            CHECK(lot_id<>material_id)
        );
        CREATE INDEX IF NOT EXISTS quality_material_trace ON quality_material_use(material_id,lot_id);
        CREATE TABLE IF NOT EXISTS quality_dispatches (
            id INTEGER PRIMARY KEY,
            lot_id INTEGER NOT NULL REFERENCES quality_lots(id),
            reference TEXT NOT NULL COLLATE NOCASE,
            quantity INTEGER NOT NULL CHECK(quantity>0),
            actor TEXT NOT NULL REFERENCES users(username),
            happened TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(lot_id,reference)
        );
        CREATE TRIGGER IF NOT EXISTS quality_prevent_duplicate_own_lot
        BEFORE INSERT ON own_lots WHEN NEW.quality_lot_id IS NULL AND EXISTS (
            SELECT 1 FROM quality_lots q WHERE q.own_sku_id=NEW.sku_id AND q.lot_code=NEW.lot
        )
        BEGIN SELECT RAISE(ABORT,'quality_managed_own_lot'); END;
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'material_opening_quantity' not in {column[1] for column in db.execute('PRAGMA table_info(quality_lots)')}:
            db.execute('ALTER TABLE quality_lots ADD COLUMN material_opening_quantity TEXT')


def scope_for(user, allowed):
    teams = user_departments(user)
    tokens = set((user[2] or '').split(','))
    head = job_title(user).startswith('truong phong')
    qc = 'qc' in teams and 'qc' in allowed
    qa = 'qa' in teams and 'qa' in allowed
    return {
        'actor': user[0],
        'qc': qc,
        'qc_release': qc and ((head and user[4] == 'qc') or 'quality_material_release' in tokens),
        'qa': qa,
        'qa_disposition': qa and ((head and user[4] == 'qa') or 'quality_qa_disposition' in tokens),
        'warehouse': 'planning' in teams and 'warehouse' in allowed,
        'production': 'production' in teams and 'production' in allowed,
        'management': user[1] == 'admin' or 'management' in teams,
    }


def can_view(scope):
    return any(scope[key] for key in ('qc', 'qa', 'warehouse', 'production', 'management'))


def today():
    return datetime.now(timezone(timedelta(hours=7))).date().isoformat()


def record_rows(db, identity=None, *, actionable=False, unread_by=None, risk_only=False):
    # Fixed fragments only. Keep primary-key lookups indexable and filter before loading details.
    conditions, params = [], []
    event_join, event_column, ordering = '', '', 'q.id DESC'
    if identity is not None:
        conditions.append('q.id=?')
        params.append(identity)
    if risk_only:
        conditions.append("(q.status IN ('qa_fail','retest','held') OR src.id IS NOT NULL)")
    if actionable:
        conditions.append("""(q.status NOT IN ('released','rejected') OR src.id IS NOT NULL
                           OR (q.status='released' AND q.order_id IS NOT NULL))""")
    if unread_by is not None:
        event_column = 'e.id AS event_id,'
        ordering = 'e.id DESC'
        event_join = """JOIN quality_lot_events e ON e.id=(
            SELECT h.id FROM quality_lot_events h WHERE h.lot_id=q.id ORDER BY h.id DESC LIMIT 1)"""
        conditions.append("""e.actor<>? AND NOT EXISTS (
            SELECT 1 FROM quality_lot_reads seen WHERE seen.event_id=e.id AND seen.username=?)""")
        params.extend((unread_by, unread_by))
    where = ' AND '.join(conditions) or '1'
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(f"""
        SELECT {event_column} q.*, r.material_id, m.kind AS stock_kind,t.material_lot_id AS tagged,t.owner_id,owner.name AS stock_owner,
               src.id AS source_block, src.version AS source_version,
               coalesce(t.artwork,'') AS artwork, f.version AS spec_version, f.state AS spec_state,
               f.author AS spec_author,f.document AS spec_document,f.reviewer AS spec_reviewer,
               coalesce(r.lot,q.lot_code) AS code,
               coalesce(m.name,o.product) AS title, coalesce(m.unit,o.unit) AS unit,
               coalesce(r.manufactured,q.manufactured) AS made_on,
               coalesce(r.expiry,q.expiry) AS expires_on,
               coalesce(q.material_opening_quantity,r.quantity,b.quantity) AS planned_quantity,
               r.received_by, s.name AS supplier, o.code AS order_code, o.customer_id,o.plan_id,
               c.name AS customer,k.sku AS own_sku,
               a.author AS tester, a.result, w.code AS qc_code, d.standard,
               EXISTS(SELECT 1 FROM quality_material_use x WHERE x.lot_id=q.id) AS allocated,
               coalesce((SELECT sum(quantity) FROM quality_dispatches g WHERE g.lot_id=q.id),0) AS dispatched
        FROM quality_lots q
        {event_join}
        LEFT JOIN material_lots r ON r.id=q.material_lot_id
        LEFT JOIN factory_reviews src ON src.id=(
            SELECT b.review_id FROM quality_source_blocks b WHERE b.lot_id=q.id)
        LEFT JOIN quality_stock_tags t ON t.material_lot_id=r.id
        LEFT JOIN customers owner ON owner.id=t.owner_id
        LEFT JOIN quality_specs f ON f.lot_id=q.id AND f.version=(
            SELECT max(v.version) FROM quality_specs v WHERE v.lot_id=q.id)
        LEFT JOIN purchase_materials m ON m.id=r.material_id
        LEFT JOIN suppliers s ON s.id=q.supplier_id
        LEFT JOIN manufacturing_orders o ON o.id=q.order_id
        LEFT JOIN manufacturing_lots b ON b.order_id=q.order_id AND b.code=q.lot_code
        LEFT JOIN customers c ON c.id=o.customer_id
        LEFT JOIN own_skus k ON k.id=q.own_sku_id
        LEFT JOIN qc_attempts a ON a.id=q.latest_attempt_id
        LEFT JOIN work_records w ON w.id=q.qc_record_id
        LEFT JOIN qc_details d ON d.record_id=q.qc_record_id
        WHERE {where}
        ORDER BY {ordering}
    """, params)


def record_event(db, lot, attempt, action, actor, note=''):
    delivery_control.flag_open_dispatches(db, lot, actor, action)
    return db.execute('INSERT INTO quality_lot_events(lot_id,attempt_id,action,actor,note) VALUES (?,?,?,?,?)',
                      (lot, attempt, action, actor, note)).lastrowid


def register_material(db, lot, actor, supplier, receipt, *, opening_quantity=None):
    result = db.execute("""INSERT INTO quality_lots
                           (material_lot_id,status,supplier_id,receipt_ref,material_opening_quantity)
                           VALUES (?,'testing',?,?,?)""", (lot, supplier, receipt, opening_quantity))
    note = f'Tiếp nhận lô cũ · Số lượng tồn kiểm đếm {opening_quantity}' if opening_quantity else ''
    record_event(db, result.lastrowid, None, 'receive', actor, note=note)


def linked_qc_case(db, identity):
    return db.execute('SELECT id FROM quality_lots WHERE qc_record_id=?', (identity,)).fetchone()


def controlled_lots(db, order):
    return {code: (identity, status) for identity, code, status in db.execute(
        'SELECT id,lot_code,status FROM quality_lots WHERE order_id=?', (order,)
    )}


def lot_key(code):
    return unicodedata.normalize('NFC', code.strip().upper()).casefold()


def expected_sku(db, order):
    if order['own_sku_id']:
        return order['own_sku_id']
    source = db.execute("""
        SELECT v.source FROM production_plan_versions v JOIN production_plans p ON p.id=v.plan_id
        WHERE p.id=? AND v.number=coalesce(p.published_version,p.version) AND v.product=?
    """, (order['plan_id'], order['product'])).fetchone()
    if source and re.fullmatch(r'sku:[1-9][0-9]{0,17}', source[0]):
        return int(source[0].split(':')[1])
    return None


def enable_manufacturing(db, order, code, sku, actor, *, require_spec=False):
    lot = db.execute('SELECT code,state FROM manufacturing_lots WHERE order_id=? AND code=?',
                     (order['id'], code)).fetchone()
    if not lot or lot[1] != 'scheduled':
        raise ValueError('Chỉ bật kiểm soát cho lô chưa bắt đầu sản xuất.')
    if lot[0] in controlled_lots(db, order['id']):
        raise ValueError('Lô đã được theo dõi chất lượng.')
    key = None
    if order['customer_id']:
        if sku:
            raise ValueError('Lô gia công sử dụng khách hàng trên lệnh sản xuất.')
    else:
        expected = expected_sku(db, order)
        if expected and sku != str(expected):
            raise ValueError('Chọn đúng SKU đã liên kết trong kế hoạch sản xuất.')
        if not re.fullmatch(r'[1-9][0-9]{0,17}', sku) or not db.execute(
            'SELECT 1 FROM own_skus WHERE id=?', (sku,)
        ).fetchone():
            raise ValueError('Chọn đúng SKU nội bộ cho lô thành phẩm thương hiệu Life Gift.')
        key = lot_key(lot[0])
        existing = db.execute('SELECT lot FROM own_lots WHERE sku_id=?', (sku,))
        if any(lot_key(value) == key for value, in existing) or db.execute(
            'SELECT 1 FROM quality_lots WHERE own_sku_id=? AND own_lot_key=?', (sku, key)
        ).fetchone():
            raise ValueError('SKU đã có số lô này. Kiểm tra trước khi đăng ký.')
    saved = db.execute("""INSERT INTO quality_lots(order_id,lot_code,own_sku_id,own_lot_key,status)
                           VALUES (?,?,?,?,'pending')""", (order['id'], lot[0], sku or None, key)).lastrowid
    if require_spec:
        specs.begin(db, saved)
    record_event(db, saved, None, 'enable', actor)


def actions_for(scope, row):
    state = row['status']
    independent = scope['actor'] != row['tester']
    if state == 'pending':
        options = specs.actions(row, scope)
        if row['spec_state'] in ('draft', 'review'):
            return options
        if scope['warehouse']:
            options += ('allocate', 'unallocate')
        return options + (('start',) if scope['production'] else ())
    if state == 'running':
        return (('finish',) if scope['production'] else ()) + (('reject',) if scope['qa_disposition'] else ())
    if state in ('testing', 'retest'):
        return (('test',) if scope['qc'] else ()) + (('hold',) if scope['qa_disposition'] else ())
    if state in ('qa_fail', 'held') and scope['qa_disposition'] and independent:
        return ('retest', 'reject')
    if state == 'qa_pass' and scope['qa_disposition'] and independent:
        return ('review', 'hold') if row['material_lot_id'] else ('release_finished', 'hold')
    if state == 'reviewed':
        return (('release',) if scope['qc_release'] and independent else ()) + (('hold',) if scope['qa_disposition'] else ())
    if state == 'released':
        if row['source_block'] and scope['qa_disposition'] and independent and row['expires_on'] >= today():
            return ('allow_source', 'hold')
        return ('hold',) if scope['qa_disposition'] else ()
    return ()


def state_label(row):
    status = row['status']
    if status == 'released':
        if row['source_block']:
            return 'Nguồn tạm dừng · Chưa được cấp'
        return 'Được xuất dùng' if row['material_lot_id'] else 'Đã duyệt xuất xưởng'
    return STATES[status][0]


def add_test(db, row, actor, fields, files):
    result = fields.get('result')
    if result not in QC_RESULTS:
        raise ValueError('Chọn kết quả Đạt hoặc Không đạt.')
    identity = row['qc_record_id']
    if not identity:
        code = fields.get('code', '').strip()
        standard = fields.get('standard', '').strip()
        if not 0 < len(code) <= 80 or not 0 < len(standard) <= 4000:
            raise ValueError('Nhập mã hồ sơ QC và tiêu chuẩn cơ sở áp dụng.')
        stage = 'Nguyên liệu' if row['material_lot_id'] else 'Thành phẩm'
        identity = register_qc_record(db, code, row['title'], stage, standard, '', '', actor, linked=True)
    attempt = record_attempt(db, identity, actor, fields, files)
    db.execute('UPDATE quality_lots SET qc_record_id=?,latest_attempt_id=? WHERE id=?',
               (identity, attempt, row['id']))
    return ('qa_pass' if result == 'pass' else 'qa_fail'), attempt


def material_balance(db, identity, quantity):
    used = db.execute('SELECT quantity FROM quality_material_use WHERE material_id=?', (identity,))
    return Decimal(quantity) - sum((Decimal(value) for value, in used), Decimal('0'))


def eligible_stock(db, identity):
    target = record_rows(db, identity).fetchone() if identity else None
    items = specs.progress(db, identity) if target else {}
    # Sum decimal strings exactly, once per screen instead of querying each candidate.
    used = {}
    for key, qty in db.execute("""SELECT x.material_id,x.quantity FROM quality_material_use x
            JOIN quality_lots q ON q.id=x.material_id JOIN material_lots r ON r.id=q.material_lot_id
            WHERE q.status='released' AND r.expiry>=?""", (today(),)):
        used[key] = used.get(key, 0) + Decimal(qty)
    for case, name, lot, quantity, unit, material, owner, label in db.execute("""
        SELECT q.id,m.name,r.lot,coalesce(q.material_opening_quantity,r.quantity),m.unit,
               m.id,t.owner_id,coalesce(t.artwork,'') FROM quality_lots q
        JOIN material_lots r ON r.id=q.material_lot_id JOIN purchase_materials m ON m.id=r.material_id
        LEFT JOIN quality_stock_tags t ON t.material_lot_id=r.id
        WHERE q.status='released' AND r.expiry>=? AND t.material_lot_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM quality_source_blocks src WHERE src.lot_id=q.id)
        ORDER BY m.name,r.expiry,r.id
    """, (today(),)):
        if target:
            try:
                left = specs.remaining(target, items, material, owner, label)
            except ValueError:
                continue
            if left == 0:
                continue
        elif owner or label:
            continue
        if (balance := Decimal(quantity) - used.get(case, 0)) > 0:
            yield case, name, lot, balance, unit, material, owner, label


def available_inputs(db, identity, *, stock=None):
    issued = {key for key, in db.execute('SELECT material_id FROM quality_material_use WHERE lot_id=?', (identity,))}
    if stock is None:
        stock = eligible_stock(db, identity)
    for case, name, lot, balance, unit, _, owner, label in stock:
        if case not in issued:
            suffix = (' · Khách cấp' if owner else '') + (f' · {label}' if label else '')
            yield case, name + suffix, lot, balance, unit


def material_links(db, identity, *, for_material):
    if for_material:
        return db.execute("""
            SELECT q.id,o.product,q.lot_code,x.quantity,m.unit,x.actor
            FROM quality_material_use x JOIN quality_lots q ON q.id=x.lot_id
            JOIN manufacturing_orders o ON o.id=q.order_id
            JOIN quality_lots raw ON raw.id=x.material_id JOIN material_lots r ON r.id=raw.material_lot_id
            JOIN purchase_materials m ON m.id=r.material_id
            WHERE x.material_id=? ORDER BY q.id DESC
        """, (identity,))
    return db.execute("""
        SELECT q.id,m.name,r.lot,x.quantity,m.unit,x.actor
        FROM quality_material_use x JOIN quality_lots q ON q.id=x.material_id
        JOIN material_lots r ON r.id=q.material_lot_id JOIN purchase_materials m ON m.id=r.material_id
        WHERE x.lot_id=? ORDER BY r.id
    """, (identity,))


def shipments(db, row):
    if row['own_sku_id']:
        return db.execute("""
            SELECT 'Đơn nội bộ #' || o.id,o.customer,a.quantity,o.finalized_by,o.finalized_at
            FROM own_lots l JOIN own_allocations a ON a.lot_id=l.id JOIN own_orders o ON o.id=a.order_id
            WHERE l.quality_lot_id=? AND o.status='shipped' ORDER BY o.id DESC
        """, (row['id'],))
    return db.execute("""SELECT reference,?,quantity,actor,happened FROM quality_dispatches
                         WHERE lot_id=? ORDER BY id DESC""", (row['customer'], row['id']))


def blocked_inputs(db, identity):
    return db.execute("""SELECT q.id,r.lot FROM quality_material_use x
        JOIN quality_source_blocks b ON b.lot_id=x.material_id
        JOIN quality_lots q ON q.id=b.lot_id JOIN material_lots r ON r.id=q.material_lot_id
        WHERE x.lot_id=?""", (identity,))


def check_inputs(db, identity, *, check_expiry=False):
    specs.check(db, identity)
    if check_expiry:
        blocked = blocked_inputs(db, identity).fetchone()
        if blocked:
            raise ValueError(f'Nguồn cung lô {blocked[1]} đang tạm dừng. Chờ QA duyệt hoặc đề nghị Kho đổi lô.')
    inputs = db.execute("""SELECT q.status,r.expiry FROM quality_material_use x
        JOIN quality_lots q ON q.id=x.material_id JOIN material_lots r ON r.id=q.material_lot_id
        WHERE x.lot_id=?""", (identity,)).fetchall()
    if not inputs:
        raise ValueError('Kho cần cấp nguyên liệu theo số lô trước khi chuyển bước.')
    current = today()
    if any(state != 'released' or (check_expiry and expiry < current) for state, expiry in inputs):
        raise ValueError('Có lô nguyên liệu đang bị giữ, chưa được duyệt hoặc đã hết hạn khi cấp.')


def allocate_material(db, row, fields, actor, *, remove=False):
    source = fields.get('material_case_id', '')
    if not re.fullmatch(r'[1-9][0-9]{0,17}', source):
        raise ValueError('Chọn lô nguyên liệu cần cấp.')
    raw = record_rows(db, source).fetchone()
    if not raw or not raw['material_lot_id']:
        raise ValueError('Không tìm thấy lô nguyên liệu đã chọn.')
    if remove:
        removed = db.execute('SELECT quantity FROM quality_material_use WHERE lot_id=? AND material_id=?',
                             (row['id'], source)).fetchone()
        if not removed:
            raise ValueError('Lô nguyên liệu này chưa được cấp.')
        reason = field(fields, 'note', 2000)
        if not reason:
            raise ValueError('Nhập lý do bỏ dòng cấp nguyên liệu.')
        db.execute('DELETE FROM quality_material_use WHERE lot_id=? AND material_id=?', (row['id'], source))
        return f'{raw["code"]} · {removed[0]} {raw["unit"]} · {reason}'
    if raw['status'] != 'released' or raw['expires_on'] < today():
        raise ValueError('Chỉ cấp lô vật tư đã duyệt xuất dùng và còn hạn.')
    if raw['source_block']:
        raise ValueError('Nguồn cung đang tạm dừng. Chọn lô khác hoặc chờ QA duyệt ngoại lệ cho lô này.')
    if not raw['tagged']:
        raise ValueError('Kho cần xác nhận chủ hàng trong hồ sơ lô vật tư cũ trước khi cấp.')
    value = fields.get('quantity', '').strip().replace(',', '.')
    if not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,4})?', value) or Decimal(value) <= 0:
        raise ValueError('Nhập số lượng dương, tối đa 4 chữ số thập phân.')
    quantity = Decimal(value)
    left = specs.remaining(row, specs.progress(db, row['id']), raw['material_id'], raw['owner_id'], raw['artwork'])
    if left is not None and quantity > left:
        raise ValueError(f'Vượt định mức. Chỉ còn cần {left:f} {raw["unit"]}.')
    available = material_balance(db, source, raw['planned_quantity'])
    if quantity > available:
        raise ValueError('Số lượng cấp vượt phần còn lại của lô nguyên liệu.')
    if raw['owner_id']:
        from customer_materials import check_allocation
        check_allocation(db, raw, row['order_id'], available-quantity)
    saved = db.execute("""INSERT INTO quality_material_use VALUES (?,?,?,?)
                           ON CONFLICT(lot_id,material_id) DO NOTHING""",
                       (row['id'], source, format(quantity, 'f'), actor))
    if not saved.rowcount:
        raise ValueError('Lô nguyên liệu đã được cấp. Bỏ dòng cũ có lý do trước khi nhập lại.')
    return f'{raw["code"]} · {quantity:f} {raw["unit"]}'


def change_production(db, row, action, fields, actor):
    check_inputs(db, row['id'], check_expiry=action == 'start')
    if action == 'start':
        next_lot, next_case, note = 'running', 'running', ''
    else:
        from products import integer, lot_dates

        made, expiry = lot_dates(fields.get('manufactured', ''), fields.get('expiry', ''))
        quantity = integer(fields, 'output', 'Sản lượng thực tế', row['planned_quantity'])
        if expiry < today():
            raise ValueError('Lô thành phẩm đã hết hạn.')
        db.execute('UPDATE quality_lots SET manufactured=?,expiry=?,output=? WHERE id=?',
                   (made, expiry, quantity, row['id']))
        if row['own_sku_id']:
            db.execute("""INSERT INTO own_lots(sku_id,lot,expiry,quantity,received_by,manufactured,quality_lot_id)
                           VALUES (?,?,?,?,?,?,?)""",
                       (row['own_sku_id'], row['code'], expiry, quantity, actor, made, row['id']))
        next_lot, next_case, note = 'finished', 'testing', f'{quantity} {row["unit"]} · Hạn sử dụng {expiry}'
    previous = 'scheduled' if action == 'start' else 'running'
    updated = db.execute('UPDATE manufacturing_lots SET state=? WHERE order_id=? AND code=? AND state=?',
                         (next_lot, row['order_id'], row['code'], previous))
    if updated.rowcount != 1:
        raise ValueError('Tiến độ lô đã thay đổi. Kiểm tra lại lệnh sản xuất.')
    return next_case, note


def dispatch_lot(db, row, fields, actor):
    from products import integer

    check_inputs(db, row['id'])
    reference = fields.get('dispatch_ref', '').strip()
    if not 0 < len(reference) <= 120:
        raise ValueError('Nhập số phiếu xuất hoặc chứng từ giao hàng, tối đa 120 ký tự.')
    limit = row['output'] - row['dispatched']
    quantity = integer(fields, 'quantity', 'Số lượng giao còn lại', limit)
    saved = db.execute("""INSERT INTO quality_dispatches(lot_id,reference,quantity,actor) VALUES (?,?,?,?)
                           ON CONFLICT(lot_id,reference) DO NOTHING""", (row['id'], reference, quantity, actor))
    if not saved.rowcount:
        raise ValueError('Số chứng từ này đã được ghi cho lô.')
    return f'{reference} · {quantity} {row["unit"]}'


def hold_linked_outputs(db, row, actor):
    for identity, attempt in db.execute("""SELECT q.id,q.latest_attempt_id FROM quality_material_use x
        JOIN quality_lots q ON q.id=x.lot_id WHERE x.material_id=? AND q.status IN ('qa_pass','released')""", (row['id'],)).fetchall():
        db.execute("UPDATE quality_lots SET status='held',revision=revision+1 WHERE id=?", (identity,))
        db.execute('UPDATE own_lots SET qa_by=NULL WHERE quality_lot_id=?', (identity,))
        record_event(db, identity, attempt, 'upstream_hold', actor, f'Tạm giữ lô nguyên liệu {row["code"]}.')


def change_lot(db, scope, identity, fields, attachments=()):
    if not can_view(scope):
        raise PermissionError
    action = fields.get('action')
    files = qc_files(attachments) if action == 'test' else []
    if attachments and action != 'test':
        raise ValueError('Đính kèm tệp tại bước ghi kết quả QC.')
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            row = record_rows(db, identity).fetchone()
            if not row:
                raise LookupError
            if fields.get('revision') != str(row['revision']):
                raise ValueError('Hồ sơ vừa được cập nhật. Kiểm tra lại trước khi lưu.')
            if action == 'tag_stock':
                if not scope['warehouse'] or not row['material_lot_id'] or row['tagged']:
                    raise PermissionError
            elif action == 'ship' and scope['warehouse'] and row['status'] == 'released' and row['customer_id']:
                raise ValueError('Xuất kho tại Duyệt giao hàng sau khi QA, Kế toán và Giám đốc xác nhận.')
            elif action not in actions_for(scope, row):
                raise PermissionError
            note = field(fields, 'note', 2000)
            if action in ('retest', 'reject', 'hold', 'release_finished', 'allow_source') and not note:
                raise ValueError('Nhập lý do hoặc căn cứ của quyết định.')
            attempt = row['latest_attempt_id']
            if action == 'tag_stock':
                state = row['status']
                if not note or 'owner_id' not in fields:
                    raise ValueError('Chọn chủ hàng và nhập căn cứ đối chiếu lô cũ.')
                specs.tag_receipt(db, row['material_lot_id'], fields)
                owner = fields['owner_id']
                if owner and db.execute("""SELECT 1 FROM quality_material_use x JOIN quality_lots q ON q.id=x.lot_id
                       JOIN manufacturing_orders m ON m.id=q.order_id WHERE x.material_id=? AND m.customer_id IS NOT ?
                       """, (identity, int(owner))).fetchone():
                    raise ValueError('Chủ hàng khác với đơn đã từng nhận vật tư. Đề nghị QA rà soát trước.')
                note = (f'Khách hàng #{owner}' if owner else 'Life Gift') + ' · ' + note
            elif action in specs.ACTIONS:
                state = row['status']
                note = specs.change(db, row, action, fields, scope['actor'])
            elif action == 'test':
                state, attempt = add_test(db, row, scope['actor'], fields, files)
                db.execute('UPDATE own_lots SET qc=?,qc_by=? WHERE quality_lot_id=?',
                           (fields['result'], scope['actor'], identity))
            elif action in ('allocate', 'unallocate'):
                state = row['status']
                note = allocate_material(db, row, fields, scope['actor'], remove=action == 'unallocate')
            elif action in ('start', 'finish'):
                state, note = change_production(db, row, action, fields, scope['actor'])
            elif action == 'allow_source':
                if fields.get('review') != str(row['source_block']):
                    raise ValueError('Phiên bản tạm dừng nguồn cung đã thay đổi. Kiểm tra lại trước khi duyệt.')
                state = row['status']
                note = f'Nguồn cung V{row["source_version"]} · Hồ sơ #{row["source_block"]} · {note}'
            elif action in ('release', 'release_finished'):
                if row['expires_on'] < today():
                    raise ValueError('Lô đã hết hạn sử dụng.')
                if action == 'release_finished':
                    check_inputs(db, identity)
                    db.execute('UPDATE own_lots SET qa_by=? WHERE quality_lot_id=? AND qc=?',
                               (scope['actor'], identity, 'pass'))
                state = 'released'
            else:
                state = {'review': 'reviewed', 'retest': 'retest', 'reject': 'rejected', 'hold': 'held'}[action]
                if action in ('hold', 'retest', 'reject'):
                    db.execute('UPDATE own_lots SET qa_by=NULL WHERE quality_lot_id=?', (identity,))
                if action == 'hold' and row['material_lot_id']:
                    hold_linked_outputs(db, row, scope['actor'])
            db.execute('UPDATE quality_lots SET status=?,revision=revision+1 WHERE id=?', (state, identity))
            event = record_event(db, identity, attempt, action, scope['actor'], note)
            if action == 'allow_source':
                db.execute('INSERT INTO quality_source_clearances(review_id,lot_id,revision,event_id) VALUES (?,?,?,?)',
                           (row['source_block'],identity,row['revision']+1,event))
    except sqlite3.IntegrityError as error:
        if 'work_records.module, work_records.code' in str(error):
            raise ValueError('Mã hồ sơ QC đã có. Chọn mã khác.') from error
        raise


def attempts(db, row):
    return db.execute("""SELECT id,number,result,conclusion,author,created_at FROM qc_attempts
                         WHERE record_id=? ORDER BY number DESC""", (row['qc_record_id'],))


def history(db, identity):
    return db.execute("""
        SELECT e.action,e.actor,e.note,e.happened,a.number,coalesce(nullif(u.full_name,''),e.actor)
        FROM quality_lot_events e JOIN users u ON u.username=e.actor
        LEFT JOIN qc_attempts a ON a.id=e.attempt_id
        WHERE e.lot_id=? ORDER BY e.id DESC
    """, (identity,))


def evidence(db, identity, file):
    return db.execute("""SELECT f.name,f.data FROM quality_lots q JOIN qc_files f ON f.record_id=q.qc_record_id
                         WHERE q.id=? AND f.id=?""", (identity, file)).fetchone()


def ready_lots(db, rows):
    """Bulk equivalent of check_inputs for queue display only. Writes always recheck under lock."""
    pending = {r['id']: r['spec_state'] for r in rows if r['status'] == 'pending'
               and r['spec_state'] in (None, 'approved') and r['allocated']}
    if not pending:
        return set()
    used, valid = {}, set(pending)
    current = today()
    for lot, material, qty, status, expiry, blocked in db.execute("""
            SELECT x.lot_id,r.material_id,x.quantity,q.status,r.expiry,
                   EXISTS(SELECT 1 FROM quality_source_blocks b WHERE b.lot_id=q.id)
            FROM quality_lots p
            JOIN quality_material_use x ON x.lot_id=p.id
            JOIN quality_lots q ON q.id=x.material_id JOIN material_lots r ON r.id=q.material_lot_id
            WHERE p.status='pending'"""):
        if lot in valid:
            if blocked or status != 'released' or expiry < current:
                valid.discard(lot)
            key = (lot, material)
            used[key] = used.get(key, 0) + Decimal(qty)
    checked = {key for key, state in pending.items() if state is None}
    for lot, material, qty in db.execute("""
            SELECT i.lot_id,i.material,i.required FROM quality_lots p
            JOIN quality_spec_items i ON i.lot_id=p.id
            WHERE p.status='pending' AND i.version=(SELECT max(s.version) FROM quality_specs s WHERE s.lot_id=p.id)"""):
        if lot in valid:
            checked.add(lot)
            if used.get((lot, material)) != Decimal(qty):
                valid.discard(lot)
    return valid & checked


def next_step(scope, row, ready):
    actions = actions_for(scope, row)
    if 'allow_source' in actions:
        return 'Rà soát lô có nguồn tạm dừng'
    if row['status'] == 'pending':
        if 'spec_sign' in actions:
            return 'Duyệt định mức lô'
        if row['spec_state'] == 'draft' and 'spec_line' in actions:
            return 'Lập định mức lô'
        if (row['spec_state'] == 'approved' or row['allocated']) and row['id'] not in ready:
            return 'Kiểm tra và cấp đủ vật tư' if 'allocate' in actions else ''
        if row['allocated'] and 'start' in actions:
            return 'Bắt đầu sản xuất'
        return 'Cấp nguyên liệu cho lô' if not row['allocated'] and 'allocate' in actions else ''
    if row['status'] == 'running':
        return NEXT_STEP['running'] if 'finish' in actions else ''
    if any(action != 'hold' for action in actions):
        return NEXT_STEP.get(row['status'], '')
    return ''


def queue(db, scope):
    if can_view(scope):
        rows = list(record_rows(db, actionable=True))
        ready = ready_lots(db, rows)
        for row in rows:
            if step := next_step(scope, row, ready):
                item = (f'{URL}/{row["id"]}', f'{row["code"]} · {row["title"]}', step, '')
                decision = {'spec_sign', 'review', 'release', 'release_finished', 'retest', 'reject', 'allow_source'}.intersection(actions_for(scope, row))
                yield DecisionAction(*item) if decision else item


def risks(db):
    return [(f'{URL}/{row["id"]}', f'{row["code"]} · {row["title"]}', state_label(row), '')
            for row in record_rows(db, risk_only=True)]


def notices(db, scope):
    if not can_view(scope):
        return
    rows = list(record_rows(db, unread_by=scope['actor'], actionable=not scope['warehouse']))
    ready = ready_lots(db, rows)
    for row in rows:
        event, identity = row['event_id'], row['id']
        step = next_step(scope, row, ready)
        if step or (scope['warehouse'] and row['status'] in ('released', 'rejected', 'held')):
            yield event, identity, row['code'], row['title'], step or state_label(row)


def mark_notices(db, scope, event=None):
    selected = [(item, identity) for item, identity, *_ in notices(db, scope) if event is None or event == item]
    db.executemany('INSERT OR IGNORE INTO quality_lot_reads VALUES (?,?)', [(item, scope['actor']) for item, _ in selected])
    return selected[0][1] if event is not None and selected else None
