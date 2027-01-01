"""Approval and reconciliation of customer shipments against released production lots."""
import attachment_store
import re
import sqlite3
from datetime import date

import manufacturing_orders
import delivery_control
import quality
from products import integer, today
from records import field, validated_attachment
from work_actions import DecisionAction

URL = '/deliveries'
ROUTE = re.compile(r'/deliveries(?:/(new/)?([1-9][0-9]{0,17})(?:/proof/([1-9][0-9]{0,17}))?)?')
STATES = {'qa': 'QA kiểm tra lô', 'finance': 'Kế toán kiểm tra công nợ', 'director': 'Giám đốc duyệt xuất',
          'warehouse': 'Kho xuất hàng', 'transport': 'Giao nhận bàn giao', 'reconcile': 'Kế toán đối chiếu',
          'confirm': 'Kinh doanh xác nhận', 'done': 'Đã nhận hàng', 'held': 'Tạm giữ', 'returned': 'Cần bổ sung',
          'cancelled': 'Đã hủy', 'recovered': 'Đã đối chiếu có thu hồi'}
ACTIONS = {'create': 'Đề nghị giao hàng', 'qa': 'Xác nhận đủ điều kiện', 'finance': 'Trình Giám đốc',
           'approve': 'Duyệt xuất hàng', 'except': 'Duyệt ngoại lệ công nợ', 'ship': 'Xác nhận xuất kho',
           'handover': 'Ghi nhận bàn giao', 'reconcile': 'Xác nhận đối chiếu', 'confirm': 'Ghi nhận khách nhận hàng',
           'verify_receipt': 'Đối chiếu ngày thực nhận của phiếu cũ',
           'qa_alert': 'QA yêu cầu đối chiếu sau xuất kho',
           'recover': 'Ghi nhận hàng đã thu hồi về Kho',
           'resolve_qa': 'QA chốt đối chiếu giao nhận',
           'hold': 'Tạm giữ', 'return': 'Yêu cầu bổ sung', 'resubmit': 'Bổ sung và gửi lại QA', 'cancel': 'Hủy yêu cầu'}
