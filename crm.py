import re
import sqlite3
import unicodedata


STAGES = {
    'new': 'Mới tiếp nhận',
    'preparing': 'Chuẩn bị báo giá',
    'quoted': 'Đã gửi báo giá',
    'awaiting_deposit': 'Chờ cọc làm mẫu',
    'deposit_received': 'Đã nhận cọc',
    'sampling': 'Đang làm mẫu',
    'sample_sent': 'Đã gửi mẫu / chờ phản hồi',
    'sample_approved': 'Đã chốt mẫu / chờ ký',
    'contracted': 'Đã ký hợp đồng sản xuất',
    'paused': 'Tạm dừng',
    'lost': 'Không thành công',
}
MARKETS = {'domestic': 'Trong nước', 'export': 'Quốc tế'}
ORDER_TYPES = {'new': 'Đơn mới', 'repeat': 'Đặt lại', 'changed': 'Có thay đổi'}


def initialize(db):
    db.execute('PRAGMA foreign_keys = ON')
    db.executescript("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT UNIQUE,
            email TEXT UNIQUE,
            tax_code TEXT UNIQUE,
            address TEXT
        );
        CREATE TABLE IF NOT EXISTS opportunities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            product TEXT NOT NULL,
            stage TEXT NOT NULL,
            market TEXT NOT NULL,
            order_type TEXT NOT NULL,
            follow_up TEXT,
            lost_reason TEXT
        );
        CREATE TABLE IF NOT EXISTS customer_owner_events (
            id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
            previous_owner TEXT, next_owner TEXT NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, seen INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS customer_owner_history ON customer_owner_events(customer_id,id);
        CREATE INDEX IF NOT EXISTS customer_owner_inbox ON customer_owner_events(next_owner,seen,id);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = {column[1] for column in db.execute('PRAGMA table_info(customers)')}
        if 'address' not in columns:
            db.execute('ALTER TABLE customers ADD COLUMN address TEXT')
        if 'created_by' not in columns:
            db.execute('ALTER TABLE customers ADD COLUMN created_by TEXT')
        if 'owner' not in columns:
            db.execute('ALTER TABLE customers ADD COLUMN owner TEXT')
        columns = {column[1] for column in db.execute('PRAGMA table_info(opportunities)')}
        if 'country' not in columns:
            db.execute('ALTER TABLE opportunities ADD COLUMN country TEXT')


def clean(fields, name):
    value = fields.get(name, '').strip()
    if len(value) > 200:
        raise ValueError('Mỗi trường được nhập tối đa 200 ký tự.')
    return value


def customer_values(fields, *, require_contact):
    name = clean(fields, 'name')
    raw_phone = clean(fields, 'phone')
    phone = re.sub(r'[\s().-]', '', raw_phone)
    if phone.startswith('+84'):
        phone = '0' + phone[3:]
    email = clean(fields, 'email').casefold()
    tax_code = re.sub(r'[\s-]', '', clean(fields, 'tax_code')).upper()
    address = clean(fields, 'address')
    if not name:
        raise ValueError('Nhập tên khách hàng.')
    if require_contact and not (phone or email):
        raise ValueError('Nhập tên khách và ít nhất một số điện thoại hoặc email.')
    if raw_phone and not re.fullmatch(r'\+?[0-9]{7,15}', phone):
        raise ValueError('Số điện thoại không hợp lệ.')
    if email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('Email không hợp lệ.')
    return name, phone or None, email or None, tax_code or None, address or None


def search_text(value):
    normalized = unicodedata.normalize('NFD', str(value or '').casefold().replace('đ', 'd'))
    return ''.join(ch for ch in normalized if not unicodedata.combining(ch))


def sales_people(db):
    return dict(db.execute("""
        SELECT username, coalesce(nullif(full_name,''),username) FROM users WHERE active=1
        AND (department='sales' OR instr(',' || coalesce(modules,'') || ',', ',department_membership_sales,')>0)
        ORDER BY full_name,username
    """))


def customer_list(db, query=''):
    db.create_function('crm_search_text', 1, search_text)
    return db.execute("""
        SELECT c.id,c.name,c.phone,c.email,c.tax_code,c.address,
               coalesce(nullif(u.full_name,''),c.owner,''), c.owner
        FROM customers c LEFT JOIN users u ON u.username=c.owner
        WHERE instr(crm_search_text(printf('KH-%06d %s %s %s %s %s %s %s',
            c.id,c.name,c.phone,c.email,c.tax_code,c.address,u.full_name,c.owner)),?)>0
        ORDER BY c.id DESC
    """, (search_text(query.strip()[:160]),)).fetchall()


def handover_customer(db, identity, actor, fields):
    owner, note = clean(fields, 'owner'), fields.get('note', '').strip()
    if not note or len(note) > 1000:
        raise ValueError('Nhập lý do bàn giao từ 1 đến 1.000 ký tự.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        current = db.execute('SELECT owner FROM customers WHERE id=?', (identity,)).fetchone()
        if not current:
            raise LookupError('Không tìm thấy khách hàng.')
        if (current[0] or '') != fields.get('current_owner', ''):
            raise ValueError('Người phụ trách vừa thay đổi. Kiểm tra lại trước khi bàn giao.')
        if owner not in sales_people(db):
            raise ValueError('Chọn nhân viên Kinh doanh đang hoạt động.')
        if owner == current[0]:
            raise ValueError('Chọn người phụ trách mới.')
        db.execute('UPDATE customers SET owner=? WHERE id=?', (owner, identity))
        db.execute("""
            INSERT INTO customer_owner_events(customer_id,previous_owner,next_owner,actor,note)
            VALUES (?,?,?,?,?)
        """, (identity, current[0], owner, actor, note))
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='production_collaborators'").fetchone():
            from production_collaboration import sync_sales
            sync_sales(db, customer_id=identity, actor=actor)


def add_customer(db, fields, *, actor=None):
    values = customer_values(fields, require_contact=True)
    try:
        with db:
            cursor = db.execute(
                'INSERT INTO customers (name,phone,email,tax_code,address,created_by,owner) VALUES (?,?,?,?,?,?,?)',
                (*values, actor, actor if actor and actor in sales_people(db) else None),
            )
    except sqlite3.IntegrityError as error:
        raise ValueError('Đã có khách hàng dùng số điện thoại, email hoặc mã số thuế này.') from error
    return cursor.lastrowid


def update_customer(db, identity, fields):
    values = customer_values(fields, require_contact=False)
    try:
        with db:
            updated = db.execute("""
                UPDATE customers SET name=?,phone=?,email=?,tax_code=?,address=? WHERE id=?
            """, (*values, identity))
            if not updated.rowcount:
                raise LookupError('Không tìm thấy khách hàng.')
    except sqlite3.IntegrityError as error:
        raise ValueError('Đã có khách hàng dùng số điện thoại, email hoặc mã số thuế này.') from error


def add_opportunity(db, fields):
    customer = clean(fields, 'customer')
    product = clean(fields, 'product')
    market, country = opportunity_market(fields)
    order_type = clean(fields, 'order_type')
    if not product or order_type not in ORDER_TYPES:
        raise ValueError('Chọn thị trường, loại đơn và nhập tên sản phẩm.')
    state = opportunity_state(fields)
    with db:
        if not db.execute('SELECT id FROM customers WHERE id = ?', (customer,)).fetchone():
            raise ValueError('Chọn khách hàng có trong danh sách.')
        db.execute(
            'INSERT INTO opportunities (customer_id, product, market, order_type, stage, follow_up, lost_reason, country) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (customer, product, market, order_type, *state, country),
        )


def opportunity_market(fields):
    market = clean(fields, 'market')
    if market not in MARKETS:
        raise ValueError('Chọn thị trường hợp lệ.')
    country = clean(fields, 'country') if market == 'export' else None
    if market == 'export' and not country:
        raise ValueError('Nhập quốc gia hoặc vùng lãnh thổ cho thị trường quốc tế.')
    return market, country


def update_opportunity_market(db, fields):
    identity = clean(fields, 'id')
    market, country = opportunity_market(fields)
    with db:
        cursor = db.execute('UPDATE opportunities SET market = ?, country = ? WHERE id = ?', (market, country, identity))
        if not cursor.rowcount:
            raise ValueError('Không tìm thấy cơ hội.')


def opportunity_state(fields):
    from datetime import date

    stage = clean(fields, 'stage')
    follow_up = clean(fields, 'follow_up')
    reason = clean(fields, 'lost_reason')
    if stage not in STAGES:
        raise ValueError('Chọn trạng thái cơ hội hợp lệ.')
    if stage == 'paused' and not follow_up:
        raise ValueError('Cơ hội tạm dừng cần ngày xem lại.')
    if stage == 'lost' and not reason:
        raise ValueError('Nhập lý do cơ hội không thành công.')
    if follow_up:
        try:
            follow_up = date.fromisoformat(follow_up).isoformat()
        except ValueError as error:
            raise ValueError('Ngày xem lại không hợp lệ.') from error
    return stage, follow_up or None, reason if stage == 'lost' else None


def update_opportunity(db, fields):
    identity = clean(fields, 'id')
    state = opportunity_state(fields)
    with db:
        cursor = db.execute(
            'UPDATE opportunities SET stage = ?, follow_up = ?, lost_reason = ? WHERE id = ?',
            (*state, identity),
        )
        if not cursor.rowcount:
            raise ValueError('Không tìm thấy cơ hội.')
