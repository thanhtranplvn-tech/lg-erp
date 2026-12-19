import attachment_store
import json
import re
from datetime import date, datetime, timezone
from pathlib import PurePath

from auth import user_departments


STATES = ('Mới', 'Đang xử lý', 'Chờ duyệt', 'Đã xác nhận', 'Tạm dừng')
RA_PHASES = ('Tiếp nhận', 'Làm mẫu', 'Kiểm nghiệm', 'Chờ khách xác nhận', 'Nộp hồ sơ',
             'Theo dõi và xử lý phản hồi', 'Hoàn thành')
RA_STATES = ('Đang xử lý', 'Chờ duyệt', 'Tạm dừng', 'Hoàn thành', 'Đã hủy')
PHASES = ('Tiếp nhận', 'Phát triển mẫu', 'Hồ sơ và nhãn', 'Chuẩn bị vật tư', 'Sản xuất', 'Kiểm nghiệm', 'Xuất xưởng', 'Giao hàng')
MAX_FILE_MB = 10
MAX_FILE = MAX_FILE_MB * 1024 * 1024
MAX_ATTACHMENTS = 5
EXTENSIONS = {'.pdf', '.xlsx', '.docx', '.csv', '.txt', '.png', '.jpg', '.jpeg'}
MODULE_FIELDS = {
    'sales': ('Sản phẩm / quy cách', 'Mã báo giá hoặc hợp đồng', 'Ngày giao đã cam kết'),
    'rnd': ('Mã công thức / phiên bản', 'Vòng mẫu', 'Phản hồi của khách'),
    'design': ('Quy cách bao bì', 'Phiên bản thiết kế', 'Bản bàn giao RA'),
    'ra': ('Loại hồ sơ', 'Phiên bản nhãn BB1 / BB2', 'Mốc nộp / phê duyệt'),
    'purchasing': ('Vật tư / nhà cung cấp', 'MOQ và số lượng cần', 'Ngày dự kiến về'),
    'warehouse': ('Mã lô vật tư', 'Tồn dành cho khách', 'Đơn vị tính / vị trí kho'),
    'production': ('Mã lệnh / lô sản xuất', 'Dây chuyền', 'Sản lượng kế hoạch / thực tế'),
    'qc': ('Mã mẫu / lô', 'Chỉ tiêu kiểm nghiệm', 'Kết luận QC'),
    'qa': ('Mã hồ sơ lô', 'Sai lệch / CAPA', 'Quyết định xuất xưởng'),
    'maintenance': ('Thiết bị / dây chuyền', 'Ảnh hưởng đến đơn hàng'),
    'finance': ('Mã hợp đồng / chứng từ', 'Giá trị cần đối chiếu', 'Hạn thanh toán'),
    'delivery': ('Lô / đợt giao', 'Số lượng giao', 'Ngày giao đã cam kết'),
}