NEXT = {'create': 'qa', 'qa': 'finance', 'finance': 'director', 'approve': 'warehouse', 'except': 'warehouse',
        'ship': 'transport', 'handover': 'reconcile', 'reconcile': 'confirm', 'confirm': 'done',
        'hold': 'held', 'return': 'returned', 'resubmit': 'qa', 'cancel': 'cancelled'}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS deliveries (
            id INTEGER PRIMARY KEY, lot INTEGER NOT NULL REFERENCES quality_lots(id),
            author TEXT NOT NULL REFERENCES users(username), state TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1, lot_revision INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity>0), due TEXT NOT NULL,
            recipient TEXT NOT NULL, address TEXT NOT NULL, phone TEXT NOT NULL,
            contract TEXT NOT NULL DEFAULT '', amount INTEGER, paid INTEGER, overdue INTEGER,
            terms TEXT NOT NULL DEFAULT '', proof_ref TEXT NOT NULL DEFAULT '',
            dispatch_id INTEGER UNIQUE REFERENCES quality_dispatches(id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS delivery_one_open ON deliveries(lot)
            WHERE dispatch_id IS NULL AND state<>'cancelled';
        CREATE INDEX IF NOT EXISTS delivery_pending ON deliveries(state,due);
        CREATE TABLE IF NOT EXISTS delivery_history (
            id INTEGER PRIMARY KEY, delivery INTEGER NOT NULL REFERENCES deliveries(id),
            actor TEXT NOT NULL REFERENCES users(username), action TEXT NOT NULL, note TEXT NOT NULL,
            filename TEXT, data BLOB, stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS delivery_activity ON delivery_history(delivery,id);
        CREATE TABLE IF NOT EXISTS delivery_receipts (
            id INTEGER PRIMARY KEY, dispatch_id INTEGER NOT NULL REFERENCES quality_dispatches(id),
            received_on TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>0),
            actor TEXT NOT NULL, reference TEXT NOT NULL COLLATE NOCASE,
            recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(dispatch_id,reference)
        );
    """)
    delivery_control.initialize(db)


def scope_for(user, allowed):
    m = manufacturing_orders.scope_for(user, allowed)
    q = quality.scope_for(user, allowed)
    return dict(actor=user[0], admin=m['admin'], sales=m['sales'] or ('sales' in m['teams'] and 'sales' in allowed),
                director=m['director'], qa=q['qa_disposition'], finance=m['finance'], warehouse=q['warehouse'],
                transport='delivery' in allowed and 'planning' in m['teams'])


def permitted(scope):
    return any(v for k, v in scope.items() if k != 'actor')


def rows(db, scope, identity=None, *, active=False):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(f"""SELECT d.*,q.status,q.lot_code,q.expiry,q.revision AS current_revision,
            m.product,m.unit,m.code,c.name AS customer,c.owner,x.reference,
            (SELECT po_id FROM customer_po_lines WHERE id=m.line_id) AS po_id,
            date(x.happened,'+7 hours') AS dispatched_on,
            x.quantity AS dispatched_qty, coalesce(x.received,0) AS received,
            coalesce(x.intercepted,0) AS intercepted, coalesce(x.recalled,0) AS recalled,
            x.id IS NOT NULL AND d.state IN ('transport','reconcile','confirm')
                AND (q.status<>'released' OR x.qa_alert) AS qa_pending
        FROM deliveries d JOIN quality_lots q ON q.id=d.lot JOIN manufacturing_orders m ON m.id=q.order_id
        JOIN customers c ON c.id=m.customer_id LEFT JOIN ({delivery_control.DISPATCHES}) x
            ON x.id=d.dispatch_id AND x.lot_id=d.lot
        WHERE (:id IS NULL OR d.id=:id) AND (NOT :active OR d.state NOT IN ('done','cancelled','recovered'))
        AND (:admin OR :director OR :qa OR :finance OR :warehouse OR :transport
             OR (:sales AND (c.owner=:actor OR d.author=:actor OR coalesce(c.owner,'')='')))
        ORDER BY d.state IN ('done','cancelled','recovered'),d.due,d.id DESC""", scope | dict(id=identity, active=active))


_READY_LOTS = """SELECT q.id,c.id AS customer_id,c.name,m.product,q.lot_code,m.unit,c.owner,
                q.output-coalesce((SELECT sum(quantity) FROM quality_dispatches WHERE lot_id=q.id),0) AS remaining
            FROM quality_lots q JOIN manufacturing_orders m ON m.id=q.order_id JOIN customers c ON c.id=m.customer_id
            WHERE q.own_sku_id IS NULL AND q.status='released' AND q.expiry>=? AND remaining>0
              AND NOT EXISTS(SELECT 1 FROM deliveries d WHERE d.lot=q.id AND d.dispatch_id IS NULL AND d.state<>'cancelled')
            """


def available(db, scope, *, owned_only=False):
    if not scope['sales'] or (owned_only and not scope['actor']):
        return []
    return db.execute(f"""SELECT id,name,product,lot_code,unit,remaining FROM ({_READY_LOTS})
        WHERE owner=? OR (NOT ? AND coalesce(owner,'')='')
        ORDER BY id DESC""", (today(), scope['actor'], owned_only)).fetchall()


def ready_owner_gaps(db, viewer, allowed_for, current):
    """Return only customer references and counts for manual assignment review."""
    if viewer[1] != 'admin' or not {'crm','delivery-approval'} <= allowed_for(viewer):
        return []
    gaps = []
    for *user, customer, count in db.execute(f"""
            SELECT u.username,u.role,u.modules,u.full_name,u.department,u.position,lots.customer_id,count(*)
            FROM ({_READY_LOTS}) lots LEFT JOIN users u
                ON u.username=lots.owner AND u.active=1 AND u.locked=0
            GROUP BY lots.customer_id ORDER BY count(*) DESC,lots.customer_id""", (current,)):
        if not user[0] or not scope_for(user, allowed_for(user))['sales']:
            gaps.append((customer, count))
    return gaps


def actions(s, r):
    state = r['state']
    sales = s['sales'] and s['actor'] == (r['owner'] or r['author'])
    independent = s['actor'] != r['author']
    if state in ('held', 'returned') and sales:
        return ('resubmit', 'cancel')
    if state == 'qa' and s['qa'] and independent:
        return ('qa', 'return')
    if state == 'finance' and s['finance'] and independent:
        return ('finance', 'return')
    if state == 'director' and s['director'] and independent:
        return ('except' if r['terms'] == 'exception' or r['overdue'] else 'approve', 'hold', 'return')
    if state == 'warehouse' and s['warehouse']:
        return ('ship', 'return')
    options = ()
    if r['qa_pending']:
        if s['warehouse'] and delivery_control.outside_warehouse(r) > 0:
            options += ('recover',)
        if s['qa'] and independent and delivery_control.can_resolve(r):
            options += ('resolve_qa',)
    if state == 'transport' and (s['transport'] or s['warehouse']):
        return options + ('handover',)
    if state == 'reconcile' and s['finance']:
        return options + ('reconcile',)
    if state == 'confirm' and sales and delivery_control.pending(r) > 0:
        return options + ('confirm',)
    if state == 'done' and sales and r['dispatch_id'] and not r['received']:
        return ('verify_receipt',)
    return options


def state_label(r):
    if r['qa_pending']:
        if delivery_control.can_resolve(r):
            return 'Chờ QA chốt đối chiếu'
        if r['state'] == 'confirm' and not delivery_control.pending(r):
            return 'Chờ xử lý thu hồi' if r['status'] == 'rejected' else 'Chờ kết luận QA'
        return 'QA yêu cầu đối chiếu · ' + STATES[r['state']]
    return STATES[r['state']]


def queue(db, scope):
    if permitted(scope):
        for r in rows(db, scope, active=True):
            choices = actions(scope, r)
            if choices:
                item = (f'{URL}/{r["id"]}', f'GH-{r["id"]:06d} · {r["product"]}', state_label(r), r['due'])
                yield DecisionAction(*item) if r['state'] in ('director','qa','finance') or 'resolve_qa' in choices else item
        # Unassigned customers stay in the shared list. Expiry is not a delivery deadline.
        for lot, customer, product, code, unit, remaining in available(db, scope, owned_only=True):
            yield (f'{URL}/new/{lot}', f'Xác nhận lịch giao · {customer}',
                   f'QA đã duyệt xuất xưởng · {product} · Lô {code} còn {remaining} {unit}', '')


def money(fields, key, label):
    value = fields.get(key, '').strip()
    if not re.fullmatch(r'(?:[0-9]{1,15}|[0-9]{1,3}(?:\.[0-9]{3}){1,4})', value):
        raise ValueError(f'{label} cần là số đồng nguyên, ví dụ 1.500.000.')
    return int(value.replace('.', ''))


def save(db, scope, new, identity, fields, attachment=None):
    actor, action = scope['actor'], fields.get('action')
    with db:
        db.execute('BEGIN IMMEDIATE')
        r = None if new else rows(db, scope, identity).fetchone()
        if new:
            if action != 'create' or not scope['sales']:
                raise PermissionError
            if not any(str(row[0]) == str(identity) for row in available(db, scope)):
                raise ValueError('Lô không còn sẵn sàng hoặc đã có yêu cầu giao. Kiểm tra danh sách giao hàng.')
        elif not r or action not in actions(scope, r):
            raise PermissionError
        elif fields.get('revision') != str(r['revision']):
            raise ValueError('Phiếu đã thay đổi. Mở lại để kiểm tra trước khi xử lý.')
        elif r['qa_pending'] and fields.get('qa_revision') != str(r['current_revision']):
            raise ValueError('QA vừa thay đổi trạng thái lô. Kiểm tra lại trước khi ghi nhận.')
        lot = quality.record_rows(db, identity if new else r['lot']).fetchone()
        if action in ('create', 'resubmit', 'qa', 'finance', 'approve', 'except', 'ship'):
            if action in ('approve', 'except') and db.execute(
                    """SELECT actor FROM delivery_history WHERE delivery=? AND action='finance'
                       ORDER BY id DESC LIMIT 1""", (identity,)).fetchone() == (actor,):
                raise PermissionError
            if lot['status'] != 'released' or lot['expires_on'] < today() or not lot['customer_id'] or lot['own_sku_id']:
                raise ValueError('Lô chưa đủ điều kiện xuất hoặc đã hết hạn. Liên hệ QA.')
            if r and action not in ('resubmit', 'qa') and lot['revision'] != r['lot_revision']:
                raise ValueError('Hồ sơ lô đã thay đổi. Yêu cầu bổ sung để QA kiểm tra lại.')
            quality.check_inputs(db, lot['id'])
        note = field(fields, 'note', 1500)
        if not note and delivery_control.requires_note(action, r and r['qa_pending']):
            raise ValueError('Ghi rõ lý do trước khi xác nhận.')
        filename, data = validated_attachment(attachment)
        if filename and action != 'handover':
            raise ValueError('Chỉ nhận biên bản ở bước giao nhận.')
        state = NEXT.get(action)
        if action in ('create','resubmit'):
            qty = integer(fields, 'quantity', 'Số lượng giao', lot['output'] - lot['dispatched'])
            due = fields.get('due', '')
            try:
                due = date.fromisoformat(due).isoformat()
            except ValueError:
                raise ValueError('Chọn ngày giao hàng hợp lệ.') from None
            if not today() <= due <= lot['expires_on']:
                raise ValueError('Ngày giao phải từ hôm nay đến hạn dùng của lô.')
            contact = [field(fields, k, size) for k,size in (('recipient',120),('phone',40),('address',500))]
            if not all(contact):
                raise ValueError('Cần đủ tên người nhận, điện thoại và địa chỉ giao.')
            params = (lot['revision'], qty, due, *contact)
            if new:
                identity = db.execute("""INSERT INTO deliveries(lot,author,state,lot_revision,quantity,due,recipient,phone,address)
                    VALUES(?,?,'qa',?,?,?,?,?,?)""", (lot['id'], actor, *params)).lastrowid
            else:
                db.execute("""UPDATE deliveries SET lot_revision=?,quantity=?,due=?,recipient=?,phone=?,address=?,
                    contract='',amount=NULL,paid=NULL,overdue=NULL,terms='' WHERE id=?""", (*params, identity))
            note = ' · '.join([f'{qty} {lot["unit"]}', due, *contact, note])
        elif action == 'qa':
            if r['quantity'] > lot['output'] - lot['dispatched'] or r['due'] > lot['expires_on']:
                raise ValueError('Kiểm tra lại số lượng và hạn dùng.')
            db.execute('UPDATE deliveries SET lot_revision=? WHERE id=?', (lot['revision'], identity))
        elif action in ('finance','reconcile'):
            contract = field(fields, 'contract', 120)
            amount = money(fields, 'amount', 'Giá trị hợp đồng')
            paid = money(fields, 'paid', 'Đã thu')
            overdue = money(fields, 'overdue', 'Nợ cũ quá hạn')
            terms = fields.get('terms')
            if not contract or not amount or paid > amount or terms not in ('ok', 'exception'):
                raise ValueError('Kiểm tra mã hợp đồng, số tiền đã thu và điều kiện thanh toán.')
            if action == 'reconcile' and (contract != r['contract'] or amount != r['amount']):
                raise ValueError('Đối chiếu theo đúng hợp đồng đã duyệt.')
            db.execute('UPDATE deliveries SET contract=?,amount=?,paid=?,overdue=?,terms=? WHERE id=?',
                       (contract, amount, paid, overdue, terms, identity))
            note = (contract + f' · {amount:,} đ · Đã thu {paid:,} đ · Nợ cũ quá hạn {overdue:,} đ · '.replace(',', '.')
                    + ('Đạt điều kiện' if terms == 'ok' else 'Cần ngoại lệ') + ' · ' + note)
        elif action == 'ship':
            ref = field(fields, 'dispatch_ref', 120)
            result = quality.dispatch_lot(db, lot, dict(quantity=str(r['quantity']), dispatch_ref=ref), actor)
            dispatch = db.execute('SELECT id FROM quality_dispatches WHERE lot_id=? AND reference=?', (lot['id'], ref)).fetchone()[0]
            db.execute('UPDATE deliveries SET dispatch_id=? WHERE id=?', (dispatch, identity))
            db.execute('UPDATE quality_lots SET revision=revision+1 WHERE id=?', (lot['id'],))
            quality.record_event(db, lot['id'], lot['latest_attempt_id'], 'ship', actor, result)
            note = result + ' · ' + note
        elif action == 'handover':
            proof = field(fields, 'proof_ref', 160)
            if not proof and not filename:
                raise ValueError('Nhập mã biên bản bàn giao hoặc đính kèm tệp.')
            db.execute('UPDATE deliveries SET proof_ref=? WHERE id=?', (proof, identity))
            note = proof + ' · ' + note
        elif action == 'recover':
            state, note = delivery_control.record_recovery(db,r,actor,fields,note)
        elif action == 'resolve_qa':
            state = 'recovered' if r['intercepted'] or r['recalled'] else 'done'
        elif action in ('confirm', 'verify_receipt'):
            try:
                when = date.fromisoformat(fields.get('received_on', '')).isoformat()
            except ValueError:
                raise ValueError('Ghi ngày khách nhận theo chứng từ.') from None
            if not r['dispatched_on'] or not r['dispatched_on'] <= when <= today():
                raise ValueError('Ngày khách nhận phải từ ngày xuất kho đến hôm nay.')
            remaining = delivery_control.pending(r)
            qty = integer(fields, 'received_quantity', 'Thực nhận lần này', remaining)
            ref = field(fields, 'receipt_ref', 120, required=True)
            if qty < remaining and not note:
                raise ValueError('Ghi lý do nhận thiếu và hướng xử lý phần còn lại.')
            saved = db.execute("""INSERT INTO delivery_receipts(dispatch_id,received_on,quantity,actor,reference)
                                VALUES(?,?,?,?,?) ON CONFLICT(dispatch_id,reference) DO NOTHING""",
                               (r['dispatch_id'], when, qty, actor, ref))
            if not saved.rowcount:
                raise ValueError('Chứng từ nhận này đã được ghi cho phiếu xuất.')
            note = f'{ref} · Ngày nhận {when} · Nhận {qty} {r["unit"]} · Còn {remaining - qty} · {note}'
            state = 'done' if qty == remaining and not r['qa_pending'] else 'confirm'
        if not new:
            db.execute('UPDATE deliveries SET state=?,revision=revision+1 WHERE id=?', (state, identity))
        db.execute('INSERT INTO delivery_history(delivery,actor,action,note,filename,data) VALUES(?,?,?,?,?,?)',
                   (identity, actor, action, note.strip(' ·'), filename, attachment_store.put(db, data)))
        return identity
