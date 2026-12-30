import attachment_store
import json
import re
import sqlite3
from datetime import date
from hashlib import sha256

from auth import is_ceo
from leave_requests import review_scope
from procurement_requests import money, request_row
from records import field, validated_attachment


URL = '/supplier-payments'
POST_URL = '/records/supplier-payments'
STATES = {'hr': 'Chờ Trưởng phòng KT–NS', 'ceo': 'Chờ Tổng giám đốc', 'approved': 'Đã duyệt · Chờ chi',
          'paid': 'Đã xác nhận chi', 'returned': 'Cần bổ sung', 'rejected': 'Từ chối',
          'edit_review': 'Chờ Trưởng phòng duyệt sửa', 'void_review': 'Chờ Trưởng phòng duyệt xóa',
          'voided': 'Đã xóa · Lưu lịch sử'}
ACTIONS = {'submit': 'Gửi đề nghị', 'resubmit': 'Gửi lại', 'review': 'Duyệt và trình Tổng giám đốc',
           'approve': 'Duyệt chi', 'return': 'Yêu cầu bổ sung', 'reject': 'Từ chối', 'pay': 'Xác nhận đã chi',
           'reopen': 'Trình Tổng giám đốc duyệt lại',
           'edit': 'Đề nghị sửa', 'void': 'Đề nghị xóa', 'approve_edit': 'Duyệt sửa và trình Tổng giám đốc',
           'approve_void': 'Duyệt xóa', 'decline_change': 'Không duyệt thay đổi', 'withdraw_change': 'Rút đề nghị thay đổi'}
CHANGE_STATES = ('edit_review', 'void_review')
REVIEW_STATES = ('hr', 'ceo', *CHANGE_STATES)
RESERVED = "('hr','ceo','approved','paid','edit_review','void_review')"
APPROVED_PROPOSAL = ('approved', 'execution', 'acceptance', 'settlement', 'closed')
BASE = """SELECT p.*,o.supplier,o.doc_ref,o.total,o.budget,o.procurement,s.name AS supplier_name,
                 e.actor AS last_actor,e.id AS last_event
          FROM supplier_payment_requests p JOIN supplier_obligations o ON o.id=p.obligation
          JOIN suppliers s ON s.id=o.supplier
          LEFT JOIN supplier_payment_events e ON e.id=(SELECT max(id) FROM supplier_payment_events WHERE request=p.id)"""