def initialize_records(db, modules):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS work_records (
            id INTEGER PRIMARY KEY,
            module TEXT NOT NULL,
            code TEXT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            stage TEXT,
            status TEXT NOT NULL,
            progress INTEGER,
            owner TEXT,
            due_date TEXT,
            kind TEXT NOT NULL DEFAULT 'live',
            project TEXT,
            source_url TEXT,
            attributes TEXT NOT NULL DEFAULT '{}',
            UNIQUE(module, code)
        );
        CREATE TABLE IF NOT EXISTS work_updates (
            id INTEGER PRIMARY KEY,
            record_id INTEGER NOT NULL REFERENCES work_records(id),
            author TEXT NOT NULL,
            created_at TEXT NOT NULL,
            note TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL,
            progress INTEGER NOT NULL,
            owner TEXT,
            due_date TEXT,
            file_name TEXT,
            file_data BLOB
        );
        CREATE INDEX IF NOT EXISTS work_updates_record ON work_updates(record_id, id);
        CREATE TABLE IF NOT EXISTS work_update_files (
            id INTEGER PRIMARY KEY, update_id INTEGER NOT NULL REFERENCES work_updates(id) ON DELETE CASCADE,
            name TEXT NOT NULL, data BLOB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS work_update_files_update ON work_update_files(update_id,id);
        CREATE TABLE IF NOT EXISTS research_customers (
            record_id INTEGER PRIMARY KEY REFERENCES work_records(id), customer_id INTEGER NOT NULL REFERENCES customers(id)
        );
        CREATE TABLE IF NOT EXISTS research_assignments (
            id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL REFERENCES work_records(id),
            recipient TEXT NOT NULL REFERENCES users(username), actor TEXT NOT NULL,
            seen INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS research_assignment_inbox ON research_assignments(recipient,seen,id);
        CREATE TABLE IF NOT EXISTS crm_source_rows (
            source_key TEXT PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            contact TEXT NOT NULL,
            company TEXT NOT NULL,
            product TEXT NOT NULL,
            channel TEXT NOT NULL,
            status TEXT NOT NULL,
            note TEXT NOT NULL,
            request TEXT NOT NULL,
            source_url TEXT NOT NULL
        );
    """)
    with db:
        for key, (_, _, _, rows) in modules.items():
            db.executemany(
                """INSERT OR IGNORE INTO work_records (module, code, title, description, status, kind)
                   VALUES (?, ?, ?, ?, ?, 'demo')""",
                [(key, *row) for row in rows],
            )
        db.executemany(
            """INSERT OR IGNORE INTO work_records
               (module, code, title, description, stage, status, progress, kind, project)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'demo', 'DEMO-001')""",
            [
                ('sales', 'DM-KD-01', 'Tiếp nhận yêu cầu viên nang mẫu', 'Bàn giao R&D yêu cầu về dạng bào chế và quy cách đóng gói.', PHASES[0], STATES[3], 100),
                ('rnd', 'DM-RD-01', 'Vòng mẫu viên nang V02', 'Đã ghi nhận phản hồi vòng mẫu và bàn giao yêu cầu nhãn.', PHASES[1], STATES[3], 100),
                ('design', 'DM-TK-01', 'Thiết kế hộp viên nang', 'Bản V03 chờ RA kiểm tra nội dung nhãn.', PHASES[2], STATES[2], 75),
                ('ra', 'DM-RA-01', 'Rà soát nội dung nhãn mẫu', 'Đối chiếu phiên bản thiết kế trước khi chuyển KHVT đặt in.', PHASES[2], STATES[1], 50),
                ('purchasing', 'DM-VT-01', 'Chuẩn bị vật tư sản xuất thử', 'Xác nhận ngày về cho nguyên liệu và bao bì.', PHASES[3], STATES[1], 40),
                ('production', 'DM-SX-01', 'Kế hoạch lô sản xuất thử', 'Chờ vật tư và nhãn đã duyệt trước khi chốt lịch dây chuyền.', PHASES[4], STATES[0], 0),
            ],
        )


def field(fields, key, limit, *, required=False):
    value = fields.get(key, '').strip()
    if len(value) > limit or (required and not value):
        raise ValueError(f'Kiểm tra trường {key}, tối đa {limit} ký tự.')
    return value


def progress_fields(fields, module='', previous=None):
    stage = fields.get('stage', '')
    status = fields.get('status', '')
    raw = fields.get('progress', '')
    phases, states = (RA_PHASES, RA_STATES) if module == 'ra' else (PHASES, STATES)
    if module == 'ra' and previous:
        phases += (previous[1],)
        states += (previous[2],)
    if stage not in phases or status not in states or not re.fullmatch(r'[0-9]{1,3}', raw) or int(raw) > 100:
        raise ValueError('Chọn giai đoạn, trạng thái và nhập tiến độ từ 0 đến 100%.')
    if module == 'ra' and status == 'Hoàn thành':
        stage, raw = 'Hoàn thành', '100'
    elif module == 'ra' and stage == 'Hoàn thành':
        raise ValueError('Chọn trạng thái Hoàn thành hoặc cập nhật lại giai đoạn đang thực hiện.')
    due = fields.get('due_date', '')
    if due:
        try:
            due = date.fromisoformat(due).isoformat()
        except ValueError as error:
            raise ValueError('Hạn xử lý không hợp lệ.') from error
    return stage, status, int(raw), field(fields, 'owner', 120), due


def attributes_json(module, fields):
    return json.dumps({
        label: field(fields, f'extra_{index}', 200)
        for index, label in enumerate(MODULE_FIELDS.get(module, ()))
    }, ensure_ascii=False)


def validated_attachment(attachment, *, extensions=EXTENSIONS, max_size=MAX_FILE):
    filename, data = attachment or (None, None)
    if filename is None:
        return filename, data
    filename = PurePath(filename.replace('\\', '/')).name
    if data and len(data) > max_size:
        raise ValueError(f'Dung lượng tối đa {max_size // (1024 * 1024)} MB mỗi tệp.')
    if not data or len(filename) > 160 or PurePath(filename).suffix.lower() not in extensions:
        raise ValueError(f'Chọn một tệp hợp lệ thuộc các định dạng {", ".join(sorted(extensions))}.')
    return filename, data


def validated_attachments(attachment, *, extensions=EXTENSIONS, max_files=MAX_ATTACHMENTS, max_total=None, max_size=MAX_FILE):
    incoming = attachment if isinstance(attachment, list) else [attachment] if attachment else []
    if len(incoming) > max_files:
        raise ValueError(f'Chọn tối đa {max_files} tệp mỗi lượt.')
    if max_total is not None and sum(len(data) for _, data in incoming) > max_total:
        raise ValueError(f'Tổng dung lượng mỗi lượt không quá {max_total // (1024 * 1024)} MB.')
    return [validated_attachment(item, extensions=extensions, max_size=max_size) for item in incoming]


def research_people(db, module='rnd'):
    people = {}
    for user in db.execute("""
        SELECT username,role,modules,full_name,department,position
        FROM users WHERE active=1 ORDER BY full_name,username
    """):
        if module in user_departments(user) and (user[2] is None or module in user[2].split(',') or user[1] == 'admin'):
            people[user[0]] = f'{user[3]} · {user[0]}' if user[3] else user[0]
    return people


def validate_research(db, fields, owner, previous=''):
    if owner and owner != previous and owner not in research_people(db):
        raise ValueError('Chọn người phụ trách từ danh sách nhân sự có quyền Nghiên cứu.')
    raw = fields.get('customer_id', '')
    if not raw:
        return None
    if not re.fullmatch(r'[1-9][0-9]{0,17}', raw) or not db.execute('SELECT 1 FROM customers WHERE id=?', (raw,)).fetchone():
        raise ValueError('Chọn mã khách hàng hợp lệ từ CRM.')
    return int(raw)


def save_research_links(db, identity, actor, fields, owner, previous=''):
    customer = validate_research(db, fields, owner, previous)
    if customer:
        db.execute("""INSERT INTO research_customers(record_id,customer_id) VALUES (?,?)
                      ON CONFLICT(record_id) DO UPDATE SET customer_id=excluded.customer_id""", (identity, customer))
    elif 'customer_id' in fields:
        db.execute('DELETE FROM research_customers WHERE record_id=?', (identity,))
    record_assignment(db, identity, actor, owner, previous)


def record_assignment(db, identity, actor, owner, previous='', *, ra=False):
    if ra and owner and owner != previous and owner not in research_people(db, 'ra'):
        raise ValueError('Chọn người đang hoạt động thuộc phòng RA và có quyền Hồ sơ & nhãn RA.')
    if owner != previous:
        db.execute('UPDATE research_assignments SET seen=1 WHERE record_id=? AND seen=0', (identity,))
        if owner and owner != actor:
            db.execute('INSERT INTO research_assignments(record_id,recipient,actor) VALUES (?,?,?)', (identity, owner, actor))


RESEARCH_INBOX = """
    FROM research_assignments n JOIN work_records r ON r.id=n.record_id
    WHERE n.recipient=? AND n.seen=0 AND r.owner=n.recipient AND r.module=?
"""


def research_notices(db, actor, module='rnd'):
    return db.execute('SELECT n.id,r.title ' + RESEARCH_INBOX + ' ORDER BY n.id DESC LIMIT 50', (actor, module)).fetchall()


def research_notice_summary(db, actor, module='rnd'):
    return db.execute('SELECT count(*),coalesce(max(n.id),0) ' + RESEARCH_INBOX, (actor, module)).fetchone()


def open_research_notice(db, actor, event, module='rnd'):
    with db:
        row = db.execute('SELECT n.record_id ' + RESEARCH_INBOX + ' AND n.id=?', (actor, module, event)).fetchone()
        if row:
            db.execute('UPDATE research_assignments SET seen=1 WHERE id=?', (event,))
    return row[0] if row else None


def save_record_update(db, identity, author, note, state, files):
    filename, data = files[0] if files else (None, None)
    update = db.execute("""
        INSERT INTO work_updates(record_id,author,created_at,note,stage,status,progress,owner,due_date,file_name,file_data)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, (identity, author, datetime.now(timezone.utc).isoformat(timespec='seconds'), note, *state, filename, attachment_store.put(db, data))).lastrowid
    db.executemany('INSERT INTO work_update_files(update_id,name,data) VALUES (?,?,?)',
                   [(update, name, attachment_store.put(db, content)) for name, content in files[1:]])


