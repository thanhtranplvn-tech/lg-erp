import attachment_store
import re
import sqlite3
from records import field, validated_attachments


QC_FILE_LIMIT = 25 * 1024 * 1024
QC_FILE_COUNT = 10
QC_STATES = {'testing': 'Đang kiểm mẫu', 'complete': 'Đã hoàn tất', 'retest': 'Kiểm lại mẫu'}
QC_RESULTS = {'pass': 'Đạt', 'fail': 'Không đạt'}
RECORD_STATES = {'testing': 'Đang xử lý', 'complete': 'Đã xác nhận', 'retest': 'Chờ duyệt'}


def initialize_qc(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS qc_details (
            record_id INTEGER PRIMARY KEY REFERENCES work_records(id),
            standard TEXT NOT NULL, sampler TEXT NOT NULL, tester TEXT NOT NULL,
            author TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
            linked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS qc_attempts (
            id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL REFERENCES work_records(id),
            number INTEGER NOT NULL, result TEXT NOT NULL, conclusion TEXT NOT NULL, author TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(record_id,number)
        );
        CREATE TABLE IF NOT EXISTS qc_files (
            id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL REFERENCES work_records(id),
            attempt_id INTEGER REFERENCES qc_attempts(id), name TEXT NOT NULL, data BLOB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS qc_files_record ON qc_files(record_id,attempt_id,id);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'linked' not in {row[1] for row in db.execute('PRAGMA table_info(qc_details)')}:
            db.execute('ALTER TABLE qc_details ADD COLUMN linked INTEGER NOT NULL DEFAULT 0')


def can_assign_qc(user):
    return user[1] == 'admin' or (user[4] == 'qc' and
           bool({'qc_assignment', 'department_assignment'} & set((user[2] or '').split(','))))


def qc_employees(db):
    return db.execute("""
        SELECT username,full_name FROM users WHERE active=1 AND department='qc'
        AND (role='admin' OR modules IS NULL OR instr(',' || modules || ',', ',qc,')>0
             OR instr(',' || modules || ',', ',quality,')>0)
        ORDER BY full_name,username
    """).fetchall()


def qc_record(db, identity):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute("""
        SELECT r.*,
               d.standard,d.sampler,d.tester,d.author,coalesce(d.revision,0) AS revision,coalesce(d.linked,0) AS linked,
               (SELECT result FROM qc_attempts WHERE record_id=r.id ORDER BY number DESC LIMIT 1) AS result
        FROM work_records r LEFT JOIN qc_details d ON d.record_id=r.id
        WHERE r.module='qc' AND r.id=?
    """, (identity,)).fetchone()


def qc_state(record):
    if record['result']:
        return 'complete' if record['result'] == 'pass' else 'retest'
    return 'complete' if record['status'] == RECORD_STATES['complete'] else 'testing'


def qc_files(attachments):
    return validated_attachments(list(attachments), max_files=QC_FILE_COUNT, max_total=QC_FILE_LIMIT)


def add_qc_files(db, identity, attempt, files):
    db.executemany('INSERT INTO qc_files(record_id,attempt_id,name,data) VALUES (?,?,?,?)',
                   [(identity, attempt, name, attachment_store.put(db, data)) for name, data in files])


def qc_metadata(db, user, fields, record=None):
    code = field(fields, 'code', 80, required=True)
    sample = field(fields, 'sample', 180, required=True)
    stage = field(fields, 'stage', 100, required=True)
    standard = field(fields, 'standard', 4000)
    sampler = (record['sampler'] or '') if record else ''
    tester = (record['tester'] or '') if record else ''
    proposed = (fields.get('sampler', sampler), fields.get('tester', tester))
    if proposed != (sampler, tester):
        if not can_assign_qc(user):
            raise PermissionError
        names = {name for name, _ in qc_employees(db)} | {'', sampler, tester}
        if not all(person in names for person in proposed):
            raise ValueError('Chọn nhân viên QC đang hoạt động.')
    return code, sample, stage, standard, *proposed


def record_attempt(db, identity, actor, fields, files):
    result = fields.get('result')
    if result not in QC_RESULTS:
        raise ValueError('Chọn Đạt hoặc Không đạt.')
    conclusion = fields.get('conclusion', '').strip()
    if not conclusion or len(conclusion) > 4000:
        raise ValueError('Nhập kết luận hoặc chỉ tiêu không đạt, tối đa 4.000 ký tự.')
    number = db.execute('SELECT count(*)+1 FROM qc_attempts WHERE record_id=?', (identity,)).fetchone()[0]
    attempt = db.execute('INSERT INTO qc_attempts(record_id,number,result,conclusion,author) VALUES (?,?,?,?,?)',
                         (identity, number, result, conclusion, actor)).lastrowid
    add_qc_files(db, identity, attempt, files)
    state = 'complete' if result == 'pass' else 'retest'
    db.execute('UPDATE work_records SET status=? WHERE id=?', (RECORD_STATES[state], identity))
    db.execute('UPDATE qc_details SET revision=revision+1 WHERE record_id=?', (identity,))
    return attempt


def register_qc_record(db, code, sample, stage, standard, sampler, tester, actor, *, linked=False):
    identity = db.execute("""
        INSERT INTO work_records(module,code,title,description,stage,status,project,kind)
        VALUES ('qc',?,?,'',?,?,?,?)
    """, (code, sample, stage, RECORD_STATES['testing'], sample, 'quality-lot' if linked else 'live')).lastrowid
    db.execute('INSERT INTO qc_details(record_id,standard,sampler,tester,author,linked) VALUES (?,?,?,?,?,?)',
               (identity, standard, sampler, tester, actor, linked))
    return identity


def save_qc(db, identity, user, fields, attachments):
    files = qc_files(attachments)
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            if identity is None:
                code, sample, stage, standard, sampler, tester = qc_metadata(db, user, fields)
                identity = register_qc_record(db, code, sample, stage, standard, sampler, tester, user[0])
                if fields.get('result') or fields.get('conclusion', '').strip():
                    record_attempt(db, identity, user[0], fields, files)
                else:
                    add_qc_files(db, identity, None, files)
                return identity
            record = qc_record(db, identity)
            if not record:
                raise LookupError
            if record['linked']:
                raise PermissionError
            if fields.get('revision') != str(record['revision']):
                raise ValueError('Hồ sơ vừa thay đổi. Xem lại trước khi lưu.')
            action = fields.get('action')
            if action == 'details':
                code, sample, stage, standard, sampler, tester = qc_metadata(db, user, fields, record)
                db.execute('UPDATE work_records SET code=?,title=?,project=?,stage=?,progress=NULL WHERE id=?',
                           (code, sample, sample, stage, identity))
                db.execute("""
                    INSERT INTO qc_details(record_id,standard,sampler,tester,author,revision) VALUES (?,?,?,?,?,1)
                    ON CONFLICT(record_id) DO UPDATE SET standard=excluded.standard,sampler=excluded.sampler,
                        tester=excluded.tester,revision=qc_details.revision+1
                """, (identity, standard, sampler, tester, user[0]))
                add_qc_files(db, identity, None, files)
            elif action == 'result' and qc_state(record) != 'complete':
                if record['tester'] and user[0] != record['tester'] and not can_assign_qc(user):
                    raise PermissionError
                db.execute("""
                    INSERT OR IGNORE INTO qc_details(record_id,standard,sampler,tester,author) VALUES (?,'','','',?)
                """, (identity, user[0]))
                record_attempt(db, identity, user[0], fields, files)
            else:
                raise ValueError('Hồ sơ đã hoàn tất hoặc thao tác không hợp lệ.')
    except sqlite3.IntegrityError as error:
        if 'work_records.module, work_records.code' in str(error):
            raise ValueError('Mã hồ sơ QC đã có. Chọn mã khác.') from error
        raise
    return identity
