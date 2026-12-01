import re
import sqlite3
from datetime import date
from pathlib import PurePath

from records import EXTENSIONS, MAX_FILE, field, validated_attachment
from workplace import direct_recipients


STATES = {
    'waiting': 'Chờ KHVT – Kho tiếp nhận', 'pricing': 'Đang tính giá',
    'clarify': 'Chờ Kinh doanh bổ sung', 'approval': 'Chờ duyệt',
    'ready': 'Đã trả Kinh doanh', 'final_review': 'Chờ Tổng giám đốc duyệt cuối',
    'final_approved': 'Đã duyệt cuối · Chờ gửi khách', 'sent': 'Đã gửi khách',
}
ACTIONS = {
    'create': 'Gửi yêu cầu', 'assign': 'Phân công', 'receive': 'Tiếp nhận',
    'clarify': 'Yêu cầu bổ sung', 'reply': 'Gửi thông tin bổ sung',
    'return': 'Ghi kết quả tính giá', 'approve': 'Duyệt báo giá',
    'reject': 'Trả lại để tính giá', 'sent': 'Xác nhận đã gửi khách',
    'submit_final': 'Trình Tổng giám đốc duyệt cuối', 'approve_final': 'Duyệt cuối báo giá',
    'return_final': 'Trả lại Kinh doanh',
    'attach_result': 'Bổ sung tệp kết quả',
    'revise': 'Tạo phiên bản mới',
}
RELEASED_PRICES = ('ready', 'final_review', 'final_approved', 'sent')


