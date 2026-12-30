import attachment_store
import re
import sqlite3
from datetime import date

import quotation_costing
import customer_materials
import quotation_drafts
import quotation_pdf
import quotation_margins
import quote_intake
from auth import has_department_membership, user_departments, is_ceo
import sales_care
from products import today
from quotation_briefs import DOCUMENT_FIELDS
from quotation_products import QuoteFieldError
from records import field, validated_attachment
from workplace import direct_recipients


STATES = {
    'waiting': 'Chờ KHVT – Kho tiếp nhận', 'pricing': 'Đang tính giá',
    'clarify': 'Chờ Kinh doanh bổ sung', 'approval': 'Chờ duyệt',
    'finance_review': 'Chờ KT–NS kiểm tra',
    'ready': 'Đã trả Kinh doanh', 'final_review': 'Chờ Tổng giám đốc duyệt cuối',
    'content_approved': 'Đã duyệt nội dung · Chưa có bản gửi khách',
    'final_approved': 'Đã duyệt cuối · Chờ gửi khách', 'sales_hold': 'Tạm giữ · Chờ lãnh đạo xem',
    'sent': 'Đã gửi khách',
}
ACTIONS = {
    'create': 'Gửi yêu cầu', 'assign': 'Phân công', 'receive': 'Tiếp nhận',
    'clarify': 'Yêu cầu bổ sung', 'reply': 'Gửi thông tin bổ sung',
    'return': 'Ghi kết quả tính giá', 'approve': 'Duyệt báo giá',
    'reject': 'Trả lại để tính giá', 'sent': 'Xác nhận đã gửi khách',
    'submit_final': 'Trình Tổng giám đốc duyệt cuối', 'approve_final': 'Duyệt cuối báo giá',
    'approve_content': 'Duyệt nội dung và chuyển Kinh doanh',
    'publish_existing': 'Duyệt PDF có sẵn để gửi khách',
    'attach_signed': 'Bổ sung bản báo giá đã ký',
    'request_pdf': 'Đề nghị KHVT – Kho lập bản gửi khách',
    'return_final': 'Trả lại Kinh doanh',
    'hold': 'Tạm giữ báo giá', 'release_hold': 'Xử lý báo giá tạm giữ',
    'attach_result': 'Bổ sung tệp kết quả',
    'expand_fee': 'Lập phiên bản giá thành phẩm',
    'revise': 'Tạo phiên bản mới',
    'finance_approve': 'Duyệt và trả Kinh doanh', 'finance_return': 'Trả KHVT – Kho chỉnh sửa',
    'finance_reassign': 'Đổi người kiểm tra KT–NS',
    'signer_reassign': 'Đổi người ký báo giá', 'sales_reassign': 'Đổi người nhận Kinh doanh',
    'sales_propose': 'Đề xuất điều chỉnh giá bán',
}
RELEASED_PRICES = ('ready', 'final_review', 'final_approved', 'sent')
QUOTE_FINANCE_PERMISSION = 'quote_finance_review'