def create_record(db, module, fields, *, author='', attachment=None):
    title = field(fields, 'title', 180, required=True)
    description = field(fields, 'description', 2000)
    project = field(fields, 'project', 120)
    state = progress_fields(fields, module)
    files = validated_attachments(attachment)
    with db:
        identity = db.execute(
            """INSERT INTO work_records (module, title, description, stage, status, progress, owner, due_date, project, attributes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (module, title, description, *state, project, attributes_json(module, fields)),
        ).lastrowid
        if module == 'rnd':
            save_research_links(db, identity, author, fields, state[3])
        elif module == 'ra':
            record_assignment(db, identity, author, state[3], ra=True)
        if files:
            note = 'Tài liệu đính kèm khi tạo hồ sơ' if module in ('sales', 'ra') else 'Tài liệu đính kèm khi lập kế hoạch'
            save_record_update(db, identity, author, note, state, files)
        return identity


def add_update(db, module, record_id, author, fields, attachment):
    note = field(fields, 'note', 4000, required=True)
    files = validated_attachments(attachment)
    with db:
        db.execute('BEGIN IMMEDIATE')
        record = db.execute('SELECT owner,stage,status FROM work_records WHERE id=? AND module=?', (record_id, module)).fetchone()
        if record is None:
            raise ValueError('Hồ sơ không còn tồn tại.')
        state = progress_fields(fields, module, record)
        if module == 'ra':
            record_assignment(db, record_id, author, state[3], record[0], ra=True)
        if module == 'delivery' and 'owner' not in fields:
            state = (*state[:3], record[0], state[4])
        if module == 'rnd':
            save_research_links(db, record_id, author, fields, state[3], record[0])
        db.execute(
            'UPDATE work_records SET stage=?, status=?, progress=?, owner=?, due_date=?, attributes=? WHERE id=? AND module=?',
            (*state, attributes_json(module, fields), record_id, module),
        )
        save_record_update(db, record_id, author, note, state, files)
