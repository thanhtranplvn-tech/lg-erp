"""Customer-confirmed appointments for sent quotations and repeat order lines."""
from datetime import date, timedelta
import sqlite3

from auth import is_ceo, job_title, user_departments


def access(user, allowed):
    if user[1] == 'admin' or is_ceo(user):
        return 'manager'
    if 'sales' in user_departments(user) and {'crm', 'sales'} & set(allowed):
        return 'manager' if user[4] == 'sales' and job_title(user).startswith(('truong phong', 'giam doc')) else 'own'
    return ''


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS sales_care (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('quote','reorder')),
            source_id INTEGER NOT NULL, version INTEGER NOT NULL, customer_id INTEGER NOT NULL REFERENCES customers(id),
            product TEXT NOT NULL, owner TEXT NOT NULL, due TEXT NOT NULL, created_by TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, last_order INTEGER NOT NULL,
            result TEXT, note TEXT NOT NULL DEFAULT '', handled_by TEXT, handled_on TEXT, order_id INTEGER REFERENCES customer_pos(id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS sales_care_pending ON sales_care(kind,source_id,version) WHERE result IS NULL;
        CREATE INDEX IF NOT EXISTS sales_care_due ON sales_care(due,customer_id);
    """)


def day(value, current):
    try:
        if date.fromisoformat(value).isoformat() != value or value < current:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError('Chọn ngày hẹn từ hôm nay trở đi.') from None
    return value


def source(db, kind, identity, version):
    if kind == 'quote':
        query = """SELECT q.customer_id,v.product,coalesce(nullif(c.owner,''),q.requester)
                   FROM quotations q JOIN customers c ON c.id=q.customer_id
                   JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
                   WHERE q.id=? AND v.version=? AND q.state='sent'"""
        args = (identity, version)
    elif kind == 'reorder' and str(version) == '0':
        query = """SELECT p.customer_id,l.product,coalesce(nullif(c.owner,''),p.creator)
                   FROM customer_po_lines l JOIN customer_pos p ON l.po_id=p.id
                   JOIN customers c ON c.id=p.customer_id WHERE l.id=?"""
        args = (identity,)
    else:
        raise PermissionError
    row = db.execute(query, args).fetchone()
    if not row:
        raise PermissionError
    return row


def add(db, kind, identity, version, row, due, actor, *, last_order=None):
    customer, product, owner = row
    try:
        db.execute("""INSERT INTO sales_care(kind,source_id,version,customer_id,product,owner,due,created_by,last_order)
                      VALUES(?,?,?,?,?,?,?,?,coalesce(?,(SELECT coalesce(max(id),0) FROM customer_pos)))""",
                   (kind, identity, version, customer, product, owner, due, actor, last_order))
    except sqlite3.IntegrityError:
        if db.execute("SELECT 1 FROM sales_care WHERE kind=? AND source_id=? AND version=? AND result IS NULL",
                      (kind, identity, version)).fetchone():
            raise ValueError('Đã có lịch hẹn cho mục này. Mở lịch hiện tại để cập nhật.') from None
        raise


SELECT = """SELECT s.*,c.name AS customer,c.phone AS phone,coalesce(nullif(c.owner,''),s.owner) AS responsible
            FROM sales_care s JOIN customers c ON c.id=s.customer_id"""
OUTCOMES = {'next': 'Đã liên hệ · hẹn tiếp', 'done': 'Đã liên hệ · kết thúc', 'won': 'Đã có đơn bán hàng',
            'missed': 'Chưa liên hệ được · hẹn lại'}


def records(db, query, args):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(query, args)


def matched_order(db, row, code):
    args = [row['customer_id'], row['last_order'], code.strip()]
    if row['kind'] == 'quote':
        condition = 'l.source LIKE ?'
        args.append(f"quote:{row['source_id']}:{row['version']}:%")
    else:
        condition = """(l.source=? OR (p.previous_id=(SELECT po_id FROM customer_po_lines WHERE id=?)
                       AND trim(l.product)=trim(?) COLLATE NOCASE))"""
        args.extend([f"po:{row['source_id']}", row['source_id'], row['product']])
    result = db.execute(f"""SELECT p.id FROM customer_pos p JOIN customer_po_lines l ON l.po_id=p.id
                            WHERE p.customer_id=? AND p.id>? AND p.number=? COLLATE NOCASE AND {condition}""",
                        args).fetchone()
    if not result:
        raise ValueError('Kiểm tra mã SO mới, khách hàng và liên kết báo giá hoặc đơn gốc của sản phẩm tái đặt.')
    return result[0]


def update(db, role, actor, fields, current):
    if not role:
        raise PermissionError
    with db:
        db.execute('BEGIN IMMEDIATE')
        if fields.get('action') == 'care_schedule':
            kind, identity, version = (fields.get(key, '') for key in ('kind', 'source', 'version'))
            row = source(db, kind, identity, version)
            if role != 'manager' and actor != row[2]:
                raise PermissionError
            add(db, kind, identity, version, row, day(fields.get('care_due'), current), actor)
            return
        row = records(db, SELECT + ' WHERE s.id=?', (fields.get('appointment', ''),)).fetchone()
        if not row or role != 'manager' and actor != row['responsible']:
            raise PermissionError
        if row['result']:
            raise ValueError('Lịch hẹn này đã được cập nhật. Xem kết quả trong lịch sử.')
        result, note = fields.get('result', ''), fields.get('note', '').strip()
        if result not in OUTCOMES or len(note) > 600:
            raise ValueError('Chọn kết quả liên hệ và nhập ghi chú tối đa 600 ký tự.')
        order = matched_order(db, row, fields.get('order', '')) if result == 'won' else None
        db.execute('UPDATE sales_care SET result=?,note=?,handled_by=?,handled_on=?,order_id=? WHERE id=?',
                   (result, note, actor, current, order, row['id']))
        if result in ('next', 'missed'):
            add(db, row['kind'], row['source_id'], row['version'], (row['customer_id'], row['product'], row['responsible']),
                day(fields.get('care_due'), current), actor, last_order=row['last_order'])


def scoped(role, actor):
    return ('1=1', ()) if role == 'manager' else ("coalesce(nullif(c.owner,''),s.owner)=?", (actor,))


def desk_data(db, role, actor, current):
    where, args = scoped(role, actor)
    pending = records(db, SELECT + f' WHERE {where} AND s.result IS NULL ORDER BY s.due,s.id', args).fetchall()
    start = (date.fromisoformat(current) - timedelta(days=27)).isoformat()
    stats = db.execute(f"""SELECT count(*),coalesce(sum(s.result IN ('done','next','won') AND s.handled_on<=s.due),0)
                           FROM sales_care s JOIN customers c ON c.id=s.customer_id
                           WHERE {where} AND s.due BETWEEN ? AND ?""", (*args, start, current)).fetchone()
    wins = db.execute(f"""SELECT count(DISTINCT s.order_id) FROM sales_care s JOIN customers c ON c.id=s.customer_id
                          WHERE {where} AND s.handled_on BETWEEN ? AND ?""", (*args, start, current)).fetchone()[0]
    history = records(db, SELECT + f' WHERE {where} AND s.result IS NOT NULL ORDER BY s.handled_on DESC,s.id DESC LIMIT 20',
                      args).fetchall()
    return pending, stats, wins, history
