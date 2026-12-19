import attachment_store
import re
import sqlite3
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from html import escape

from auth import DEPARTMENTS, is_ceo, user_departments
from products import today
from purchase_budgets import material_code, supplier_code
from records import field, validated_attachment


URL = '/procurement-requests'
POST_URL = '/records/procurement-requests'
KINDS = {'purchase': 'Mua sắm', 'repair': 'Sửa chữa', 'expense': 'Khoản chi'}
ROUTES = {'standard': 'Qua KHVT – Kho', 'direct': 'Trình Tổng giám đốc duyệt chi'}
STATES = {
    'draft': 'Bản nháp', 'planning': 'Chờ KHVT – Kho', 'returned': 'Chờ phòng đề xuất bổ sung',
    'finance': 'Chờ KT–NS', 'executive': 'Chờ Tổng giám đốc', 'approved': 'Đã duyệt · Chờ thực hiện',
    'execution': 'Đang thực hiện', 'acceptance': 'Chờ nghiệm thu', 'settlement': 'Chờ KT–NS chốt chi phí',
    'direct_review': 'Chờ Tổng giám đốc duyệt chi', 'payment': 'Đã duyệt · Chờ KT–NS chi',
    'closed': 'Đã hoàn tất', 'rejected': 'Từ chối',
}
ACTIONS = {
    'submit': 'Gửi KHVT – Kho', 'submit_direct': 'Trình Tổng giám đốc duyệt chi', 'send_finance': 'Chuyển KT–NS kiểm tra',
    'return_requester': 'Trả về phòng đề xuất', 'return_planning': 'Trả về KHVT – Kho',
    'send_executive': 'Xác nhận và trình Tổng giám đốc', 'approve': 'Duyệt thực hiện',
    'approve_direct': 'Duyệt và giao KT–NS chi', 'pay_direct': 'Xác nhận đã chi',
    'return_direct': 'Trả về để trình duyệt lại',
    'reject': 'Từ chối', 'start': 'Bắt đầu thực hiện', 'deliver': 'Gửi nghiệm thu',
    'accept': 'Xác nhận nghiệm thu', 'close': 'Chốt chi phí và hoàn tất',
    'internal': 'Gửi nghiệm thu phương án nội bộ',
}
TRANSITIONS = {
    'draft': ('requester', {'submit': 'planning'}),
    'returned': ('requester', {'submit': 'planning'}),
    'planning': ('planning', {'send_finance': 'finance', 'return_requester': 'returned', 'internal': 'acceptance'}),
    'finance': ('finance', {'send_executive': 'executive', 'return_planning': 'planning'}),
    'executive': ('executive', {'approve': 'approved', 'approve_direct': 'payment', 'return_planning': 'planning', 'reject': 'rejected'}),
    'direct_review': ('executive', {'approve_direct': 'payment', 'return_requester': 'returned', 'reject': 'rejected'}),
    'payment': ('finance', {'pay_direct': 'closed', 'return_direct': 'returned'}),
    'approved': ('planning', {'start': 'execution', 'return_planning': 'planning'}),
    'execution': ('planning', {'deliver': 'acceptance', 'return_planning': 'planning'}),
    'acceptance': ('requester', {'accept': 'settlement'}),
    'settlement': ('finance', {'close': 'closed', 'return_planning': 'planning'}),
}
GROUPS = {'planning': 'Phòng KHVT – Kho', 'finance': 'Phòng Nhân sự – Kế toán', 'executive': 'Tổng giám đốc'}
URGENCIES = {'normal': 'Bình thường', 'high': 'Ưu tiên', 'urgent': 'Khẩn cấp'}
METHODS = {'buy': 'Mua ngoài', 'external': 'Thuê sửa chữa', 'stock': 'Cấp từ kho', 'internal': 'Sửa nội bộ'}
MAX_LINES = 8
NOTE_REQUIRED = {'return_requester', 'return_planning', 'return_direct', 'reject', 'internal'}
VAT_RATES = {0: '0%', 8: '8%', 10: '10%'}