def initialize_supplier_payments(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS supplier_obligations (
            id INTEGER PRIMARY KEY, supplier INTEGER NOT NULL REFERENCES suppliers(id),
            doc_ref TEXT NOT NULL, doc_key TEXT NOT NULL, total INTEGER NOT NULL CHECK(total>0),
            budget INTEGER REFERENCES purchase_budgets(id) ON DELETE SET NULL,
            procurement INTEGER REFERENCES procurement_requests(id), UNIQUE(supplier,doc_key)
        );
        CREATE INDEX IF NOT EXISTS supplier_obligation_procurement ON supplier_obligations(procurement);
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
        CREATE TABLE IF NOT EXISTS supplier_payment_audits (
            event INTEGER PRIMARY KEY REFERENCES supplier_payment_events(id),
            before_json TEXT, after_json TEXT NOT NULL, proposal_json TEXT
        );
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
    actor, state = scope['actor'], row['state']
    if state in CHANGE_STATES:
        if actor == row['last_actor']:
            return ('withdraw_change',) if scope['finance'] else ()
        if scope['head']:
            return ('approve_edit' if state == 'edit_review' else 'approve_void', 'decline_change')
        return ()
    if state == 'returned' and actor == row['creator'] and scope['finance']:
        return ('resubmit',)
    actions = ()
    if actor != row['creator']:
        if state == 'hr' and scope['head']:
            actions = ('review', 'return')
        if state == 'ceo' and scope['ceo']:
            actions = ('approve', 'return', 'reject')
    if scope['finance'] and state in ('hr', 'ceo', 'approved'):
        if state == 'approved':
            actions += ('pay', 'reopen') if row['procurement'] else ('pay',)
        return actions + ('edit', 'void')
    return actions


def has_payment_reviewer(db, row):
    change = row['state'] in CHANGE_STATES
    stage = 'hr' if change else row['state']
    team = {'hr': 'finance-hr', 'ceo': 'management'}.get(stage)
    if team is None:
        return True
    originator = row['last_actor'] if change else row['creator']
    reviewers = db.execute("""SELECT username,role,modules,full_name,department,position FROM users
                              WHERE active=1 AND department=? AND username<>?""", (team, originator))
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
        source = request_row(db, procurement)
        if source and source['state'] in APPROVED_PROPOSAL and source['route'] == 'direct':
            raise ValueError('Khoản chi trực tiếp được xác nhận trên chính hồ sơ đề xuất.')
        if (not source or source['state'] not in APPROVED_PROPOSAL or not source['supplier']
                or supplier != source['supplier'] or (budget and budget != source['budget'])):
            raise ValueError('Đề xuất mua/sửa phải đã duyệt và có cùng nhà cung cấp với đề nghị chi.')
        budget = source['budget']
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


def proposal_totals(db, proposal, exclude):
    # Keep an approved installment committed while an edit or void still awaits review.
    return db.execute("""
        SELECT coalesce(sum(CASE WHEN p.state='paid' THEN p.amount END),0),
               coalesce(sum(CASE WHEN p.state<>'paid' THEN p.amount END),0)
        FROM supplier_obligations o JOIN supplier_payment_requests p ON p.obligation=o.id
        WHERE o.procurement=? AND p.id<>? AND (p.state IN ('approved','paid')
            OR (p.state IN ('edit_review','void_review') AND (
                SELECT json_extract(a.before_json,'$.state') FROM supplier_payment_events e
                JOIN supplier_payment_audits a ON a.event=e.id
                WHERE e.request=p.id ORDER BY e.id DESC LIMIT 1
            )='approved'))
    """, (proposal, exclude)).fetchone()


def approval_changed(db, identity, source, approved_at):
    approval = db.execute("""SELECT e.created,a.after_json FROM supplier_payment_events e
                             LEFT JOIN supplier_payment_audits a ON a.event=e.id
                             WHERE e.request=? AND e.action='approve' ORDER BY e.id DESC LIMIT 1""",
                          (identity,)).fetchone()
    if not approval:
        return True
    previous = json.loads(approval[1]).get('approved_source') if approval[1] else None
    if previous is not None:
        return previous != source
    # Older approvals only recorded timestamps, not the source version.
    return bool(approved_at and approved_at > approval[0])


def proposal_check(db, row):
    """Recompute the entire proposal, counting this installment exactly once."""
    proposal = row['procurement']
    if not proposal:
        return None
    original = request_row(db, proposal)
    if not original or original['state'] not in APPROVED_PROPOSAL or original['route'] != 'standard':
        return dict(problem='Đề xuất không còn hiệu lực duyệt chi qua nhà cung cấp. Kiểm tra lại với KHVT.')
    approval = db.execute("""SELECT id,created FROM procurement_events
                             WHERE request=? AND action='approve' ORDER BY id DESC LIMIT 1""",
                          (proposal,)).fetchone()
    source = {key: original[key] for key in ('id', 'supplier', 'budget', 'estimate', 'vat')}
    source['approval'] = approval[0] if approval else None
    if source['estimate'] is None:
        return dict(problem='Đề xuất thiếu dự toán. Cần bổ sung và trình duyệt lại.')
    ceiling = source['estimate'] + (source['vat'] or 0)
    paid, committed = proposal_totals(db, proposal, row['id'])
    available = ceiling - paid - committed
    amount = row['amount']
    if row['state'] == 'edit_review':
        _, proposed, _ = pending_change(db, row)
        amount = proposed['amount']
    problem = ''
    if not source['supplier'] or source['supplier'] != row['supplier']:
        problem = 'Sai nhà cung cấp so với đề xuất. Kiểm tra phiếu cũ và lập lại theo đúng nhà cung cấp.'
    elif amount > available:
        problem = f'Tổng các đợt vượt mức duyệt {money(amount - available)}. Điều chỉnh số tiền hoặc trình lại dự toán.'
    elif row['state'] == 'approved' and approval_changed(db, row['id'], source, approval[1] if approval else None):
        problem = 'Căn cứ duyệt chi đã thay đổi hoặc chưa xác minh được. Trình Tổng giám đốc duyệt lại phiếu.'
    basis = sha256(json.dumps([source, paid, committed, amount]).encode()).hexdigest()
    return dict(problem=problem, source=source, basis=basis, ceiling=ceiling, paid=paid,
                committed=committed, available=available, amount=amount)


def snapshot(row, approved_source=None):
    keys = ('id', 'revision', 'creator', 'obligation', 'supplier', 'supplier_name', 'doc_ref', 'total', 'budget',
            'procurement', 'amount', 'due', 'reason', 'state', 'paid_on', 'payment_ref')
    values = {key: row[key] for key in keys}
    if approved_source:
        values['approved_source'] = approved_source
    return json.dumps(values, ensure_ascii=False)


def pending_change(db, row):
    record = db.execute("""SELECT a.before_json,a.proposal_json,e.note FROM supplier_payment_audits a
                           JOIN supplier_payment_events e ON e.id=a.event
                           WHERE a.event=? AND e.request=?""", (row['last_event'], row['id'])).fetchone()
    if not record:
        raise ValueError('Thiếu lịch sử đề nghị thay đổi. Liên hệ quản trị viên để kiểm tra.')
    return json.loads(record[0]), json.loads(record[1]) if record[1] else None, record[2]


def payment_values(db, obligation, fields, identity=None):
    amount = money_value(fields.get('amount', ''), 'Số tiền đề nghị')
    verify_balance(db, obligation, amount, identity)
    return dict(amount=amount, due=read_date(fields.get('due', ''), 'Hạn thanh toán'),
                reason=field(fields, 'reason', 1500, required=True))


def apply_values(db, identity, values):
    db.execute('UPDATE supplier_payment_requests SET amount=:amount,due=:due,reason=:reason WHERE id=:id',
               dict(values, id=identity))


def save_payment(db, scope, identity, fields, attachment, current):
    if not can_view(scope):
        raise PermissionError
    actor, action = scope['actor'], fields.get('action', '')
    filename, data = validated_attachment(attachment)
    before = proposal = approved_source = None
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not identity:
            if not scope['finance'] or action != 'submit':
                raise PermissionError
            obligation = read_id(fields.get('obligation', ''))
            if obligation and not db.execute('SELECT 1 FROM supplier_obligations WHERE id=?', (obligation,)).fetchone():
                raise ValueError('Không tìm thấy chứng từ cần thanh toán.')
            obligation = obligation or create_obligation(db, fields)
            values = payment_values(db, obligation, fields)
            state = 'ceo' if scope['head'] else 'hr'
            identity = db.execute("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                                     VALUES (:obligation,:actor,:amount,:due,:reason,:state)""",
                                  dict(values, obligation=obligation, actor=actor, state=state)).lastrowid
            note = values['reason']
        else:
            row = payment_rows(db, identity)
            if not row or action not in actions_for(scope, row):
                raise PermissionError
            if str(row['revision']) != fields.get('revision'):
                raise ValueError('Đề nghị đã thay đổi. Tải lại trang trước khi xử lý.')
            before = snapshot(row)
            note = field(fields, 'note', 1500)
            if action in ('edit', 'void', 'decline_change', 'reject', 'return', 'withdraw_change', 'reopen') and not note:
                raise ValueError('Vui lòng ghi rõ lý do để lưu vào lịch sử xử lý.')
            if action in ('approve', 'pay') and row['procurement']:
                check = proposal_check(db, row)
                if check['problem']:
                    raise ValueError(check['problem'])
                if fields.get('proposal_basis') != check['basis']:
                    raise ValueError('Căn cứ hoặc số tiền trên đề xuất đã thay đổi. Kiểm tra lại trước khi xử lý.')
                verify_balance(db, row['obligation'], row['amount'], row['id'])
                if action == 'approve':
                    approved_source = check['source']
            if action == 'reopen':
                if not proposal_check(db, row)['problem']:
                    raise ValueError('Phiếu không còn vướng mắc. Kiểm tra lại trước khi xử lý.')
                state = 'ceo'
            elif action in ('edit', 'void'):
                # Keep the existing installment and its reservation intact until review.
                if action == 'edit':
                    values = payment_values(db, row['obligation'], fields, identity)
                    if all(row[key] == value for key, value in values.items()):
                        raise ValueError('Chưa thay đổi số tiền, hạn hoặc nội dung thanh toán.')
                    proposal = json.dumps(values, ensure_ascii=False)
                state = action + '_review'
            elif row['state'] in CHANGE_STATES:
                original, values, _ = pending_change(db, row)
                if action == 'approve_edit':
                    verify_balance(db, row['obligation'], values['amount'], identity)
                    apply_values(db, identity, values)
                    state = 'ceo'
                elif action == 'approve_void':
                    state = 'voided'
                else:
                    state = original['state']
            elif action == 'resubmit':
                values = payment_values(db, row['obligation'], fields, identity)
                apply_values(db, identity, values)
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
        event = db.execute('INSERT INTO supplier_payment_events(request,actor,action,note,name,data) VALUES (?,?,?,?,?,?)',
                           (identity, actor, action, note, filename, attachment_store.put(db, data))).lastrowid
        db.execute('INSERT INTO supplier_payment_audits(event,before_json,after_json,proposal_json) VALUES (?,?,?,?)',
                   (event, before, snapshot(payment_rows(db, identity), approved_source), proposal))
        return identity


def payment_queue(db, scope):
    if not can_view(scope):
        return []
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(BASE + """
        WHERE (:finance AND (p.state='approved' OR (p.state='returned' AND p.creator=:actor)))
        OR (:head AND p.state IN ('edit_review','void_review') AND e.actor<>:actor)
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
            p.creator=:actor OR (:head AND p.state IN ('hr','edit_review','void_review'))
            OR (:ceo AND p.state='ceo') OR (:finance AND p.state='approved')
            OR (e.action IN ('approve_edit','approve_void','decline_change') AND :actor=(
                SELECT prev.actor FROM supplier_payment_events prev WHERE prev.request=p.id AND prev.id<e.id
                ORDER BY prev.id DESC LIMIT 1)))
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