def initialize_quotes(db):
    sales_care.initialize(db)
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
        CREATE TABLE IF NOT EXISTS quotation_finance_settings (
            id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
        );
        CREATE TABLE IF NOT EXISTS quotation_requirement_files (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL, ordinal INTEGER NOT NULL,
            name TEXT NOT NULL, data BLOB NOT NULL, PRIMARY KEY(quotation_id,version,ordinal),
            FOREIGN KEY(quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS quotation_finance_workflows (
            quotation_id INTEGER PRIMARY KEY REFERENCES quotations(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS quotation_finance_reviews (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL, reviewer TEXT NOT NULL, preparer TEXT NOT NULL,
            decision TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '',
            feedback_name TEXT, feedback_data BLOB, decided_at TEXT,
            prices TEXT NOT NULL, internal_cost TEXT NOT NULL, valid_until TEXT NOT NULL, lead_time TEXT NOT NULL,
            result_name TEXT, result_data BLOB, result_recipient TEXT NOT NULL,
            PRIMARY KEY(quotation_id,version),
            FOREIGN KEY(quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS quotation_signing_workflows (
            quotation_id INTEGER PRIMARY KEY REFERENCES quotations(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS quotation_signatures (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL,
            signer TEXT NOT NULL REFERENCES users(username), signed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            name TEXT NOT NULL, data BLOB NOT NULL,
            PRIMARY KEY(quotation_id, version),
            FOREIGN KEY(quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS quotation_content_approvals (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL,
            approver TEXT NOT NULL REFERENCES users(username),
            approved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            published_pdf INTEGER NOT NULL DEFAULT 0 CHECK(published_pdf IN (0,1)),
            PRIMARY KEY(quotation_id,version),
            FOREIGN KEY(quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
        );
        CREATE TRIGGER IF NOT EXISTS quotation_signature_gate
        BEFORE UPDATE OF state,version ON quotations
        WHEN EXISTS(SELECT 1 FROM quotation_signing_workflows WHERE quotation_id=NEW.id)
             AND (NEW.state IN ('approval','ready') OR (NEW.state IN ('final_approved','sent') AND NOT EXISTS(
                 SELECT 1 FROM quotation_signatures WHERE quotation_id=NEW.id AND version=NEW.version)))
        BEGIN
            SELECT RAISE(ABORT,'invalid state for a quotation requiring a signature');
        END;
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
    quotation_costing.initialize(db)
    quotation_margins.initialize(db)
    quote_intake.initialize(db)
    quotation_drafts.initialize(db)


def is_finance_reviewer(user):
    return QUOTE_FINANCE_PERMISSION in (user[2] or '').split(',') and 'finance-hr' in user_departments(user)


def finance_reviewers(db):
    return [(user[0], user[3]) for user in db.execute("""
        SELECT username,role,modules,full_name,department,position FROM users
        WHERE active=1 AND role='member' ORDER BY full_name,username
    """) if is_finance_reviewer(user)]


def signing_accounts(db):
    return dict(db.execute("""SELECT username,coalesce(nullif(full_name,''),username) FROM users
        WHERE active=1 AND department='management' AND instr(',' || modules || ',', ',quote_final_approval,')>0
        AND instr(',' || modules || ',', ',tasks,')>0 AND instr(',' || modules || ',', ',reports,')>0
        ORDER BY full_name,username"""))


def selected_signer(db, selected):
    signers = signing_accounts(db)
    signer = selected or (next(iter(signers)) if len(signers) == 1 else '')
    if signer not in signers:
        raise ValueError('Chọn người ký báo giá thuộc BOD đã được cấp quyền và đang hoạt động.')
    return signer


def finance_enabled(db):
    row = db.execute('SELECT enabled FROM quotation_finance_settings WHERE id=1').fetchone()
    return bool(row and row[0])


def set_finance_enabled(db, enabled):
    with db:
        db.execute('BEGIN IMMEDIATE')
        if enabled and not finance_reviewers(db):
            raise ValueError('Cấp quyền kiểm tra báo giá cho ít nhất một tài khoản KT–NS trước khi bật luồng.')
        db.execute('INSERT INTO quotation_finance_settings VALUES (1,?) ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled', (enabled,))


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
    return 'finance' if is_finance_reviewer(user) else ''


def quote_visible(quote, user, role):
    return role != 'finance' or quote['finance_reviewer'] == user[0]


def responsible_sales(quote, actor):
    return bool(actor) and actor in (quote['requester'], quote['customer_owner'], quote['result_recipient'],
                                     quote['owner'] if quote['task_department'] == 'sales' else None)


def quote_details_visible(quote, user, role):
    """Use current assignments for the entire request, including unlabelled files and past versions.

    Finance also requires a reviewer match on each individual version.
    """
    actor = user[0]
    if role == 'sales':
        return responsible_sales(quote, actor)
    if role == 'finance':
        return actor == quote['finance_reviewer']
    if role == 'management':
        if is_ceo(user):
            return True
        if not quote['signature_required'] and quote['state'] == 'approval':
            return True  # Legacy approval is routed to the management department.
        if 'quote_final_approval' not in (user[2] or '').split(','):
            return False
        return (not quote['signature_required'] or actor in (quote['content_approver'], quote['current_signer'])
                or (quote['task_department'] == 'management' and actor == quote['owner']))
    return role in ('admin', 'planning')


def finance_version_visible(db, identity, version, actor):
    return bool(db.execute('SELECT 1 FROM quotation_finance_reviews WHERE quotation_id=? AND version=? AND reviewer=?',
                           (identity, version, actor)).fetchone())


def approval_pdf_visible(db, quote, role, actor, version):
    if role in ('admin', 'planning'):
        return True
    if role == 'finance':
        return finance_version_visible(db, quote['id'], version, actor)
    if role != 'management':
        return False
    return (quote['state'] == 'final_review' and quote['owner'] == actor and quote['version'] == version
            or db.execute('SELECT 1 FROM quotation_signatures WHERE quotation_id=? AND version=? AND signer=?',
                          (quote['id'], version, actor)).fetchone() is not None)


def finance_feedback_file(db, identity, version):
    return db.execute('SELECT feedback_name,feedback_data FROM quotation_finance_reviews WHERE quotation_id=? AND version=? AND feedback_data IS NOT NULL',
                      (identity, version)).fetchone()


def finance_draft_file(db, identity, version):
    return db.execute('SELECT result_name,result_data FROM quotation_finance_reviews WHERE quotation_id=? AND version=? AND result_data IS NOT NULL',
                      (identity, version)).fetchone()


def sales_recipients(db):
    return db.execute("""
        SELECT username,full_name FROM users WHERE active=1 AND department='sales'
        AND (modules IS NULL OR (instr(',' || modules || ',', ',tasks,')>0
          AND (instr(',' || modules || ',', ',sales,')>0 OR instr(',' || modules || ',', ',crm,')>0)))
        ORDER BY full_name,username
    """).fetchall()


def result_visible(quote, version, role):
    return (role in ('admin', 'planning', 'management', 'finance') or
            (role == 'sales' and (version < quote['version'] or quote['state'] in RELEASED_PRICES)))


def state_label(quote):
    if quote['costed']:
        if quote['state'] == 'final_review':
            return 'Chờ duyệt PDF báo giá'
        if quote['state'] == 'final_approved':
            return 'PDF đã duyệt · Chờ gửi khách'
    if quote['signature_required']:
        if quote['state'] == 'final_review':
            return 'Chờ ký báo giá hoặc duyệt nội dung'
        if quote['state'] == 'final_approved':
            return 'PDF đã duyệt · Chưa ký · Chờ gửi khách' if quote['published_pdf'] else 'Đã ký · Chờ gửi khách'
    return STATES[quote['state']]


def signed_files(db, identity, user, role, version=None):
    content = ',s.data' if version is not None else ''
    return db.execute(f"""SELECT s.version,s.name,s.signer,s.signed_at{content} FROM quotation_signatures s
        JOIN quotations q ON q.id=s.quotation_id JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=s.version
        WHERE q.id=:identity AND (:version IS NULL OR s.version=:version)
          AND (:role<>'sales' OR s.version<>q.version OR q.state IN ('final_approved','sent'))
          AND (:role<>'sales' OR (s.version=q.version AND q.state IN ('final_approved','sent')) OR NOT EXISTS (
              SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=s.quotation_id AND e.version=s.version))
          AND (:role<>'sales' OR v.result_recipient=:actor OR (q.requester=:actor AND NOT EXISTS (
              SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=s.quotation_id AND e.version=s.version)))
          AND (:role<>'finance' OR EXISTS(SELECT 1 FROM quotation_finance_reviews f
              WHERE f.quotation_id=q.id AND f.version=s.version AND f.reviewer=:actor))
        ORDER BY s.version DESC""", dict(identity=identity, version=version, role=role, actor=user[0]))


QUOTE_SELECT = """
    SELECT q.id,q.customer_id,q.opportunity_id,q.requester,q.version,
           CASE WHEN f.decision='pending' AND q.state='pricing' THEN 'finance_review' ELSE q.state END AS state,
           c.name AS customer, v.product, v.specification, v.quantity, v.due,
           v.prices, v.internal_cost, v.valid_until, v.lead_time, v.file_name,v.result_recipient,
           v.sales_price,v.market_comparison,
           t.owner, t.revision, w.quotation_id IS NOT NULL AS finance_required, sg.quotation_id IS NOT NULL AS signature_required,
           f.reviewer AS finance_reviewer, f.decision AS finance_decision, f.preparer AS finance_preparer,
           e.quotation_id IS NOT NULL AS costed, json_extract(e.snapshot, '$.quote_mode') AS price_scope,
           ca.approver AS content_approver, ca.published_pdf,
           lower(substr(v.result_name,-4))='.pdf' AS existing_pdf,
           c.owner AS customer_owner,t.department AS task_department,s.signer AS current_signer
    FROM quotations q JOIN customers c ON c.id=q.customer_id
    JOIN quotation_versions v ON v.quotation_id=q.id AND v.version=q.version
    JOIN workplace_tasks t ON t.id=q.id
    LEFT JOIN quotation_finance_workflows w ON w.quotation_id=q.id
    LEFT JOIN quotation_signing_workflows sg ON sg.quotation_id=q.id
    LEFT JOIN quotation_finance_reviews f ON f.quotation_id=q.id AND f.version=q.version
    LEFT JOIN quotation_cost_estimates e ON e.quotation_id=q.id AND e.version=q.version
    LEFT JOIN quotation_content_approvals ca ON ca.quotation_id=q.id AND ca.version=q.version
    LEFT JOIN quotation_signatures s ON s.quotation_id=q.id AND s.version=q.version
"""


def quote_rows(db, identity=None):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(QUOTE_SELECT + """
        WHERE (? IS NULL OR q.id=?) ORDER BY q.state='sent', v.due, q.id DESC
    """, (identity, identity))


def quote_list_rows(db, *, search_products=False):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(f"""
        SELECT q.id,q.customer_id,q.customer,q.product,q.due,q.owner,q.state,
               q.finance_reviewer,q.signature_required,q.costed,q.published_pdf,
               COALESCE(NULLIF(u.full_name,''),q.owner) AS owner_name,i.data AS intake_data
        FROM ({QUOTE_SELECT}) q LEFT JOIN users u ON u.username=q.owner
        LEFT JOIN quotation_intakes i ON ? AND i.quotation_id=q.id AND i.version=q.version
        ORDER BY q.state='sent',q.due,q.id DESC
    """, (search_products,))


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
        if db.execute('SELECT 1 FROM customer_po_lines WHERE source LIKE ? LIMIT 1', (f'quote:{identity}:%',)).fetchone():
            raise ValueError('Báo giá đã được dùng để lập đơn bán hàng và cần giữ lại để đối chiếu.')
        db.execute("DELETE FROM sales_care WHERE kind='quote' AND source_id=?", (identity,))
        db.execute('DELETE FROM quotation_finance_reviews WHERE quotation_id=?', (identity,))
        db.execute('DELETE FROM quotation_finance_workflows WHERE quotation_id=?', (identity,))
        db.execute('DELETE FROM quotation_requirement_files WHERE quotation_id=?', (identity,))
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


def quote_expired(valid_until, current=None):
    """Stored ISO dates include the entire last day in Vietnam. Older files may have no date."""
    return bool(valid_until and valid_until < (current or today()))


def request_text(fields, key, label, limit, *, required=False):
    try:
        return field(fields, key, limit, required=required)
    except ValueError as error:
        raise QuoteFieldError(key, f'Nhập {label}, tối đa {limit} ký tự.') from error


def validate_spec(fields, intake=None):
    if intake and 'products' in intake:
        items = intake['products']
        suffix = f' · +{len(items) - 1} dòng' if len(items) > 1 else ''
        product = items[0]['name'] + suffix
        specification = items[0]['specification'] if len(items) == 1 else 'Xem từng sản phẩm và quy cách trong phiếu đầu vào.'
    else:
        product = request_text(fields, 'product', 'tên sản phẩm', 160, required=True)
        specification = request_text(fields, 'specification', 'quy cách và yêu cầu', 2000, required=True)
    quantity = (quote_intake.quantity_text(intake) if intake
                else request_text(fields, 'quantity', 'số lượng cần báo giá', 100, required=True))
    try:
        due = quote_date(fields, 'due', 'Hạn khách cần báo giá')
    except ValueError as error:
        raise QuoteFieldError('due', 'Chọn hạn khách cần báo giá hoặc nhập theo ngày/tháng/năm.') from error
    return product, specification, quantity, due


def numeric_id(value):
    return int(value) if re.fullmatch(r'[0-9]{1,18}', value) else None


def save_version(db, identity, version, specification, files, market='', intake=None):
    first = files[0] if files else (None, None)
    db.execute("""
        INSERT INTO quotation_versions(quotation_id,version,product,specification,quantity,due,file_name,file_data,market_comparison)
        VALUES (?,?,?,?,?,?,?,?,?)
    """, (identity, version, *specification, first[0], attachment_store.put(db, first[1]), market))
    db.executemany('INSERT INTO quotation_requirement_files VALUES (?,?,?,?,?)',
                   [(identity, version, ordinal, name, attachment_store.put(db, data)) for ordinal, (name, data) in enumerate(files[1:], 2)])
    quote_intake.save(db, identity, version, intake, files)


def copy_requirements(db, identity, version):
    previous = version - 1
    db.execute('''INSERT INTO quotation_versions(quotation_id,version,product,specification,quantity,due,file_name,file_data,market_comparison,sales_price)
        SELECT quotation_id,?,product,specification,quantity,due,file_name,file_data,market_comparison,sales_price
        FROM quotation_versions WHERE quotation_id=? AND version=?''', (version, identity, previous))
    db.execute('''INSERT INTO quotation_requirement_files
        SELECT quotation_id,?,ordinal,name,data FROM quotation_requirement_files
        WHERE quotation_id=? AND version=?''', (version, identity, previous))
    quote_intake.copy(db, identity, previous, version)


def record_event(db, identity, actor, action, sender, target, note, progress):
    db.execute("""
        INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress)
        VALUES (?,?,?,?,?,?,?)
    """, (identity, action, actor, sender, target, note, progress))


def create_quote(db, user, fields, attachment=None):
    intake = quote_intake.read(fields)
    specification = validate_spec(fields, intake)
    market = request_text(fields, 'market_comparison', 'căn cứ giá hoặc so sánh thị trường', 3000)
    files = quote_intake.request_files(attachment)
    product, _, _, due = specification
    customer = numeric_id(fields.get('customer_id', ''))
    opportunity = numeric_id(fields.get('opportunity_id', ''))
    with db:
        db.execute('BEGIN IMMEDIATE')
        draft_id = None
        if fields.get('draft_id'):
            draft_id, files = quotation_drafts.submit(db, user[0], fields, files)
        if fields.get('opportunity_id') and not db.execute(
            'SELECT 1 FROM opportunities WHERE id=? AND customer_id=?', (opportunity, customer)
        ).fetchone():
            raise ValueError('Cơ hội không thuộc khách hàng đã chọn.')
        if not db.execute('SELECT 1 FROM customers WHERE id=?', (customer,)).fetchone():
            raise QuoteFieldError('customer_id', 'Chọn mã và tên khách hàng từ CRM.')
        if opportunity and db.execute('SELECT 1 FROM quotations WHERE opportunity_id=?', (opportunity,)).fetchone():
            raise ValueError('Cơ hội này đã có yêu cầu báo giá. Mở hồ sơ hiện có trong CRM.')
        identity = db.execute("""
            INSERT INTO workplace_tasks(title,description,origin,department,due)
            VALUES (?,?,'sales','planning',?)
        """, (f'Báo giá · {product}', 'Mở hồ sơ yêu cầu báo giá để xử lý.', due)).lastrowid
        db.execute('INSERT INTO quotations VALUES (?,?,?,?,?,1)', (identity, customer, opportunity, user[0], 'waiting'))
        db.execute('INSERT INTO quotation_finance_workflows VALUES (?)', (identity,))
        db.execute('INSERT INTO quotation_signing_workflows VALUES (?)', (identity,))
        save_version(db, identity, 1, specification, files, market, intake)
        if draft_id is not None:
            quotation_drafts.record_submission(db, user[0], draft_id, fields['draft_revision'], identity)
        record_event(db, identity, user[0], 'create', 'sales', 'planning', '', 0)
        if opportunity:
            db.execute("UPDATE opportunities SET stage='preparing' WHERE id=? AND stage IN ('new','preparing')", (opportunity,))
    return identity


def repeat_allowed(quote, user):
    return (quote and quote['state'] in ('final_approved', 'sent')
            and (user[1] == 'admin' or (user[4] == 'sales' and user[0] in (quote['requester'], quote['result_recipient']))))


def repeat_fields(db, identity, user):
    quote = get_quote(db, identity)
    if not repeat_allowed(quote, user):
        raise LookupError('Không tìm thấy báo giá đã duyệt.')
    intake = quote_intake.load(db, identity, quote['version'])
    values = {key: quote[key] for key in ('product', 'specification', 'quantity')}
    if intake:
        for item in intake.get('products', ()):
            item['values'].pop('bulk_date', None)
            for key in DOCUMENT_FIELDS:
                item['values'].pop(key, None)
            for material in item['values'].get('material_requests', ()):
                material.pop('expected_date', None)
        values.update(quote_intake.fields_for_revision(intake))
        values.update(intake_request_type='repeat', intake_required_delivery='')
    return values | {'customer_id': str(quote['customer_id'])}


def quote_actions(quote, user):
    actor, role, permissions, _, department, _ = user
    admin = role == 'admin'
    planning = admin or department == 'planning'
    sales = admin or department == 'sales'
    if sales and not admin and not responsible_sales(quote, actor):
        return []  # Older workflows also allow edits from the sales department.
    final_approver = admin or (department == 'management' and 'quote_final_approval' in (permissions or '').split(','))
    owner = quote['owner']
    state = quote['state']
    propose = ['sales_propose'] if quote['costed'] and sales and (admin or actor == quote['result_recipient']) else []
    expand = (['expand_fee'] if planning and state in ('final_approved', 'sent')
              and 'price_scope' in quote.keys() and quote['price_scope'] == 'fee'
              and (admin or actor == quote['finance_preparer']) else [])
    if state == 'finance_review':
        actions = ['finance_reassign'] if admin else []
        if is_finance_reviewer(user) and quote['finance_reviewer'] == actor:
            actions.extend(('finance_approve', 'finance_return'))
        return actions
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
        authorized = admin or actor in (owner, quote['requester'])
        if quote['signature_required'] and not authorized:
            return []
        return ['reply'] + (['revise'] if authorized else [])
    if state == 'approval' and (admin or department == 'management'):
        return ['approve', 'reject', 'attach_result'] if admin else ['approve', 'reject']
    if state == 'approval' and planning:
        return ['attach_result']
    if state == 'ready':
        return (['submit_final', 'revise'] if sales else []) + (['attach_result'] if planning and not quote['finance_required'] else [])
    if quote['signature_required']:
        if state == 'final_review':
            decision = ['approve_final', 'return_final'] if owner == actor and final_approver else []
            if decision and not quote['costed'] and quote['finance_decision']=='approved':
                decision.append('approve_content')
            return decision + (['signer_reassign', 'sales_reassign'] if admin else []) + propose
        if state == 'content_approved':
            if actor == quote['content_approver'] and final_approver:
                return ['attach_signed'] + (['publish_existing'] if quote['existing_pdf'] else [])
            if owner == actor and department == 'sales':
                return ['request_pdf', 'revise']
            return ['sales_reassign'] if admin else []
        if state == 'final_approved':
            return (['sent', 'revise', 'hold'] if owner == actor and department == 'sales'
                    else (['sales_reassign', 'revise'] if admin else [])) + propose + expand
        if state == 'sales_hold':
            decision = ['release_hold', 'return_final'] if owner == actor and final_approver else []
            return decision + (['signer_reassign', 'sales_reassign'] if admin else [])
        if state == 'sent':
            return (['revise'] if sales and (admin or actor in (owner, quote['requester'])) else []) + propose + expand
    if state == 'final_review' and final_approver:
        return ['approve_final', 'return_final']
    if state == 'final_approved' and sales:
        return ['sent', 'revise']
    if state == 'sent' and sales:
        return ['revise']
    return []


def costing_available(quote, user):
    return quote and quote['finance_required'] and quote['signature_required'] and 'return' in quote_actions(quote, user)


def can_adjust_margins(quote, user):
    return (quote['costed'] and quote['signature_required'] and is_ceo(user)
            and 'approve_final' in quote_actions(quote, user))


def update_quote(db, identity, user, revision, fields, attachment=None, *, costing=False):
    action = fields.get('action', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        quote = get_quote(db, identity)
        if quote and quote['signature_required']:
            user = db.execute("""SELECT username,role,modules,full_name,department,position FROM users
                                 WHERE active=1 AND username=?""", (user[0],)).fetchone()
            if user is None:
                raise PermissionError
            allowed = {'tasks', 'sales', 'crm', 'reports'} if user[2] is None else set(user[2].split(','))
            if has_department_membership(user[2]) or is_finance_reviewer(user):
                allowed.add('tasks')
            if not quote_role(user, allowed):
                raise PermissionError
        adjusting = action in ('adjust_margins', 'reset_margins')
        if not quote or not (can_adjust_margins(quote, user) if adjusting else action in quote_actions(quote, user)):
            raise PermissionError
        if costing and (action != 'return' or not costing_available(quote, user)):
            raise PermissionError
        if str(quote['revision']) != revision:
            raise ValueError('Yêu cầu vừa thay đổi. Tải lại trước khi tiếp tục.')
        if (costing and 'draft_token' in fields
                and quotation_costing.draft_token(db, quote, user[0]) != fields['draft_token']):
            raise ValueError('Bản nháp đã thay đổi. Mở lại bảng tính và tính thử trước khi gửi.')
        if adjusting:
            if user[0] not in signing_accounts(db) or attachment:
                raise PermissionError
            quotation_margins.apply(db, quote, user[0], fields)
            return
        state, version, owner = quote['state'], quote['version'], quote['owner']
        origin = db.execute('SELECT department FROM workplace_tasks WHERE id=?', (identity,)).fetchone()[0]
        team, progress, task_state = origin, 0, 'waiting'
        title, due = f'Báo giá · {quote["product"]}', quote['due']
        note = ''
        event_action = action
        sales = {name for name, _ in sales_recipients(db)}
        nominated = quote['result_recipient']
        candidates = (nominated,) if quote['costed'] and nominated else (nominated, quote['requester'])
        requester = next((name for name in candidates if name in sales), '')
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
            if not costing:
                data = attachment_store.put(db, data)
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
            elif quote['finance_required']:
                if quote['signature_required'] and not requester:
                    raise ValueError('Chọn nhân viên Kinh doanh nhận bản báo giá sau khi ký.')
                reviewer = selected_finance_reviewer(db, fields, user[0])
                snapshot = None
                if costing:
                    expiry, lead = pricing_terms(fields, automatic_validity=True)
                    snapshot = quotation_costing.estimate(db, quote, fields.get('calculation', ''), final=True)
                    if fields.get('estimate_digest') != quotation_costing.estimate_digest(snapshot, expiry, lead):
                        raise ValueError('Nội dung báo giá vừa thay đổi. Tính thử lại và kiểm tra trước khi gửi.')
                    snapshot['auto_validity'] = not expiry
                    values = (quotation_costing.sale_summary(snapshot), '', expiry, lead, None, None, requester)
                elif 'products' in (quote_intake.load(db, identity, version) or {}):
                    if not quote['signature_required'] or not filename:
                        raise ValueError('Đính kèm tệp báo giá có sẵn hoặc dùng bảng tính giá ERP.')
                    expiry, _ = pricing_terms(fields, automatic_validity=True)
                    values = ('', '', expiry, '', filename, data, requester)
                elif quote['costed']:
                    raise ValueError('Mở bảng tính giá ERP để cập nhật phiên bản này.')
                else:
                    values = pricing_values(fields, filename, data, requester)
                if quote['finance_decision'] == 'returned' or (quote['signature_required'] and quote['finance_decision'] == 'approved'):
                    version += 1
                    copy_requirements(db, identity, version)
                if snapshot is not None:
                    db.execute('INSERT INTO quotation_cost_estimates(quotation_id,version,snapshot) VALUES (?,?,?)',
                               (identity, version, quotation_costing.snapshot_text(snapshot)))
                    db.execute('DELETE FROM quotation_cost_previews WHERE quotation_id=? AND version=?',
                               (identity, quote['version']))
                db.execute("""INSERT INTO quotation_finance_reviews(quotation_id,version,reviewer,preparer,prices,internal_cost,
                    valid_until,lead_time,result_name,result_data,result_recipient) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (identity, version, reviewer, user[0], *values))
                state, team, owner, progress = 'finance_review', 'finance-hr', reviewer, 75
                note = f'V{version} · KHVT – Kho xác nhận, chuyển KT–NS kiểm tra · {reviewer}'
            else:
                state, team, owner, progress = save_pricing_result(
                    db, identity, version, fields, filename, data, requester
                )
                if requester:
                    note = f'Chuyển kết quả cho: {requester}'
        elif action == 'approve':
            state, team, owner, progress = 'ready', 'sales', requester, 90
        elif action == 'finance_reassign':
            owner = selected_finance_reviewer(db, fields, quote['finance_preparer'])
            note = f'V{version} · Đổi người kiểm tra KT–NS từ {quote["finance_reviewer"]} sang {owner}'
            db.execute('UPDATE quotation_finance_reviews SET reviewer=? WHERE quotation_id=? AND version=?',
                       (owner, identity, version))
            progress, event_action = 75, 'return'
        elif action in ('finance_approve', 'finance_return'):
            approved = action == 'finance_approve'
            feedback = field(fields, 'note', 3500, required=not approved)
            filename, data = validated_attachment(attachment)
            db.execute("""UPDATE quotation_finance_reviews SET decision=?,note=?,feedback_name=?,feedback_data=?,
                decided_at=CURRENT_TIMESTAMP WHERE quotation_id=? AND version=?""",
                ('approved' if approved else 'returned', feedback, filename, attachment_store.put(db, data), identity, version))
            if approved:
                prices = db.execute("""SELECT prices,internal_cost,valid_until,lead_time,result_name,result_data,result_recipient
                    FROM quotation_finance_reviews WHERE quotation_id=? AND version=?""", (identity, version)).fetchone()
                issued_on = None
                if quote['costed']:
                    issued_on = date.fromisoformat(today())
                    snapshot = quotation_costing.get_estimate(db, identity, version)
                    quotation_costing.verify_estimate_amounts(snapshot)
                    customer_materials.check_snapshot(db,quote['customer_id'],snapshot['products'])
                    expiry = quotation_costing.validity_date(issued_on, prices[2])
                    prices = (*prices[:2], expiry, *prices[3:])
                    db.execute('UPDATE quotation_finance_reviews SET valid_until=? WHERE quotation_id=? AND version=?',
                               (expiry, identity, version))
                store_pricing(db, identity, version, prices)
                if quote['costed'] and prices[-1] not in sales:
                    raise ValueError('Trả KHVT – Kho để chọn lại nhân viên Kinh doanh nhận thư báo giá.')
                requester = prices[-1] if prices[-1] in sales else requester
                if quote['signature_required']:
                    if not requester:
                        raise ValueError('Trả KHVT – Kho để chọn nhân viên Kinh doanh đang hoạt động.')
                    signer = selected_signer(db, fields.get('signer', ''))
                    state, team, owner, progress = 'final_review', 'management', signer, 92
                    db.execute('UPDATE quotation_versions SET result_recipient=? WHERE quotation_id=? AND version=?',
                               (requester, identity, version))
                    if quote['costed']:
                        filename = f'BG-{int(identity):06d}-V{version}-Life-Gift.pdf'
                        pdf = quotation_pdf.render(int(identity), version, snapshot, prices[2], prices[3], issued_on=issued_on)
                        db.execute('UPDATE quotation_cost_estimates SET filename=?,pdf=? WHERE quotation_id=? AND version=?',
                                   (filename, attachment_store.put(db, pdf), identity, version))
                else:
                    state, team, owner, progress = 'ready', 'sales', requester, 90
            else:
                preparer = quote['finance_preparer']
                owner = preparer if any(person[0] == preparer for person in direct_recipients(db, 'planning')) else ''
                state, team, progress = ('pricing' if owner else 'waiting'), 'planning', 25
                task_state = 'working' if owner else 'waiting'
            event_action = 'approve' if approved else 'reject'
            note = f'V{version} · {ACTIONS[action]}'
            if approved and quote['signature_required']:
                event_action = 'submit_final'
                if quote['costed']:
                    note = f'V{version} · KT–NS xác nhận, tạo PDF và chuyển {owner} duyệt'
                else:
                    # The review note stays in the internal finance record.
                    note = f'V{version} · KT–NS duyệt, chuyển {owner} quyết định'
        elif action == 'sales_propose':
            price = field(fields, 'sales_price', 2000, required=True)
            market = field(fields, 'market_comparison', 3000, required=True)
            version += 1
            copy_requirements(db, identity, version)
            db.execute('''UPDATE quotation_versions SET sales_price=?,market_comparison=?,result_recipient=?
                          WHERE quotation_id=? AND version=?''', (price, market, requester, identity, version))
            preparer = quote['finance_preparer']
            owner = preparer if any(person[0] == preparer for person in direct_recipients(db, 'planning')) else ''
            state, team = 'waiting', 'planning'
            note = f'V{version} · Chuyển đề xuất giá về KHVT – Kho để lập lại và trình KT–NS'
            if quote['opportunity_id']:
                db.execute("UPDATE opportunities SET stage='preparing' WHERE id=? AND stage='quoted'",
                           (quote['opportunity_id'],))
        elif action == 'submit_final':
            note = field(fields, 'note', 4000)
            price = field(fields, 'sales_price', 2000) if 'sales_price' in fields else quote['sales_price']
            market = field(fields, 'market_comparison', 3000) if 'market_comparison' in fields else quote['market_comparison']
            if not market:
                raise ValueError('Ghi nhận đối chiếu thị trường trước khi trình Tổng Giám đốc.')
            if quote['finance_required'] and (quote['finance_decision'] != 'approved' or (price and price != quote['prices'])):
                raise ValueError('Dùng đúng giá KT–NS đã duyệt. Nếu đổi giá, tạo phiên bản mới để hai phòng xác nhận lại.')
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
        elif action in ('approve_content', 'publish_existing'):
            if user[0] not in signing_accounts(db) or quote['costed'] or quote['finance_decision']!='approved':
                raise PermissionError
            if attachment:
                raise ValueError('Duyệt nội dung dùng bản đang trình. Chọn mục bản đã ký để tải tệp lên.')
            if not requester:
                raise ValueError('Cần chọn lại người nhận Kinh doanh đang hoạt động.')
            # Only the exact, reviewed version may be approved. Never infer a
            # customer-facing file from an internal workbook or a file name.
            reviewed = db.execute("""SELECT v.result_data FROM quotation_versions v JOIN quotation_finance_reviews f
                      ON f.quotation_id=v.quotation_id AND f.version=v.version
                      WHERE v.quotation_id=? AND v.version=? AND f.decision='approved'
                      AND v.result_data IS f.result_data AND v.result_name IS f.result_name
                      AND v.prices=f.prices AND v.internal_cost=f.internal_cost
                      AND v.valid_until=f.valid_until AND v.lead_time=f.lead_time
                      AND (v.prices<>'' OR length(v.result_data)>0)""",
                      (identity,version)).fetchone()
            if not reviewed:
                raise ValueError('Nội dung không khớp bản KT–NS đã duyệt. Trả KHVT – Kho kiểm tra lại.')
            release = fields.get('share_pdf') == 'yes'
            if action=='publish_existing' and not release:
                raise ValueError('Xác nhận PDF được phép gửi khách.')
            if release and (not quote['existing_pdf'] or not (attachment_store.load(db, reviewed[0]) or b'').startswith(b'%PDF-')):
                raise ValueError('Chỉ phát hành PDF đã kiểm tra. Tệp bảng tính được giữ nội bộ.')
            if action=='approve_content':
                db.execute("""INSERT INTO quotation_content_approvals(quotation_id,version,approver)
                           VALUES(?,?,?)""",(identity,version,user[0]))
            state, team, owner, progress = 'content_approved', 'sales', requester, 95
            outcome = 'Đã duyệt nội dung · Chưa có bản gửi khách'
            if release:
                # The existing delivery store also holds approved ERP PDFs.
                # Keep the approval method separate from proof of a signature.
                db.execute("""INSERT INTO quotation_signatures(quotation_id,version,signer,name,data)
                           SELECT quotation_id,version,?,result_name,result_data FROM quotation_versions
                           WHERE quotation_id=? AND version=?""",(user[0],identity,version))
                db.execute("""UPDATE quotation_content_approvals SET published_pdf=1
                           WHERE quotation_id=? AND version=?""",(identity,version))
                state, event_action = 'final_approved', 'publish_existing'
                outcome = 'PDF có sẵn được phép gửi khách · Chưa ký'
            db.execute('UPDATE quotation_versions SET result_recipient=? WHERE quotation_id=? AND version=?',
                       (requester,identity,version))
            handover = field(fields, 'note', 4000)
            note = f'V{version} · {outcome}' + (f' · {handover}' if handover else '')
        elif action in ('approve_final','attach_signed'):
            note = field(fields, 'note', 4000)
            if quote['signature_required']:
                if user[0] not in signing_accounts(db):
                    raise PermissionError
                if not requester:
                    raise ValueError('Đổi người nhận Kinh doanh trước khi xác nhận đã ký.')
                if quote['costed']:
                    if attachment:
                        raise ValueError('Xác nhận đúng bản PDF đã được Kế toán kiểm tra.')
                    quotation_margins.check_approval(db, quote, fields, user[0])
                    approved_snapshot = quotation_costing.get_estimate(db,identity,version)
                    if approved_snapshot:
                        customer_materials.check_snapshot(db,quote['customer_id'],approved_snapshot['products'])
                    proof = db.execute('''SELECT e.filename,e.pdf FROM quotation_cost_estimates e
                        JOIN quotation_finance_reviews f ON f.quotation_id=e.quotation_id AND f.version=e.version
                        WHERE e.quotation_id=? AND e.version=? AND f.decision='approved' AND e.pdf IS NOT NULL''',
                        (identity, version)).fetchone()
                    if not proof:
                        raise ValueError('Phiên bản này chưa có PDF được Kế toán xác nhận.')
                    name, data = proof
                else:
                    name, data = validated_attachment(attachment, extensions={'.pdf','.jpg','.jpeg','.png'})
                    if not name:
                        raise ValueError('Đính kèm bản báo giá đã ký.')
                    headers = {'.pdf': b'%PDF-', '.jpg': b'\xff\xd8\xff', '.jpeg': b'\xff\xd8\xff', '.png': b'\x89PNG\r\n\x1a\n'}
                    if not data.startswith(headers[name[name.rfind('.'):].lower()]):
                        raise ValueError('Nội dung tệp không khớp định dạng PDF hoặc ảnh bản ký.')
                    data = attachment_store.put(db, data)
                db.execute('INSERT INTO quotation_signatures(quotation_id,version,signer,name,data) VALUES (?,?,?,?,?)',
                           (identity, version, user[0], name, data))
                db.execute('UPDATE quotation_versions SET result_recipient=? WHERE quotation_id=? AND version=?',
                           (requester, identity, version))
                if quote['costed']:
                    note = f'V{version} · Đã duyệt PDF và chuyển Kinh doanh' + (f' · {note}' if note else '')
                else:
                    note = f'V{version} · Đã xác nhận bản ký' + (f' · {note}' if note else '')
            state, team, owner, progress = 'final_approved', 'sales', requester, 95
        elif action == 'hold':
            note = field(fields, 'note', 4000)
            if not note:
                raise ValueError('Nhập lý do tạm giữ để lãnh đạo biết nội dung cần kiểm tra.')
            proof = db.execute('SELECT signer FROM quotation_signatures WHERE quotation_id=? AND version=?',
                               (identity, version)).fetchone()
            if not proof or not requester or user[0] != requester:
                raise PermissionError
            signers = signing_accounts(db)
            signer = proof[0]
            owner = signer if signer in signers else (next(iter(signers)) if len(signers) == 1 else '')
            state, team, progress = 'sales_hold', 'management', 95
        elif action == 'release_hold':
            if user[0] not in signing_accounts(db):
                raise PermissionError
            if not requester:
                raise ValueError('Đổi người nhận Kinh doanh trước khi chuyển lại báo giá.')
            note = field(fields, 'note', 4000)
            db.execute('UPDATE quotation_versions SET result_recipient=? WHERE quotation_id=? AND version=?',
                       (requester, identity, version))
            state, team, owner, progress = 'final_approved', 'sales', requester, 95
        elif action in ('return_final','request_pdf'):
            note = field(fields, 'note', 4000, required=True)
            if quote['signature_required']:
                if action=='return_final' and user[0] not in signing_accounts(db):
                    raise PermissionError
                if action=='request_pdf':
                    note = f'V{version} · Kinh doanh đề nghị lập bản gửi khách · {note}'
                preparer = quote['finance_preparer']
                owner = preparer if any(person[0] == preparer for person in direct_recipients(db, 'planning')) else ''
                state, team, progress = ('pricing' if owner else 'waiting'), 'planning', 25
                task_state = 'working' if owner else 'waiting'
            else:
                state, team, owner, progress = 'ready', 'sales', requester, 90
        elif action in ('signer_reassign', 'sales_reassign'):
            note = field(fields, 'note', 4000, required=True)
            if action == 'signer_reassign':
                old = owner
                owner = selected_signer(db, fields.get('signer', ''))
                if owner == old:
                    raise ValueError('Chọn người ký mới.')
                note = f'Đổi người ký từ {old} sang {owner} · {note}'
            else:
                recipient = fields.get('result_recipient', '')
                if recipient not in sales or recipient == quote['result_recipient']:
                    raise ValueError('Chọn người nhận Kinh doanh mới.')
                db.execute('UPDATE quotation_versions SET result_recipient=? WHERE quotation_id=? AND version=?',
                           (recipient, identity, version))
                if state in ('final_approved','content_approved'):
                    owner = recipient
                note = f'Đổi người nhận từ {quote["result_recipient"]} sang {recipient} · {note}'
            progress = 92 if state == 'final_review' else 95
            event_action = 'assign'
        elif action == 'sent':
            if quote_expired(quote['valid_until']):
                raise ValueError('Báo giá đã hết hiệu lực. Tạo phiên bản mới để trình duyệt lại trước khi gửi khách.')
            if quote['signature_required']:
                if not requester or user[0] != requester or not db.execute(
                    'SELECT 1 FROM quotation_signatures WHERE quotation_id=? AND version=?', (identity, version)
                ).fetchone():
                    raise PermissionError
                channel = field(fields, 'channel', 100)
                note = f'V{version} · Đã gửi khách' + (f' · {channel}' if channel else '')
            state, owner, progress, task_state = 'sent', user[0], 100, 'complete'
            if quote['opportunity_id']:
                db.execute("UPDATE opportunities SET stage='quoted' WHERE id=? AND stage IN ('new','preparing')",
                           (quote['opportunity_id'],))
        elif action == 'expand_fee':
            version += 1
            copy_requirements(db, identity, version)
            db.execute("UPDATE quotation_intakes SET data=json_set(data,'$.inputs.intake_quote_mode','full') "
                       "WHERE quotation_id=? AND version=?", (identity, version))
            state, team, owner, progress = 'waiting', 'planning', user[0], 0
            note = f'V{version} · Bổ sung vật tư từ thư báo phí V{version - 1}'
        elif action == 'revise':
            intake = (quote_intake.read(fields) if 'quotation_products' in fields or any(key in fields for key, _, _ in quote_intake.INPUTS)
                      else quote_intake.load(db, identity, version))
            structured = intake and 'products' in intake
            if structured and not quote['signature_required']:
                raise ValueError('Tạo yêu cầu báo giá mới để trình duyệt theo từng sản phẩm.')
            specification = validate_spec(fields, intake)
            files = quote_intake.request_files(attachment)
            if fields.get(quotation_drafts.FILE_EDIT_FIELD) == '1' or (structured and not files):
                saved = db.execute('''SELECT 1 AS ordinal,file_name,file_data FROM quotation_versions
                                     WHERE quotation_id=? AND version=? AND file_name IS NOT NULL
                                     UNION ALL SELECT ordinal,name,data FROM quotation_requirement_files
                                     WHERE quotation_id=? AND version=? ORDER BY ordinal''',
                                   (identity, version, identity, version))
                restored = [(n, name, attachment_store.load(db, data)) for n, name, data in saved]
                files = quotation_drafts.combine_files(fields, restored, files)
            version += 1
            market = request_text(fields, 'market_comparison', 'căn cứ giá hoặc so sánh thị trường', 3000)
            save_version(db, identity, version, specification, files, market, intake)
            if finance_enabled(db):
                db.execute('INSERT OR IGNORE INTO quotation_finance_workflows VALUES (?)', (identity,))
            title, due = f'Báo giá · {specification[0]}', specification[3]
            state, team, owner = 'waiting', 'planning', ''
            note = f'Phiên bản {version}'
            if quote['opportunity_id']:
                db.execute("UPDATE opportunities SET stage='preparing' WHERE id=? AND stage='quoted'",
                           (quote['opportunity_id'],))
        if quote['state'] == 'clarify' and action in ('reply', 'revise'):
            # The worksheet is private. Route back to its author while still eligible.
            last = db.execute("""SELECT e.actor FROM workplace_events e
                JOIN quotation_cost_previews p ON p.quotation_id=e.task_id AND p.actor=e.actor
                WHERE e.task_id=? AND e.action='clarify' AND p.version=?
                ORDER BY e.id DESC LIMIT 1""", (identity, quote['version'])).fetchone()
            if last and last[0] in {row[0] for row in direct_recipients(db, 'planning')}:
                owner = last[0]
        db.execute('UPDATE quotations SET state=?,version=? WHERE id=?',
                   ('pricing' if state == 'finance_review' else state, version, identity))
        db.execute("""
            UPDATE workplace_tasks SET title=?,due=?,department=?,owner=?,status=?,progress=?,revision=revision+1 WHERE id=?
        """, (title, due, team, owner, task_state, progress, identity))
        if action == 'sent' and fields.get('care_due'):
            meeting_day = sales_care.day(fields['care_due'], today())
            source = sales_care.source(db, 'quote', identity, version)
            sales_care.add(db, 'quote', identity, version, source, meeting_day, user[0])
        record_event(db, identity, user[0], event_action, 'planning' if action == 'attach_result' else origin, team, note, progress)


def selected_finance_reviewer(db, fields, preparer):
    reviewer = fields.get('finance_reviewer', '')
    if reviewer == preparer or not any(username == reviewer for username, _ in finance_reviewers(db)):
        raise ValueError('Chọn người kiểm tra KT–NS đang hoạt động, có quyền và khác người lập báo giá.')
    return reviewer


def pricing_terms(fields, *, automatic_validity=False):
    expiry = fields.get('valid_until', '')
    if expiry or not automatic_validity:
        expiry = quote_date(fields, 'valid_until', 'Ngày hết hiệu lực')
    if automatic_validity and expiry:
        quotation_costing.validity_date(date.fromisoformat(today()), expiry)
    lead = field(fields, 'lead_time', 160)
    return expiry, lead


def pricing_values(fields, filename, data, recipient):
    prices = field(fields, 'prices', 2000, required=True)
    cost = field(fields, 'internal_cost', 1000)
    expiry, lead = pricing_terms(fields)
    return prices, cost, expiry, lead, filename, data, recipient


def store_pricing(db, identity, version, values):
    db.execute("""
        UPDATE quotation_versions SET prices=?,internal_cost=?,valid_until=?,lead_time=?,
            result_name=?,result_data=?,result_recipient=? WHERE quotation_id=? AND version=?
    """, (*values, identity, version))


def save_pricing_result(db, identity, version, fields, filename, data, recipient):
    store_pricing(db, identity, version, pricing_values(fields, filename, data, recipient))
    if fields.get('approval') == '1':
        return 'approval', 'management', '', 75
    return 'ready', 'sales', recipient, 90