def initialize_procurement(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS procurement_requests (
            id INTEGER PRIMARY KEY, author TEXT NOT NULL REFERENCES users(username),
            department TEXT NOT NULL, cost_department TEXT NOT NULL, kind TEXT NOT NULL,
            title TEXT NOT NULL, reason TEXT NOT NULL, urgency TEXT NOT NULL, due TEXT NOT NULL,
            equipment TEXT NOT NULL, location TEXT NOT NULL, impact TEXT NOT NULL,
            plan INTEGER REFERENCES personal_plans(id), state TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
            method TEXT, supplier INTEGER REFERENCES suppliers(id), budget INTEGER REFERENCES purchase_budgets(id) ON DELETE SET NULL,
            estimate INTEGER, vat INTEGER, actual INTEGER, actual_vat INTEGER, approach TEXT,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS procurement_lines (
            request INTEGER NOT NULL REFERENCES procurement_requests(id), line INTEGER NOT NULL,
            material INTEGER REFERENCES purchase_materials(id), name TEXT NOT NULL, pack TEXT NOT NULL,
            quantity TEXT NOT NULL, unit TEXT NOT NULL, price INTEGER, PRIMARY KEY(request,line)
        );
        CREATE TABLE IF NOT EXISTS procurement_events (
            id INTEGER PRIMARY KEY, request INTEGER NOT NULL REFERENCES procurement_requests(id),
            actor TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL,
            name TEXT, data BLOB, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS procurement_event_history ON procurement_events(request,id);
        CREATE INDEX IF NOT EXISTS procurement_current_stage ON procurement_requests(state);
        CREATE TABLE IF NOT EXISTS procurement_notices (
            event INTEGER NOT NULL REFERENCES procurement_events(id), username TEXT NOT NULL REFERENCES users(username),
            seen INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(event,username)
        );
        CREATE INDEX IF NOT EXISTS procurement_notices_user ON procurement_notices(username,seen,event);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = {row[1] for row in db.execute('PRAGMA table_info(procurement_requests)')}
        for key, definition in (
            ('route', "TEXT NOT NULL DEFAULT 'standard' CHECK(route IN ('standard','direct'))"),
            ('payment_recipient', "TEXT NOT NULL DEFAULT ''"),
            ('paid_on', "TEXT NOT NULL DEFAULT ''"),
            ('payment_ref', "TEXT NOT NULL DEFAULT ''"),
            ('vat_rate', 'INTEGER CHECK(vat_rate IN (0,8,10))'),
        ):
            if key not in columns:
                db.execute(f'ALTER TABLE procurement_requests ADD COLUMN {key} {definition}')
        if 'vat_rate' not in {row[1] for row in db.execute('PRAGMA table_info(procurement_lines)')}:
            db.execute('ALTER TABLE procurement_lines ADD COLUMN vat_rate INTEGER CHECK(vat_rate IN (0,8,10))')


def reviewer_roles(user):
    if user[1] == 'admin':
        return set(GROUPS)
    team = user[4]
    if team == 'planning':
        return {'planning'}
    if team == 'finance-hr':
        return {'finance'}
    return {'executive'} if is_ceo(user) else set()


def can_record_direct_payment(user):
    return user[4] == 'finance-hr' and (
        user[1] == 'admin' or user[2] is None or 'finance' in user[2].split(',')
    )


def request_row(db, identity):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute('SELECT * FROM procurement_requests WHERE id=?', (identity,)).fetchone()


def visible(user, row):
    return row['author'] == user[0] or (row['state'] != 'draft' and bool(reviewer_roles(user)))


def allowed_actions(user, row):
    if row['state'] == 'payment' and not can_record_direct_payment(user):
        return {'return_direct': 'returned'} if 'executive' in reviewer_roles(user) else {}
    group, actions = TRANSITIONS.get(row['state'], ('', {}))
    if group == 'requester':
        return actions if row['author'] == user[0] else {}
    return actions if group in reviewer_roles(user) else {}


def date_value(value, label='ngày cần hoàn thành'):
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError(f'Chọn {label} hợp lệ.') from error


def number(value, label, *, required=False):
    value = value.strip()
    if not value and not required:
        return None
    if re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{3}){1,4}', value):
        value = value.replace('.', '')
    if not re.fullmatch(r'[0-9]{1,14}', value):
        raise ValueError(f'{label} cần là số nguyên không âm, tính bằng đồng.')
    return int(value)


def request_lines(db, identity):
    return db.execute("""SELECT line,material,name,pack,quantity,unit,price,vat_rate FROM procurement_lines
                         WHERE request=? ORDER BY line""", (identity,)).fetchall()


def line_amount(quantity, price):
    if price is None:
        return None
    return int((Decimal(quantity) * price).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def material_total(lines):
    if not lines or any(line[6] is None for line in lines):
        return None
    return sum(line_amount(line[4], line[6]) for line in lines)


def vat_rate(value, label='Thuế suất VAT'):
    if not value:
        return None
    if value not in {str(rate) for rate in VAT_RATES}:
        raise ValueError(f'{label}: chọn 0%, 8% hoặc 10%.')
    return int(value)


def tax_amount(subtotal, rate):
    if subtotal is None or rate is None:
        return None
    return (subtotal * rate + 50) // 100


def material_vat(lines):
    if not lines or any(line[6] is None or line[7] is None for line in lines):
        return None
    return sum(tax_amount(line_amount(line[4], line[6]), line[7]) for line in lines)


def proposed_vat(fields, subtotal):
    rate = vat_rate(fields.get('vat_rate', ''))
    amount = tax_amount(subtotal, rate) if rate is not None else number(fields.get('vat', ''), 'Thuế VAT')
    return amount or 0, rate


def direct_material_problem(row, lines):
    if row['kind'] != 'purchase':
        return ''
    total = material_total(lines)
    if total is None:
        return 'Chưa đủ đơn giá vật tư. Trả hồ sơ để bổ sung và trình duyệt lại.'
    if total != row['estimate']:
        return (f'Tiền hàng theo vật tư là {money(total)} trước VAT, '
                f'trong khi hồ sơ ghi {money(row["estimate"])} trước VAT. Trả hồ sơ để tính lại và trình duyệt lại.')
    tax = material_vat(lines)
    if tax is not None and tax != (row['vat'] or 0):
        return (f'VAT theo vật tư là {money(tax)}, trong khi hồ sơ ghi {money(row["vat"])}. '
                'Trả hồ sơ để tính lại và trình duyệt lại.')
    return ''


def identifier(value):
    if not value:
        return None
    if not re.fullmatch(r'[0-9]{1,18}', value):
        raise ValueError('Mã liên kết không hợp lệ.')
    return int(value)


def direct_recipient(fields, *, required):
    recipient = field(fields, 'payment_recipient', 180)
    if required and not recipient:
        raise ValueError('Nhập tên đơn vị hoặc người nhận tiền.')
    return recipient


def request_fields(db, user, fields):
    department = fields.get('department', '')
    if department not in user_departments(user) and not (user[1] == 'admin' and department in DEPARTMENTS):
        raise ValueError('Chọn phòng đề xuất đã được phân công cho tài khoản.')
    kind, urgency = fields.get('kind'), fields.get('urgency')
    if kind not in KINDS or urgency not in URGENCIES:
        raise ValueError('Chọn loại đề xuất và mức độ ưu tiên.')
    title = field(fields, 'title', 180, required=True)
    reason = field(fields, 'reason', 2000, required=True)
    equipment = field(fields, 'equipment', 160, required=kind == 'repair')
    location = field(fields, 'location', 160)
    impact = field(fields, 'impact', 500)
    due = date_value(fields.get('due', ''))
    lines = []
    if kind == 'purchase':
        for line in range(1, MAX_LINES + 1):
            material = identifier(fields.get(f'material_{line}', ''))
            name = field(fields, f'name_{line}', 180)
            quantity = field(fields, f'quantity_{line}', 32).replace(',', '.')
            price = number(fields.get(f'price_{line}', ''), 'Đơn giá dự kiến')
            rate = vat_rate(fields.get(f'vat_rate_{line}', ''), f'VAT dòng {line}')
            unit = field(fields, f'unit_{line}', 40)
            pack = field(fields, f'pack_{line}', 160)
            if not any((material, name, quantity, unit, pack, price is not None, rate is not None)):
                continue
            if material:
                row = db.execute('SELECT name,unit,pack FROM purchase_materials WHERE id=?', (material,)).fetchone()
                if not row:
                    raise ValueError('Mã vật tư không tồn tại.')
                name, unit, pack = row
            if not name or not unit or not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,4})?', quantity) or Decimal(quantity) <= 0:
                raise ValueError(f'Dòng {line}: nhập tên vật tư, đơn vị và số lượng lớn hơn 0.')
            if rate is not None and price is None:
                raise ValueError(f'Dòng {line}: nhập đơn giá để tính VAT.')
            lines.append((line, material, name, pack, quantity, unit, price, rate))
        if not lines:
            raise ValueError('Nhập ít nhất một dòng vật tư.')
    return (department, kind, title, reason, urgency, due, equipment, location, impact), lines


def add_event(db, identity, actor, action, note, attachment, groups=(), requester=''):
    filename, data = validated_attachment(attachment)
    event = db.execute('INSERT INTO procurement_events(request,actor,action,note,name,data) VALUES (?,?,?,?,?,?)',
                       (identity, actor, action, note, filename, attachment_store.put(db, data))).lastrowid
    if not groups and not requester:
        return
    recipients = {requester} if requester else set()
    if groups:
        for colleague in db.execute("""
            SELECT username,role,modules,full_name,department,position FROM users
            WHERE active=1 AND department IN ('planning','finance-hr','management')
        """):
            eligible = reviewer_roles(colleague) & set(groups)
            if eligible and (action != 'approve_direct' or can_record_direct_payment(colleague)):
                recipients.add(colleague[0])
    db.executemany('INSERT INTO procurement_notices(event,username) VALUES (?,?)',
                   [(event, recipient) for recipient in recipients if recipient != actor])


def save_request(db, user, identity, fields, attachment):
    action, actor = fields.get('action'), user[0]
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = request_row(db, identity) if identity else None
        if identity and (not row or not visible(user, row)):
            raise PermissionError
        if row and str(row['revision']) != fields.get('revision'):
            raise ValueError('Hồ sơ đã được cập nhật. Tải lại trang rồi thử lại.')
        if not row or (action == 'submit' and row['state'] in ('draft', 'returned')):
            if not row and action not in ('draft', 'submit'):
                raise PermissionError
            if row and action not in allowed_actions(user, row):
                raise PermissionError
            values, lines = request_fields(db, user, fields)
            plan = identifier(fields.get('plan')) if not row else row['plan']
            if plan and not db.execute("""SELECT 1 FROM personal_plans p WHERE p.id=? AND
                    (p.owner=? OR EXISTS(SELECT 1 FROM personal_plan_invites WHERE plan=p.id AND username=? AND response='accepted'))""",
                    (plan, actor, actor)).fetchone():
                raise PermissionError
            route = 'direct' if values[1] == 'expense' else fields.get('route', row['route'] if row else 'standard')
            if route not in ROUTES:
                raise ValueError('Chọn luồng xử lý hợp lệ.')
            recipient, estimate, vat, rate = '', None, None, None
            if route == 'direct':
                if row and db.execute('SELECT 1 FROM supplier_obligations WHERE procurement=?', (identity,)).fetchone():
                    raise ValueError('Hồ sơ đã liên kết với đề nghị thanh toán NCC.')
                recipient = direct_recipient(fields, required=action == 'submit')
                if values[1] == 'purchase':
                    estimate = material_total(lines)
                    if action == 'submit' and estimate is None:
                        raise ValueError('Nhập đơn giá cho từng dòng vật tư trước khi trình duyệt chi.')
                    if estimate is not None and estimate >= 10**14:
                        raise ValueError('Tổng tiền vật tư trước VAT vượt phạm vi cho phép.')
                    vat = material_vat(lines)
                    if action == 'submit' and vat is None:
                        raise ValueError('Chọn thuế suất VAT cho từng dòng vật tư, kể cả dòng 0%.')
                else:
                    estimate = number(fields.get('estimate', ''), 'Số tiền đề xuất trước VAT', required=action == 'submit')
                    vat, rate = proposed_vat(fields, estimate)
                if action == 'submit' and estimate + vat <= 0:
                    raise ValueError('Số tiền đề xuất phải lớn hơn 0.')
            elif row and row['route'] == 'standard':
                estimate, vat, rate = row['estimate'], row['vat'], row['vat_rate']
            state = ('direct_review' if route == 'direct' else 'planning') if action == 'submit' else 'draft'
            if not row:
                identity = db.execute("""INSERT INTO procurement_requests(author,department,kind,title,reason,urgency,due,
                    equipment,location,impact,cost_department,plan,state,route,payment_recipient,estimate,vat,vat_rate)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (actor, *values, values[0], plan, state, route, recipient, estimate, vat, rate)).lastrowid
            else:
                db.execute("""UPDATE procurement_requests SET department=?,kind=?,title=?,reason=?,urgency=?,due=?,
                    equipment=?,location=?,impact=?,cost_department=?,state=?,route=?,payment_recipient=?,estimate=?,vat=?,
                    vat_rate=?,revision=revision+1 WHERE id=?""", (*values, values[0], state, route, recipient, estimate, vat, rate, identity))
                if route != row['route']:
                    db.execute('UPDATE procurement_requests SET method=NULL,supplier=NULL,budget=NULL,approach=NULL WHERE id=?',
                               (identity,))
                db.execute('DELETE FROM procurement_lines WHERE request=?', (identity,))
            db.executemany("""INSERT INTO procurement_lines(request,line,material,name,pack,quantity,unit,price,vat_rate)
                              VALUES (?,?,?,?,?,?,?,?,?)""", [(identity, *line) for line in lines])
            groups = {'planning': ('planning', 'finance'), 'direct_review': ('executive',)}.get(state, ())
            audit_action = 'submit_direct' if state == 'direct_review' else action
            add_event(db, identity, actor, audit_action, '', attachment, groups)
            return identity
        actions = allowed_actions(user, row)
        if action not in actions:
            raise PermissionError
        if row['kind'] == 'purchase' and action in ('approve_direct', 'pay_direct'):
            problem = direct_material_problem(row, request_lines(db, identity))
            if problem:
                raise ValueError(problem)
        note = field(fields, 'note', 2000, required=action in NOTE_REQUIRED)
        if action in ('send_finance', 'internal'):
            method = fields.get('method')
            permitted = {'purchase': {'buy', 'stock'}, 'repair': {'external', 'internal'}}[row['kind']]
            if method not in permitted or (action == 'internal' and method not in ('stock', 'internal')):
                raise ValueError('Chọn phương án phù hợp với loại đề xuất.')
            estimate = number(fields.get('estimate', ''), 'Dự toán trước VAT', required=action == 'send_finance')
            vat, rate = proposed_vat(fields, estimate)
            if action == 'internal' and (estimate or vat):
                raise ValueError('Phương án có phát sinh chi phí cần trình duyệt.')
            cost = fields.get('cost_department') or row['department']
            supplier = identifier(fields.get('supplier'))
            budget = identifier(fields.get('budget'))
            if (cost not in DEPARTMENTS or (supplier and not db.execute('SELECT 1 FROM suppliers WHERE id=?', (supplier,)).fetchone())
                    or (budget and not db.execute('SELECT 1 FROM purchase_budgets WHERE id=?', (budget,)).fetchone())):
                raise ValueError('Kiểm tra phòng chịu chi phí, nhà cung cấp hoặc mã dự chi.')
            approach = field(fields, 'approach', 2000, required=True)
            db.execute("""UPDATE procurement_requests SET method=?,supplier=?,budget=?,estimate=?,vat=?,vat_rate=?,cost_department=?,approach=?
                          WHERE id=?""", (method, supplier, budget, estimate or 0, vat, rate, cost, approach, identity))
            note = f'{METHODS[method]} · Dự toán {money((estimate or 0) + vat)}\n{approach}\n{note}'.strip()
        if action == 'approve_direct':
            total = (row['estimate'] or 0) + (row['vat'] or 0)
            if total <= 0:
                raise ValueError('Chỉ giao chi trực tiếp khi số tiền duyệt lớn hơn 0.')
            if db.execute('SELECT 1 FROM supplier_obligations WHERE procurement=?', (identity,)).fetchone():
                raise ValueError('Hồ sơ đã liên kết với đề nghị thanh toán NCC.')
            recipient = row['payment_recipient']
            if row['route'] == 'standard':
                recipient = direct_recipient(fields, required=True)
            db.execute("UPDATE procurement_requests SET route='direct',payment_recipient=? WHERE id=?", (recipient, identity))
            note = f'Duyệt chi tối đa {money(total)} cho {recipient}\n{note}'.strip()
        if action in ('close', 'pay_direct'):
            actual = number(fields.get('actual', ''), 'Thực tế trước VAT', required=True)
            vat = number(fields.get('actual_vat', ''), 'VAT thực tế') or 0
            if action == 'pay_direct':
                if not 0 < actual + vat <= (row['estimate'] or 0) + (row['vat'] or 0):
                    raise ValueError('Số tiền chi phải lớn hơn 0 và không được vượt số tiền đã duyệt.')
                paid_on = date_value(fields.get('paid_on', ''), 'ngày chi')
                if paid_on > today():
                    raise ValueError('Ngày chi không thể ở tương lai.')
                reference = field(fields, 'payment_ref', 120)
                if not reference:
                    raise ValueError('Nhập số chứng từ hoặc mã giao dịch.')
                db.execute('UPDATE procurement_requests SET paid_on=?,payment_ref=? WHERE id=?',
                           (paid_on, reference, identity))
                note = f'{paid_on} · {reference}\n{note}'.strip()
            elif row['estimate'] == 0 and actual + vat > 0 and row['method'] in ('stock', 'internal'):
                approved = db.execute("""SELECT 1 FROM procurement_events WHERE request=? AND action='approve' AND id >
                    coalesce((SELECT max(id) FROM procurement_events WHERE request=? AND action='internal'),0)""",
                    (identity, identity)).fetchone()
                if not approved:
                    raise ValueError('Chi phí phát sinh phải được trình duyệt trước khi chốt.')
            db.execute('UPDATE procurement_requests SET actual=?,actual_vat=? WHERE id=?', (actual, vat, identity))
            note = f'Thực tế {money(actual + vat)}\n{note}'.strip()
        target = actions[action]
        group = TRANSITIONS.get(target, ('', {}))[0]
        groups = ('executive',) if action == 'pay_direct' else (group,) if group in GROUPS else ()
        add_event(db, identity, actor, action, note, attachment, groups, row['author'])
        db.execute('UPDATE procurement_requests SET state=?,revision=revision+1 WHERE id=?', (target, identity))
        return identity


def money(amount):
    return '—' if amount is None else f'{amount:,}'.replace(',', '.') + ' ₫'


def options(choices, selected=''):
    return ''.join(f'<option value="{escape(str(key))}"{" selected" if str(key) == str(selected) else ""}>'
                   f'{escape(label)}</option>' for key, label in choices.items())


def notice_query(user, event=None):
    roles = reviewer_roles(user)
    pending = [stage for stage, (group, _) in TRANSITIONS.items() if group in roles
               and (stage != 'payment' or can_record_direct_payment(user))]
    scope = {'actor': user[0], 'reviewer': bool(roles), 'event': event}
    scope.update({f'stage_{index}': stage for index, stage in enumerate(pending)})
    stages = ','.join(f':stage_{index}' for index in range(len(pending)))
    current = f"""UNION SELECT (
        SELECT max(e.id) FROM procurement_events e WHERE e.request=r.id
    ) FROM procurement_requests r WHERE r.state IN ({stages})""" if pending else ''
    requested = 'event=:event' if event is not None else 'seen=0'
    candidates = f"""WITH candidates(event) AS (
        SELECT event FROM procurement_notices WHERE username=:actor AND {requested}
        {current}
    ) """
    visible_notices = """FROM candidates c JOIN procurement_events e ON e.id=c.event
        JOIN procurement_requests r ON r.id=e.request
        LEFT JOIN procurement_notices n ON n.event=e.id AND n.username=:actor
        WHERE (r.author=:actor OR (:reviewer AND r.state<>'draft'))
          AND (n.event IS NOT NULL OR e.actor<>:actor)"""
    return candidates, visible_notices, scope


def notice_rows(db, user):
    candidates, visible_notices, scope = notice_query(user)
    title = """CASE e.action WHEN 'approve_direct' THEN 'Duyệt chi trực tiếp · '
              WHEN 'pay_direct' THEN 'Đã xác nhận chi · ' ELSE '' END || r.title"""
    return db.execute(candidates + f'SELECT e.request,{title},e.id ' + visible_notices
                      + ' AND coalesce(n.seen,0)=0 ORDER BY e.id DESC LIMIT 50', scope).fetchall()


def notice_summary(db, user):
    candidates, visible_notices, scope = notice_query(user)
    return db.execute(candidates + 'SELECT count(*),coalesce(max(e.id),0) ' + visible_notices
                      + ' AND coalesce(n.seen,0)=0', scope).fetchone()


def read_notices(db, user, event=None):
    candidates, visible_notices, scope = notice_query(user, event)
    if event is None:
        db.execute(candidates + 'INSERT INTO procurement_notices(event,username,seen) SELECT e.id,:actor,1 '
                   + visible_notices + ' AND coalesce(n.seen,0)=0 ON CONFLICT(event,username) DO UPDATE SET seen=1', scope)
        return None
    row = db.execute(candidates + 'SELECT e.request ' + visible_notices + ' AND e.id=:event', scope).fetchone()
    if row:
        with db:
            db.execute('INSERT INTO procurement_notices VALUES (?,?,1) ON CONFLICT(event,username) DO UPDATE SET seen=1',
                       (event, user[0]))
        return row[0]
    return None
