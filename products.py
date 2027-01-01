import re
import sqlite3
from datetime import date, datetime, timedelta, timezone

import product_catalogue
from quality import lot_key
from records import field


def initialize_products(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS own_skus (
            id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            pack TEXT NOT NULL,
            target INTEGER NOT NULL CHECK(target >= 0),
            formula_ref TEXT NOT NULL DEFAULT '',
            label_ref TEXT NOT NULL DEFAULT '',
            ra_ref TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS own_lots (
            id INTEGER PRIMARY KEY,
            sku_id INTEGER NOT NULL REFERENCES own_skus(id),
            lot TEXT NOT NULL,
            expiry TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            received_by TEXT NOT NULL,
            qc TEXT NOT NULL DEFAULT 'pending' CHECK(qc IN ('pending','pass','fail')),
            qc_by TEXT,
            qa_by TEXT,
            UNIQUE(sku_id, lot)
        );
        CREATE TABLE IF NOT EXISTS own_orders (
            id INTEGER PRIMARY KEY,
            sku_id INTEGER NOT NULL REFERENCES own_skus(id),
            customer TEXT NOT NULL,
            channel TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            price INTEGER NOT NULL CHECK(price >= 0),
            status TEXT NOT NULL DEFAULT 'reserved' CHECK(status IN ('reserved','shipped','cancelled')),
            created_by TEXT NOT NULL,
            finalized_by TEXT,
            finalized_at TEXT
        );
        CREATE TABLE IF NOT EXISTS own_allocations (
            order_id INTEGER NOT NULL REFERENCES own_orders(id),
            lot_id INTEGER NOT NULL REFERENCES own_lots(id),
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            PRIMARY KEY(order_id, lot_id)
        );
        CREATE INDEX IF NOT EXISTS own_allocations_lot ON own_allocations(lot_id);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'manufactured' not in {row[1] for row in db.execute('PRAGMA table_info(own_lots)')}:
            db.execute("ALTER TABLE own_lots ADD COLUMN manufactured TEXT NOT NULL DEFAULT ''")
        if 'quality_lot_id' not in {row[1] for row in db.execute('PRAGMA table_info(own_lots)')}:
            db.execute('ALTER TABLE own_lots ADD COLUMN quality_lot_id INTEGER')
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS own_lot_quality ON own_lots(quality_lot_id)')

    product_catalogue.initialize(db)

def today():
    return datetime.now(timezone(timedelta(hours=7))).date().isoformat()


def integer(fields, key, label, maximum, minimum=1):
    value = fields.get(key, '').strip()
    if not re.fullmatch(r'[0-9]{1,10}', value) or not minimum <= int(value) <= maximum:
        raise ValueError(f'{label} cần là số nguyên từ {minimum} đến {maximum}.')
    return int(value)


def add_sku(db, fields):
    name = field(fields, 'name', 180, required=True)
    pack = field(fields, 'pack', 120, required=True)
    target = integer(fields, 'target', 'Tồn mục tiêu', 1_000_000, 0)
    refs = [field(fields, key, 120) for key in ('formula_ref', 'label_ref', 'ra_ref')]
    with db:
        db.execute('BEGIN IMMEDIATE')
        return insert_sku(db, name, pack, target, refs)


def insert_sku(db, name, pack, target, refs):
    """Caller holds an immediate transaction and validates the product details."""
    identity = db.execute('SELECT COALESCE(MAX(id),0)+1 FROM own_skus').fetchone()[0]
    while True:
        code = f'LG-{identity:06d}'
        saved = db.execute("""
            INSERT INTO own_skus(id,sku,name,pack,target,formula_ref,label_ref,ra_ref)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(sku) DO NOTHING
        """, (identity, code, name, pack, target, *refs))
        if saved.rowcount:
            return identity
        identity += 1


def input_sku(db, fields):
    sku = integer(fields, 'sku_id', 'Mã SKU nội bộ', 1_000_000_000)
    if not db.execute('SELECT 1 FROM own_skus WHERE id = ?', (sku,)).fetchone():
        raise ValueError('Không tìm thấy SKU.')
    return sku


def lot_dates(manufactured, expiry):
    dates = []
    for value, label in ((manufactured, 'Ngày sản xuất'), (expiry, 'Hạn sử dụng')):
        try:
            parsed = date.fromisoformat(value.strip()).isoformat()
        except ValueError:
            raise ValueError(f'{label} không hợp lệ.') from None
        dates.append(parsed)
    if dates[0] > today():
        raise ValueError('Ngày sản xuất không thể ở tương lai.')
    if dates[1] < dates[0]:
        raise ValueError('Hạn sử dụng phải từ ngày sản xuất trở đi.')
    return tuple(dates)


def add_lot(db, fields, actor):
    sku = input_sku(db, fields)
    lot = field(fields, 'lot', 80, required=True).upper()
    quantity = integer(fields, 'quantity', 'Số lượng nhập', 1_000_000)
    manufactured, expiry = lot_dates(fields.get('manufactured', ''), fields.get('expiry', ''))
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            quality_schema = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='quality_lots'").fetchone()
            if quality_schema and db.execute('SELECT 1 FROM quality_lots WHERE own_sku_id=? AND own_lot_key=?',
                                             (sku, lot_key(lot))).fetchone():
                raise ValueError('Lô đã có trên lệnh sản xuất. Sản xuất ghi nhận lô từ hồ sơ chất lượng.')
            saved = db.execute("""
                INSERT INTO own_lots(sku_id,lot,manufactured,expiry,quantity,received_by)
                VALUES (?,?,?,?,?,?) ON CONFLICT(sku_id,lot) DO NOTHING
            """, (sku, lot, manufactured, expiry, quantity, actor))
            if not saved.rowcount:
                raise ValueError('SKU này đã có mã lô vừa nhập.')
            return saved.lastrowid
    except sqlite3.IntegrityError as error:
        if str(error) == 'quality_managed_own_lot':
            raise ValueError('Lô đã có trên lệnh sản xuất. Sản xuất ghi nhận lô từ hồ sơ chất lượng.') from error
        raise


def fill_lot_manufactured(db, sku, identity, value):
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("SELECT expiry FROM own_lots WHERE id=? AND sku_id=? AND manufactured=''",
                         (identity, sku)).fetchone()
        if not row:
            raise ValueError('Không tìm thấy lô cần bổ sung ngày sản xuất.')
        manufactured, _ = lot_dates(value, row[0])
        db.execute('UPDATE own_lots SET manufactured=? WHERE id=?', (manufactured, identity))


def confirm_lot(db, lot_id, decision, actor, *, sku=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        lot = db.execute('SELECT sku_id,quality_lot_id FROM own_lots WHERE id=?', (lot_id,)).fetchone()
        if not lot or (sku is not None and sku != lot[0]):
            raise ValueError('Không tìm thấy lô thuộc SKU này.')
        if lot[1]:
            raise ValueError('Mở hồ sơ chất lượng của lô để ghi kết quả hoặc duyệt xuất xưởng.')
        if decision == 'release':
            saved = db.execute("""
                UPDATE own_lots SET qa_by = ?
                WHERE id = ? AND qc = 'pass' AND qa_by IS NULL AND expiry >= ?
            """, (actor, lot_id, today()))
        elif decision in ('pass', 'fail'):
            saved = db.execute("""
                UPDATE own_lots SET qc = ?, qc_by = ? WHERE id = ? AND qc = 'pending'
            """, (decision, actor, lot_id))
        else:
            raise ValueError('Quyết định chất lượng không hợp lệ.')
        if not saved.rowcount:
            raise ValueError('Lô đã xử lý, đã hết hạn, hoặc chưa đủ điều kiện.')


LOT_BALANCES = """
    WITH balances AS (
        SELECT l.*, l.quantity - COALESCE(SUM(CASE WHEN o.status = 'shipped' THEN a.quantity END), 0) AS on_hand,
               COALESCE(SUM(CASE WHEN o.status = 'reserved' THEN a.quantity END), 0) AS held
        FROM own_lots l LEFT JOIN own_allocations a ON a.lot_id = l.id
        LEFT JOIN own_orders o ON o.id = a.order_id GROUP BY l.id
    )
"""


def stock(db):
    current = today()
    near_expiry = (date.fromisoformat(current) + timedelta(days=60)).isoformat()
    return db.execute(LOT_BALANCES + """
        SELECT s.id, s.sku, s.name, s.pack, COALESCE(SUM(b.on_hand), 0), COALESCE(SUM(b.held), 0),
               COALESCE(SUM(CASE WHEN b.qa_by IS NOT NULL AND b.expiry >= ? THEN b.on_hand - b.held END), 0) AS available,
               MAX(0, s.target - COALESCE(SUM(CASE WHEN b.qa_by IS NOT NULL AND b.expiry >= ? THEN b.on_hand - b.held END), 0)),
               COALESCE((SELECT SUM(o.quantity * o.price) FROM own_orders o
                         WHERE o.sku_id = s.id AND o.status = 'shipped'), 0),
               COALESCE(SUM(CASE WHEN b.on_hand > 0 AND b.expiry BETWEEN ? AND ? THEN b.on_hand END), 0)
        FROM own_skus s LEFT JOIN balances b ON b.sku_id = s.id
        GROUP BY s.id ORDER BY s.sku
    """, (current, current, current, near_expiry)).fetchall()


def lots(db, sku):
    return db.execute(LOT_BALANCES + """
        SELECT id, lot, expiry, on_hand, held, qc, qc_by, qa_by, received_by, manufactured
        FROM balances WHERE sku_id = ? ORDER BY expiry, id
    """, (sku,)).fetchall()


def reserve_order(db, fields, actor):
    sku = input_sku(db, fields)
    customer = field(fields, 'customer', 180, required=True)
    channel = field(fields, 'channel', 100, required=True)
    quantity = integer(fields, 'quantity', 'Số lượng bán', 1_000_000)
    price = integer(fields, 'price', 'Đơn giá sau chiết khấu', 1_000_000_000, 0)
    with db:
        db.execute('BEGIN IMMEDIATE')
        allocations = []
        remaining = quantity
        for lot_id, _, expiry, on_hand, held, _, _, qa_by, _, _ in lots(db, sku):
            if qa_by and expiry >= today() and on_hand > held and remaining:
                assigned = min(remaining, on_hand - held)
                allocations.append((lot_id, assigned))
                remaining -= assigned
        if remaining:
            raise ValueError('Tồn có thể bán không đủ để giữ hàng cho đơn này.')
        order = db.execute("""
            INSERT INTO own_orders(sku_id,customer,channel,quantity,price,created_by)
            VALUES (?,?,?,?,?,?)
        """, (sku, customer, channel, quantity, price, actor)).lastrowid
        db.executemany('INSERT INTO own_allocations VALUES (?,?,?)', [(order, *row) for row in allocations])
        return order


def ship_order(db, order, actor, *, sku=None):
    with db:
        shipped = db.execute("""
            UPDATE own_orders SET status = 'shipped', finalized_by = ?, finalized_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'reserved' AND (? IS NULL OR sku_id=?)
              AND EXISTS (SELECT 1 FROM own_allocations WHERE order_id = own_orders.id)
              AND NOT EXISTS (
                SELECT 1 FROM own_allocations a JOIN own_lots l ON l.id = a.lot_id
                WHERE a.order_id = own_orders.id AND (l.expiry < ? OR l.qa_by IS NULL)
              )
        """, (actor, order, sku, sku, today()))
        if not shipped.rowcount:
            raise ValueError('Đơn đã xử lý hoặc có lô chưa đủ điều kiện giao.')


def cancel_order(db, order, actor, *, sku=None):
    with db:
        saved = db.execute("""
            UPDATE own_orders SET status = 'cancelled', finalized_by = ?, finalized_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'reserved' AND (? IS NULL OR sku_id=?)
        """, (actor, order, sku, sku))
        if not saved.rowcount:
            raise ValueError('Chỉ hủy được đơn đang giữ hàng.')
