"""Post-dispatch QA decisions. Receipt evidence is never netted against a recovery."""
from datetime import date

from records import field


RECOVERY_KINDS = {
    'intercept': 'Chặn trước khi khách nhận',
    'recall': 'Thu hồi từ khách đã nhận',
}

# Keep receipts and recoveries separate to avoid a many-to-many sum. The history
# marker follows this dispatch even if QC retests and QA releases the lot again.
DISPATCHES = """
    SELECT x.*,
        coalesce((SELECT sum(quantity) FROM delivery_receipts WHERE dispatch_id=x.id),0) AS received,
        (SELECT max(received_on) FROM delivery_receipts WHERE dispatch_id=x.id) AS received_on,
        coalesce((SELECT sum(quantity) FROM delivery_recoveries WHERE dispatch_id=x.id AND kind='intercept'),0) AS intercepted,
        coalesce((SELECT sum(quantity) FROM delivery_recoveries WHERE dispatch_id=x.id AND kind='recall'),0) AS recalled,
        EXISTS (SELECT 1 FROM deliveries d JOIN delivery_history h ON h.delivery=d.id
                WHERE d.dispatch_id=x.id AND d.lot=x.lot_id AND h.action='qa_alert') AS qa_alert
    FROM quality_dispatches x
"""


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS delivery_recoveries (
            id INTEGER PRIMARY KEY, dispatch_id INTEGER NOT NULL REFERENCES quality_dispatches(id),
            kind TEXT NOT NULL CHECK(kind IN ('intercept','recall')),
            recovered_on TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity>0),
            actor TEXT NOT NULL REFERENCES users(username), reference TEXT NOT NULL COLLATE NOCASE,
            recorded TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(dispatch_id,reference)
        );
    """)


def flag_open_dispatches(db, lot, actor, action):
    """Called within the lot decision. Also capture older cases at QA re-release."""
    if action not in ('hold','upstream_hold','release_finished'):
        return
    reason = ('QA duyệt lại lô sau khi xuất. Cần đối chiếu phiếu giao.' if action == 'release_finished'
              else 'QA tạm giữ lô sau khi xuất. Dừng giao và đối chiếu với Kho.')
    db.execute("""INSERT INTO delivery_history(delivery,actor,action,note)
        SELECT d.id,?,'qa_alert',? FROM deliveries d
        JOIN quality_dispatches x ON x.id=d.dispatch_id AND x.lot_id=d.lot
        WHERE d.lot=? AND d.state IN ('transport','reconcile','confirm')""", (actor,reason,lot))


def pending(row):
    return row['quantity'] - row['received'] - row['intercepted']


def outside_warehouse(row):
    return row['quantity'] - row['intercepted'] - row['recalled']


def requires_note(action, qa_pending):
    return action in ('hold','except','return','cancel','recover','resolve_qa') or (
        qa_pending and action in ('handover','confirm'))


def can_resolve(row):
    if row['state'] != 'confirm' or pending(row) != 0 or row['dispatched_qty'] != row['quantity']:
        return False
    return row['status'] == 'released' or (row['status'] == 'rejected' and outside_warehouse(row) == 0)


def record_recovery(db, row, actor, fields, note):
    from products import integer, today

    kind = fields.get('recovery_kind')
    if kind not in RECOVERY_KINDS:
        raise ValueError('Chọn hàng chặn trước khi giao hoặc hàng thu hồi từ khách.')
    try:
        when = date.fromisoformat(fields.get('recovered_on','')).isoformat()
    except ValueError:
        raise ValueError('Nhập ngày Kho thực nhận lại.') from None
    if not row['dispatched_on'] or not row['dispatched_on'] <= when <= today():
        raise ValueError('Ngày Kho nhận lại phải từ ngày xuất đến hôm nay.')
    ref = field(fields, 'recovery_ref', 120, required=True)
    if kind == 'intercept':
        limit = pending(row)
    else:
        received = db.execute("""SELECT coalesce(sum(quantity),0) FROM delivery_receipts
            WHERE dispatch_id=? AND received_on<=?""", (row['dispatch_id'],when)).fetchone()[0]
        limit = received - row['recalled']
    if limit <= 0:
        raise ValueError('Không còn số lượng phù hợp. Kiểm tra ngày và biên nhận của khách.')
    quantity = integer(fields, 'recovery_quantity', 'Số Kho nhận lại', limit)
    saved = db.execute("""INSERT INTO delivery_recoveries(dispatch_id,kind,recovered_on,quantity,actor,reference)
                          VALUES(?,?,?,?,?,?) ON CONFLICT(dispatch_id,reference) DO NOTHING""",
                       (row['dispatch_id'],kind,when,quantity,actor,ref))
    if not saved.rowcount:
        raise ValueError('Chứng từ thu hồi đã được ghi cho phiếu xuất này.')
    # An intercepted shipment may never have a customer handover document.
    state = row['state']
    if state == 'confirm' or (state == 'transport' and row['intercepted'] + quantity == row['quantity']):
        state = 'reconcile'
    history = f'{RECOVERY_KINDS[kind]} · {ref} · {when} · {quantity} {row["unit"]} · {note}'
    return state, history
