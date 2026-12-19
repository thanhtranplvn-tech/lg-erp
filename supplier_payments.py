import attachment_store
import re
import sqlite3
from datetime import date

from auth import is_ceo
from leave_requests import review_scope
from records import field, validated_attachment


URL = '/supplier-payments'
POST_URL = '/records/supplier-payments'
STATES = {'hr': 'Chờ Trưởng phòng KT–NS', 'ceo': 'Chờ Tổng giám đốc', 'approved': 'Đã duyệt · Chờ chi',
          'paid': 'Đã xác nhận chi', 'returned': 'Cần bổ sung', 'rejected': 'Từ chối'}
ACTIONS = {'submit': 'Gửi đề nghị', 'resubmit': 'Gửi lại', 'review': 'Duyệt và trình Tổng giám đốc',
           'approve': 'Duyệt chi', 'return': 'Yêu cầu bổ sung', 'reject': 'Từ chối', 'pay': 'Xác nhận đã chi'}
RESERVED = "('hr','ceo','approved','paid')"
BASE = """SELECT p.*,o.supplier,o.doc_ref,o.total,o.budget,o.procurement,s.name AS supplier_name
          FROM supplier_payment_requests p JOIN supplier_obligations o ON o.id=p.obligation
          JOIN suppliers s ON s.id=o.supplier"""


