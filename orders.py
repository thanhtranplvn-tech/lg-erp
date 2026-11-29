from datetime import date
from typing import NamedTuple

from products import integer, today
from records import field


class Milestone(NamedTuple):
    title: str
    department: str
    permission: str
    evidence: str


ORDER_STEPS = (
    Milestone('Chốt yêu cầu khách hàng', 'Kinh doanh', 'sales', 'Mã phiếu yêu cầu'),
    Milestone('Chốt mẫu và công thức', 'Nghiên cứu và Phát triển', 'rnd', 'Mã mẫu và phiên bản công thức'),
    Milestone('Xác nhận hợp đồng sản xuất', 'Kinh doanh', 'sales', 'Mã hợp đồng hoặc phụ lục'),
    Milestone('Phát hành hồ sơ và nhãn', 'Hồ sơ pháp lý và nhãn', 'ra', 'Mã hồ sơ và phiên bản nhãn đã duyệt'),
    Milestone('Xác nhận đủ vật tư và bao bì', 'Kế hoạch vật tư và Kho', 'purchasing', 'Mã xác nhận vật tư và bao bì'),
    Milestone('Hoàn tất sản xuất', 'Sản xuất', 'production', 'Mã lệnh và lô sản xuất'),
    Milestone('Xác nhận kết quả kiểm nghiệm', 'Kiểm tra chất lượng', 'qc', 'Mã phiếu kiểm nghiệm đạt'),
    Milestone('Duyệt xuất xưởng', 'Đảm bảo chất lượng', 'qa', 'Mã quyết định xuất xưởng'),
    Milestone('Xác nhận giao hàng', 'Giao hàng', 'delivery', 'Mã chứng từ giao hàng'),
)


class Order(NamedTuple):
    id: int
    opportunity: int
    customer: str
    product: str
    market: str
    country: str
    quantity: int
    unit: str
    requested: str
    promised: str
    step: int

    @property
    def code(self):
        return f'GC-{self.id:06d}'

    @property
    def overdue(self):
        return bool(self.promised and self.promised < today() and self.step < len(ORDER_STEPS))


def initialize_orders(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS contract_orders (
            id INTEGER PRIMARY KEY,
            opportunity_id INTEGER NOT NULL UNIQUE REFERENCES opportunities(id),
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            unit TEXT NOT NULL,
            requested TEXT,
            promised TEXT,
            step INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS order_events (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES contract_orders(id),
            step INTEGER,
            actor TEXT NOT NULL,
            evidence TEXT NOT NULL,
            note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS order_events_order ON order_events(order_id, id);
    """)


ORDER_QUERY = """
    SELECT x.id,o.id,c.name,o.product,o.market,o.country,x.quantity,x.unit,x.requested,x.promised,x.step
    FROM contract_orders x JOIN opportunities o ON o.id=x.opportunity_id
    JOIN customers c ON c.id=o.customer_id
"""


def order_by_id(db, order_id):
    row = db.execute(ORDER_QUERY + ' WHERE x.id=?', (order_id,)).fetchone()
    return Order(*row) if row else None


def order_list(db):
    return [Order(*row) for row in db.execute(ORDER_QUERY + ' ORDER BY x.id DESC')]


def parse_date(value, required=False):
    if not value and not required:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError('Ngày giao không hợp lệ.') from error


def create_order(db, actor, fields):
    opportunity = integer(fields, 'opportunity', 'Cơ hội CRM', 1_000_000_000)
    quantity = integer(fields, 'quantity', 'Sản lượng dự kiến', 1_000_000_000)
    unit = field(fields, 'unit', 40, required=True)
    requested = parse_date(fields.get('requested', ''))
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM opportunities WHERE id=? AND stage != 'lost'", (opportunity,)).fetchone():
            raise ValueError('Chọn một cơ hội CRM đang theo dõi.')
        saved = db.execute("""
            INSERT INTO contract_orders(opportunity_id,quantity,unit,requested) VALUES (?,?,?,?)
            ON CONFLICT(opportunity_id) DO NOTHING
        """, (opportunity, quantity, unit, requested))
        if not saved.rowcount:
            raise ValueError('Cơ hội này đã có hồ sơ gia công.')
        db.execute('INSERT INTO order_events(order_id,actor,evidence,note) VALUES (?,?,?,?)',
                   (saved.lastrowid, actor, 'Tạo hồ sơ từ cơ hội CRM', ''))
        return saved.lastrowid


def set_schedule(db, order_id, actor, proposed):
    promised = parse_date(proposed, required=True)
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT promised,step FROM contract_orders WHERE id=?', (order_id,)).fetchone()
        if not row or row[1] >= len(ORDER_STEPS):
            raise ValueError('Hồ sơ đã hoàn tất hoặc không tồn tại.')
        if row[0] == promised:
            return
        db.execute('UPDATE contract_orders SET promised=? WHERE id=?', (promised, order_id))
        db.execute('INSERT INTO order_events(order_id,actor,evidence,note) VALUES (?,?,?,?)',
                   (order_id, actor, 'Cập nhật ngày giao cam kết', f'{row[0] or "Chưa có"} → {promised}'))


def advance_order(db, order_id, step, actor, allowed, evidence, note):
    if not 0 <= step < len(ORDER_STEPS):
        raise ValueError('Mốc xử lý không hợp lệ.')
    milestone = ORDER_STEPS[step]
    if milestone.permission not in allowed:
        raise PermissionError
    evidence = field({'evidence': evidence}, 'evidence', 200, required=True)
    note = field({'note': note}, 'note', 2000)
    with db:
        db.execute('BEGIN IMMEDIATE')
        found = db.execute('SELECT promised,step FROM contract_orders WHERE id=?', (order_id,)).fetchone()
        if not found or found[1] != step:
            raise ValueError('Mốc đang xử lý đã thay đổi. Mở lại hồ sơ trước khi xác nhận.')
        if step == len(ORDER_STEPS) - 1 and not found[0]:
            raise ValueError('Cần cập nhật ngày giao cam kết trước khi xác nhận giao hàng.')
        db.execute('UPDATE contract_orders SET step=step+1 WHERE id=?', (order_id,))
        db.execute("""
            INSERT INTO order_events(order_id,step,actor,evidence,note) VALUES (?,?,?,?,?)
        """, (order_id, step, actor, evidence, note))