def initialize_quotes(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS quotations (
            id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id),
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            opportunity_id INTEGER REFERENCES opportunities(id),
            requester TEXT NOT NULL,
            state TEXT NOT NULL,
            version INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quotation_versions (
            quotation_id INTEGER NOT NULL REFERENCES quotations(id),
            version INTEGER NOT NULL,
            product TEXT NOT NULL,
            specification TEXT NOT NULL,
            quantity TEXT NOT NULL,
            due TEXT NOT NULL,
            prices TEXT NOT NULL DEFAULT '',
            internal_cost TEXT NOT NULL DEFAULT '',
            valid_until TEXT NOT NULL DEFAULT '',
            lead_time TEXT NOT NULL DEFAULT '',
            file_name TEXT,
            file_data BLOB,
            PRIMARY KEY (quotation_id, version)
        );
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = {row[1] for row in db.execute('PRAGMA table_info(quotation_versions)')}
        for name, definition in (
            ('result_name', 'TEXT'), ('result_data', 'BLOB'), ('result_recipient', "TEXT NOT NULL DEFAULT ''"),
            ('sales_price', "TEXT NOT NULL DEFAULT ''"), ('market_comparison', "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in columns:
                db.execute(f'ALTER TABLE quotation_versions ADD COLUMN {name} {definition}')


def quote_role(user, allowed):
    if user[1] == 'admin':
        return 'admin'
    if 'tasks' not in allowed:
        return ''
    team = user[4]
    if team == 'sales' and {'sales', 'crm'} & allowed:
        return 'sales'
    if team == 'planning':
        return team
    if team == 'management' and 'reports' in allowed:
        return team
    return ''


def sales_recipients(db):
    return db.execute("""
        SELECT username,full_name FROM users WHERE active=1 AND department='sales'
        AND (modules IS NULL OR (instr(',' || modules || ',', ',tasks,')>0
          AND (instr(',' || modules || ',', ',sales,')>0 OR instr(',' || modules || ',', ',crm,')>0)))
        ORDER BY full_name,username
    """).fetchall()


def result_visible(quote, version, role):
    return (role in ('admin', 'planning', 'management') or
            (role == 'sales' and (version < quote['version'] or quote['state'] in RELEASED_PRICES)))

QUOTE_SELECT = """
    SELECT q.*, c.name AS customer, v.product, v.specification, v.quantity, v.due,
           v.prices, v.internal_cost, v.valid_until, v.lead_time, v.file_name,v.result_recipient,
           v.sales_price,v.market_comparison,
           t.owner, t.revision
    FROM quotations q JOIN customers c ON c.id=q.customer_id
    JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
    JOIN workplace_tasks t ON t.id=q.id
"""


def quote_rows(db, identity=None):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(QUOTE_SELECT + """
        WHERE (? IS NULL OR q.id=?) ORDER BY q.state='sent', v.due, q.id DESC
    """, (identity, identity))


def get_quote(db, identity):
    return quote_rows(db, identity).fetchone()


def delete_quote(db, identity, user, fields):
    if user[1] != 'admin':
        raise PermissionError
    with db:
        db.execute('BEGIN IMMEDIATE')
        quote = get_quote(db, identity)
        if not quote:
            raise LookupError
        code = f'BG-{quote["id"]:06d}'
        if fields.get('confirm_code', '').strip().upper() != code:
            raise ValueError(f'Nhập đúng mã {code} để xác nhận xóa.')
        if fields.get('revision') != str(quote['revision']):
            raise ValueError('Báo giá vừa thay đổi. Xem lại hồ sơ trước khi xóa.')
        db.execute('DELETE FROM quotation_versions WHERE quotation_id=?', (identity,))
        db.execute('DELETE FROM quotations WHERE id=?', (identity,))
        db.execute('DELETE FROM workplace_notice_reads WHERE event_id IN (SELECT id FROM workplace_events WHERE task_id=?)',
                   (identity,))
        db.execute('DELETE FROM workplace_events WHERE task_id=?', (identity,))
        db.execute('DELETE FROM workplace_task_files WHERE task_id=?', (identity,))
        db.execute("""
            UPDATE workplace_tasks SET title='',description='',owner='',due='',status='complete',progress=100
            WHERE id=?
        """, (identity,))
        db.execute('INSERT INTO workplace_removed_tasks(task_id,removed_by) VALUES (?,?)', (identity, user[0]))


def quote_date(fields, key, label):
    try:
        return date.fromisoformat(fields.get(key, '')).isoformat()
    except ValueError as error:
        raise ValueError(f'{label} không hợp lệ.') from error


def validate_spec(fields, attachment):
    product = field(fields, 'product', 160, required=True)
    specification = field(fields, 'specification', 2000, required=True)
    quantity = field(fields, 'quantity', 100, required=True)
    due = quote_date(fields, 'due', 'Hạn phản hồi')
    filename, data = attachment or (None, None)
    if filename is not None:
        filename = PurePath(filename.replace('\\', '/')).name
        if not data or len(data) > MAX_FILE or len(filename) > 160 or PurePath(filename).suffix.lower() not in EXTENSIONS:
            raise ValueError('Chọn tệp PDF, Word, Excel, CSV, TXT hoặc ảnh PNG/JPG, tối đa 4 MB.')
    return product, specification, quantity, due, filename, data


def numeric_id(value):
    return int(value) if re.fullmatch(r'[0-9]{1,18}', value) else None


def save_version(db, identity, version, specification):
    db.execute("""
        INSERT INTO quotation_versions(quotation_id,version,product,specification,quantity,due,file_name,file_data)
        VALUES (?,?,?,?,?,?,?,?)
    """, (identity, version, *specification))


def record_event(db, identity, actor, action, sender, target, note, progress):
    db.execute("""
        INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress)
        VALUES (?,?,?,?,?,?,?)
    """, (identity, action, actor, sender, target, note, progress))


def create_quote(db, user, fields, attachment=None):
    specification = validate_spec(fields, attachment)
    product, _, _, due, _, _ = specification
    customer = numeric_id(fields.get('customer_id', ''))
    opportunity = numeric_id(fields.get('opportunity_id', ''))
    with db:
        db.execute('BEGIN IMMEDIATE')
        if fields.get('opportunity_id') and not db.execute(
            'SELECT 1 FROM opportunities WHERE id=? AND customer_id=?', (opportunity, customer)
        ).fetchone():
            raise ValueError('Cơ hội không thuộc khách hàng đã chọn.')
        if not db.execute('SELECT 1 FROM customers WHERE id=?', (customer,)).fetchone():
            raise ValueError('Chọn khách hàng hợp lệ.')
        if opportunity and db.execute('SELECT 1 FROM quotations WHERE opportunity_id=?', (opportunity,)).fetchone():
            raise ValueError('Cơ hội này đã có yêu cầu báo giá. Mở hồ sơ hiện có trong CRM.')
        identity = db.execute("""
            INSERT INTO workplace_tasks(title,description,origin,department,due)
            VALUES (?,?,'sales','planning',?)
        """, (f'Báo giá · {product}', 'Mở hồ sơ yêu cầu báo giá để xử lý.', due)).lastrowid
        db.execute('INSERT INTO quotations VALUES (?,?,?,?,?,1)', (identity, customer, opportunity, user[0], 'waiting'))
        save_version(db, identity, 1, specification)
        record_event(db, identity, user[0], 'create', 'sales', 'planning', '', 0)
        if opportunity:
            db.execute("UPDATE opportunities SET stage='preparing' WHERE id=? AND stage IN ('new','preparing')", (opportunity,))
    return identity


def quote_actions(quote, user):
    actor, role, permissions, _, department, _ = user
    admin = role == 'admin'
    planning = admin or department == 'planning'
    sales = admin or department == 'sales'
    final_approver = admin or (department == 'management' and 'quote_final_approval' in (permissions or '').split(','))
    owner = quote['owner']
    state = quote['state']
    if state == 'waiting' and planning:
        actions = []
        if admin or 'department_assignment' in (permissions or '').split(','):
            actions.append('assign')
        if not owner or owner == actor:
            actions.append('receive')
        return actions
    if state == 'pricing' and planning and (owner == actor or admin):
        return ['clarify', 'return']
    if state == 'clarify' and sales:
        return ['reply']
    if state == 'approval' and (admin or department == 'management'):
        return ['approve', 'reject', 'attach_result'] if admin else ['approve', 'reject']
    if state == 'approval' and planning:
        return ['attach_result']
    if state == 'ready':
        return (['submit_final', 'revise'] if sales else []) + (['attach_result'] if planning else [])
    if state == 'final_review' and final_approver:
        return ['approve_final', 'return_final']
    if state == 'final_approved' and sales:
        return ['sent', 'revise']
    if state == 'sent' and sales:
        return ['revise']
    return []


def update_quote(db, identity, user, revision, fields, attachment=None):
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        quote = get_quote(db, identity)
        if not quote or action not in quote_actions(quote, user):
            raise PermissionError
        if str(quote['revision']) != revision:
            raise ValueError('Yêu cầu vừa thay đổi. Tải lại trước khi tiếp tục.')
        state, version, owner = quote['state'], quote['version'], quote['owner']
        origin = db.execute('SELECT department FROM workplace_tasks WHERE id=?', (identity,)).fetchone()[0]
        team, progress, task_state = origin, 0, 'waiting'
        title, due = f'Báo giá · {quote["product"]}', quote['due']
        note = ''
        sales = {name for name, _ in sales_recipients(db)}
        requester = next((name for name in (quote['result_recipient'], quote['requester']) if name in sales), '')
        if action == 'assign':
            owner = fields.get('owner', '')
            if owner not in {row[0] for row in direct_recipients(db, 'planning')}:
                raise ValueError('Chọn nhân viên KHVT – Kho có quyền Workplace.')
            note = f'Người được phân công: {owner}'
        elif action == 'receive':
            state, owner, progress, task_state = 'pricing', user[0], 25, 'working'
        elif action == 'clarify':
            note = field(fields, 'note', 4000, required=True)
            state, team, owner, progress = 'clarify', 'sales', requester, 25
        elif action in ('reply', 'reject'):
            note = field(fields, 'note', 4000, required=True)
            state, team, owner = 'waiting', 'planning', ''
        elif action in ('return', 'attach_result'):
            filename, data = validated_attachment(attachment)
            recipient = field(fields, 'result_recipient', 40)
            if recipient and recipient not in sales:
                raise ValueError('Chọn nhân viên Kinh doanh đang hoạt động có quyền Báo giá và Workplace.')
            requester = recipient or requester
            if action == 'attach_result':
                if not filename:
                    raise ValueError('Chọn tệp kết quả báo giá để bổ sung.')
                db.execute("""
                    UPDATE quotation_versions SET result_name=?,result_data=?,result_recipient=?
                    WHERE quotation_id=? AND version=?
                """, (filename, data, requester, identity, version))
                progress = 90 if state == 'ready' else 75
                if state == 'ready':
                    owner = requester
                note = 'Đã bổ sung tệp kết quả' + (f' · Người nhận: {requester}' if requester else '')
            else:
                state, team, owner, progress = save_pricing_result(
                    db, identity, version, fields, filename, data, requester
                )
                if requester:
                    note = f'Chuyển kết quả cho: {requester}'
        elif action == 'approve':
            state, team, owner, progress = 'ready', 'sales', requester, 90
        elif action == 'submit_final':
            note = field(fields, 'note', 4000)
            price = field(fields, 'sales_price', 2000) if 'sales_price' in fields else quote['sales_price']
            market = field(fields, 'market_comparison', 3000) if 'market_comparison' in fields else quote['market_comparison']
            if not market:
                raise ValueError('Ghi nhận đối chiếu thị trường trước khi trình Tổng Giám đốc.')
            db.execute("""
                UPDATE quotation_versions SET sales_price=?,market_comparison=? WHERE quotation_id=? AND version=?
            """, (price, market, identity, version))
            approvers = db.execute("""
                SELECT username FROM users WHERE active=1 AND department='management'
                AND instr(',' || modules || ',', ',quote_final_approval,') > 0
                AND instr(',' || modules || ',', ',tasks,') > 0
                AND instr(',' || modules || ',', ',reports,') > 0
                LIMIT 2
            """).fetchall()
            state, team, progress = 'final_review', 'management', 92
            owner = approvers[0][0] if len(approvers) == 1 else ''
        elif action == 'approve_final':
            note = field(fields, 'note', 4000)
            state, team, owner, progress = 'final_approved', 'sales', requester, 95
        elif action == 'return_final':
            note = field(fields, 'note', 4000, required=True)
            state, team, owner, progress = 'ready', 'sales', requester, 90
        elif action == 'sent':
            state, owner, progress, task_state = 'sent', user[0], 100, 'complete'
            if quote['opportunity_id']:
                db.execute("UPDATE opportunities SET stage='quoted' WHERE id=? AND stage IN ('new','preparing')",
                           (quote['opportunity_id'],))
        elif action == 'revise':
            specification = validate_spec(fields, attachment)
            version += 1
            save_version(db, identity, version, specification)
            title, due = f'Báo giá · {specification[0]}', specification[3]
            state, team, owner = 'waiting', 'planning', ''
            note = f'Phiên bản {version}'
            if quote['opportunity_id']:
                db.execute("UPDATE opportunities SET stage='preparing' WHERE id=? AND stage='quoted'",
                           (quote['opportunity_id'],))
        db.execute('UPDATE quotations SET state=?,version=? WHERE id=?', (state, version, identity))
        db.execute("""
            UPDATE workplace_tasks SET title=?,due=?,department=?,owner=?,status=?,progress=?,revision=revision+1 WHERE id=?
        """, (title, due, team, owner, task_state, progress, identity))
        record_event(db, identity, user[0], action, 'planning' if action == 'attach_result' else origin, team, note, progress)


def save_pricing_result(db, identity, version, fields, filename, data, recipient):
    prices = field(fields, 'prices', 2000, required=True)
    cost = field(fields, 'internal_cost', 1000)
    expiry = quote_date(fields, 'valid_until', 'Ngày hết hiệu lực')
    lead = field(fields, 'lead_time', 160, required=True)
    db.execute("""
        UPDATE quotation_versions SET prices=?,internal_cost=?,valid_until=?,lead_time=?,
            result_name=?,result_data=?,result_recipient=? WHERE quotation_id=? AND version=?
    """, (prices, cost, expiry, lead, filename, data, recipient, identity, version))
    if fields.get('approval') == '1':
        return 'approval', 'management', '', 75
    return 'ready', 'sales', recipient, 90