def initialize_supplier_payments(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS supplier_obligations (
            id INTEGER PRIMARY KEY, supplier INTEGER NOT NULL REFERENCES suppliers(id),
            doc_ref TEXT NOT NULL, doc_key TEXT NOT NULL, total INTEGER NOT NULL CHECK(total>0),
            budget INTEGER REFERENCES purchase_budgets(id) ON DELETE SET NULL,
            procurement INTEGER REFERENCES procurement_requests(id), UNIQUE(supplier,doc_key)
        );
        CREATE TABLE IF NOT EXISTS supplier_payment_requests (
            id INTEGER PRIMARY KEY, obligation INTEGER NOT NULL REFERENCES supplier_obligations(id),
            creator TEXT NOT NULL REFERENCES users(username), amount INTEGER NOT NULL CHECK(amount>0), due TEXT NOT NULL,
            reason TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
            paid_on TEXT, payment_ref TEXT
        );
        CREATE INDEX IF NOT EXISTS supplier_payment_obligation ON supplier_payment_requests(obligation,state);
        CREATE INDEX IF NOT EXISTS supplier_payment_queue ON supplier_payment_requests(state,due);
        CREATE TABLE IF NOT EXISTS supplier_payment_events (
            id INTEGER PRIMARY KEY, request INTEGER NOT NULL REFERENCES supplier_payment_requests(id),
            actor TEXT NOT NULL REFERENCES users(username), action TEXT NOT NULL, note TEXT NOT NULL,
            name TEXT, data BLOB, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS supplier_payment_history ON supplier_payment_events(request,id);
        CREATE TABLE IF NOT EXISTS supplier_payment_reads (
            event INTEGER NOT NULL REFERENCES supplier_payment_events(id), username TEXT NOT NULL REFERENCES users(username),
            PRIMARY KEY(event,username)
        );
    """)


def payment_scope(user, allowed):
    finance = user[4] == 'finance-hr' and 'finance' in allowed
    return {'actor': user[0], 'finance': finance, 'head': review_scope(user)[0] == 'hr', 'ceo': is_ceo(user),
            'admin': user[1] == 'admin'}


def can_view(scope):
    return any(scope[key] for key in ('finance', 'head', 'ceo', 'admin'))


def actions_for(scope, row):
    if scope['actor'] == row['creator']:
        return ('resubmit',) if row['state'] == 'returned' and scope['finance'] else (
            ('pay',) if row['state'] == 'approved' and scope['finance'] else ())
    if row['state'] == 'hr' and scope['head']:
        return ('review', 'return')
    if row['state'] == 'ceo' and scope['ceo']:
        return ('approve', 'return', 'reject')
    if row['state'] == 'approved' and scope['finance']:
        return ('pay',)
    return ()


def has_payment_reviewer(db, row):
    stage = row['state']
    team = {'hr': 'finance-hr', 'ceo': 'management'}.get(stage)
    if team is None:
        return True
    reviewers = db.execute("""SELECT username,role,modules,full_name,department,position FROM users
                              WHERE active=1 AND department=? AND username<>?""", (team, row['creator']))
    return any(review_scope(user)[0] == stage for user in reviewers)


def payment_rows(db, identity=None):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    if identity:
        return cursor.execute(BASE + ' WHERE p.id=?', (identity,)).fetchone()
    return cursor.execute(BASE + ' ORDER BY p.id DESC').fetchall()


def obligation_summary(db, identity, *, exclude=None):
    return db.execute(f"""SELECT coalesce(sum(CASE WHEN state='paid' THEN amount END),0),
                              coalesce(sum(CASE WHEN state IN {RESERVED} THEN amount END),0)
                           FROM supplier_payment_requests WHERE obligation=? AND id IS NOT ?""", (identity, exclude)).fetchone()


def money_value(value, label):
    if not re.fullmatch(r'[1-9][0-9]{0,13}', value):
        raise ValueError(f'{label} phải là số nguyên dương, tính bằng đồng.')
    return int(value)


def read_date(value, label):
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError(f'{label} không hợp lệ.') from error


def read_id(value):
    if not value:
        return None
    if not re.fullmatch(r'[1-9][0-9]{0,17}', value):
        raise ValueError('Mã liên kết không hợp lệ.')
    return int(value)


def create_obligation(db, fields):
    supplier, budget, procurement = (read_id(fields.get(key, '')) for key in ('supplier', 'budget', 'procurement'))
    if procurement:
        source = db.execute("""SELECT supplier,budget,route FROM procurement_requests
                               WHERE id=? AND state IN ('approved','execution','acceptance','settlement','closed')""",
                            (procurement,)).fetchone()
        if source and source[2] == 'direct':
            raise ValueError('Khoản chi trực tiếp được xác nhận trên chính hồ sơ đề xuất.')
        if not source or not source[0] or supplier != source[0] or (budget and budget != source[1]):
            raise ValueError('Đề xuất mua/sửa phải đã duyệt và có cùng nhà cung cấp với đề nghị chi.')
        budget = source[1]
    if not db.execute('SELECT 1 FROM suppliers WHERE id=?', (supplier,)).fetchone():
        raise ValueError('Chọn nhà cung cấp hợp lệ.')
    if budget and not db.execute('SELECT 1 FROM purchase_budget_suppliers WHERE budget_id=? AND supplier_ref=?',
                                 (budget, supplier)).fetchone():
        raise ValueError('Hồ sơ dự chi không có nhà cung cấp đã chọn.')
    doc_ref = field(fields, 'doc_ref', 120, required=True)
    key = ' '.join(doc_ref.casefold().split())
    total = money_value(fields.get('total', ''), 'Tổng giá trị chứng từ')
    existing = db.execute('SELECT id,total,budget,procurement FROM supplier_obligations WHERE supplier=? AND doc_key=?',
                          (supplier, key)).fetchone()
    if existing:
        if total != existing[1] or (budget and budget != existing[2]) or (procurement and procurement != existing[3]):
            raise ValueError('Chứng từ đã có hồ sơ. Mở hồ sơ để tạo đợt thanh toán tiếp theo.')
        return existing[0]
    return db.execute('INSERT INTO supplier_obligations(supplier,doc_ref,doc_key,total,budget,procurement) VALUES (?,?,?,?,?,?)',
                      (supplier, doc_ref, key, total, budget, procurement)).lastrowid


def verify_balance(db, obligation, amount, identity=None):
    available = db.execute('SELECT total FROM supplier_obligations WHERE id=?', (obligation,)).fetchone()[0]
    _, reserved = obligation_summary(db, obligation, exclude=identity)
    if amount > available - reserved:
        raise ValueError('Số tiền vượt phần còn được đề nghị chi của chứng từ, kể cả các đợt đang chờ duyệt.')


def save_payment(db, scope, identity, fields, attachment, current):
    if not can_view(scope):
        raise PermissionError
    actor, action = scope['actor'], fields.get('action', '')
    filename, data = validated_attachment(attachment)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not identity:
            if not scope['finance'] or action != 'submit':
                raise PermissionError
            obligation = read_id(fields.get('obligation', ''))
            if obligation and not db.execute('SELECT 1 FROM supplier_obligations WHERE id=?', (obligation,)).fetchone():
                raise ValueError('Không tìm thấy chứng từ cần thanh toán.')
            obligation = obligation or create_obligation(db, fields)
            amount = money_value(fields.get('amount', ''), 'Số tiền đề nghị')
            verify_balance(db, obligation, amount)
            due = read_date(fields.get('due', ''), 'Hạn thanh toán')
            reason = field(fields, 'reason', 1500, required=True)
            state = 'ceo' if scope['head'] else 'hr'
            identity = db.execute("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                                     VALUES (?,?,?,?,?,?)""", (obligation, actor, amount, due, reason, state)).lastrowid
            note = reason
        else:
            row = payment_rows(db, identity)
            if not row or action not in actions_for(scope, row):
                raise PermissionError
            if str(row['revision']) != fields.get('revision'):
                raise ValueError('Đề nghị đã thay đổi. Tải lại trang trước khi xử lý.')
            note = field(fields, 'note', 1500, required=action in ('return', 'reject'))
            if action == 'resubmit':
                amount = money_value(fields.get('amount', ''), 'Số tiền đề nghị')
                verify_balance(db, row['obligation'], amount, identity)
                due = read_date(fields.get('due', ''), 'Hạn thanh toán')
                note = field(fields, 'reason', 1500, required=True)
                db.execute('UPDATE supplier_payment_requests SET amount=?,due=?,reason=? WHERE id=?', (amount, due, note, identity))
                state = 'ceo' if scope['head'] else 'hr'
            else:
                state = {'review': 'ceo', 'approve': 'approved', 'return': 'returned', 'reject': 'rejected', 'pay': 'paid'}[action]
                if action == 'pay':
                    paid_on = read_date(fields.get('paid_on', ''), 'Ngày thanh toán')
                    if paid_on > current:
                        raise ValueError('Ngày thanh toán không thể ở tương lai.')
                    reference = field(fields, 'payment_ref', 120, required=True)
                    if db.execute("""SELECT 1 FROM supplier_payment_requests WHERE obligation=? AND payment_ref=? COLLATE NOCASE
                                     AND id<>?""", (row['obligation'], reference, identity)).fetchone():
                        raise ValueError('Mã giao dịch này đã được dùng cho chứng từ.')
                    db.execute('UPDATE supplier_payment_requests SET paid_on=?,payment_ref=? WHERE id=?', (paid_on, reference, identity))
                    note = f'{paid_on} · {reference}\n{note}'.strip()
            db.execute('UPDATE supplier_payment_requests SET state=?,revision=revision+1 WHERE id=?', (state, identity))
        db.execute('INSERT INTO supplier_payment_events(request,actor,action,note,name,data) VALUES (?,?,?,?,?,?)',
                   (identity, actor, action, note, filename, attachment_store.put(db, data)))
        return identity


def payment_queue(db, scope):
    if not can_view(scope):
        return []
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(BASE + """
        WHERE (:finance AND (p.state='approved' OR (p.state='returned' AND p.creator=:actor)))
        OR (p.creator<>:actor AND ((:head AND p.state='hr') OR (:ceo AND p.state='ceo')))
    """, scope).fetchall()


def payment_notices(db, scope, event=None):
    if not can_view(scope):
        return []
    return db.execute("""
        SELECT e.id,p.id,s.name,p.state FROM supplier_payment_requests p JOIN supplier_obligations o ON o.id=p.obligation
        JOIN suppliers s ON s.id=o.supplier JOIN supplier_payment_events e ON e.id=(
            SELECT max(i.id) FROM supplier_payment_events i WHERE i.request=p.id)
        WHERE e.actor<>:actor AND (:event IS NULL OR e.id=:event) AND (
            p.creator=:actor OR (:head AND p.state='hr') OR (:ceo AND p.state='ceo') OR (:finance AND p.state='approved'))
          AND NOT EXISTS(SELECT 1 FROM supplier_payment_reads r WHERE r.event=e.id AND r.username=:actor)
        ORDER BY e.id DESC
    """, dict(scope, event=event)).fetchall()


def read_payment_notices(db, scope, event=None):
    if not can_view(scope):
        return None
    rows = payment_notices(db, scope, event)
    with db:
        db.executemany('INSERT OR IGNORE INTO supplier_payment_reads VALUES (?,?)', [(row[0], scope['actor']) for row in rows])
    if event is not None:
        target = db.execute('SELECT request FROM supplier_payment_events WHERE id=?', (event,)).fetchone()
        return target[0] if target else None
    return None
