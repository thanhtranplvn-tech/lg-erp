import attachment_store
import re
import sqlite3
from datetime import date

from auth import is_ceo, job_title, user_departments
from leave_requests import review_scope
from records import MAX_ATTACHMENTS, field, validated_attachments
from work_actions import DecisionAction


URL = '/records/document-submissions'
ROUTE = re.compile(URL + r'(?:/(new|[1-9][0-9]{0,17})(?:/files/([1-9][0-9]{0,17}))?)?')
SIGN_PERMISSION = 'document_sign'
MANAGE_ATTACHMENTS = 'manage_attachments'
REMOVE_FILE_PREFIX = 'remove_file_'
MANAGEMENT_TITLE = re.compile(
    r'^(?:quyen )?(?:truong (?:phong|bo phan)|pho (?:truong )?(?:phong|bo phan)|'
    r'(?:pho )?(?:tong )?giam doc|tgd|ptgd|ceo|(?:pho )?chu tich|'
    r'thanh vien (?:hoi dong (?:quan tri|thanh vien)|hdqt|hdtv))(?: |$)'
)
KINDS = {'report': 'Báo cáo xin ý kiến', 'document': 'Văn bản trình duyệt', 'contract': 'Hợp đồng',
         'appendix': 'Phụ lục hợp đồng', 'minutes': 'Biên bản', 'other': 'Hồ sơ khác'}
CONTRACTS = ('contract', 'appendix')
PARTNER_LIMIT = 180
STATES = {'draft': 'Bản nháp', 'review': 'Chờ duyệt', 'returned': 'Cần bổ sung', 'signing': 'Chờ ký',
          'approved': 'Đã duyệt', 'content_approved': 'Đã duyệt nội dung · Chưa có bản ký',
          'signed': 'Đã ký', 'rejected': 'Đã từ chối'}
EVENTS = {'save': 'Lưu bản nháp', 'submit': 'Trình hồ sơ', 'review': 'Duyệt hồ sơ', 'sign': 'Xác nhận đã ký',
          'approve_content': 'Duyệt nội dung', 'attach_signed': 'Bổ sung bản đã ký',
          'return': 'Trả hồ sơ bổ sung', 'reject': 'Từ chối hồ sơ', 'assign': 'Đổi người xử lý'}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS document_submissions (
            id INTEGER PRIMARY KEY, author TEXT NOT NULL REFERENCES users(username), department TEXT NOT NULL,
            state TEXT NOT NULL, version INTEGER NOT NULL, revision INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS document_submission_versions (
            submission INTEGER NOT NULL REFERENCES document_submissions(id), version INTEGER NOT NULL,
            kind TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL, due TEXT NOT NULL,
            partner TEXT NOT NULL, number TEXT NOT NULL, effective TEXT NOT NULL, expires TEXT NOT NULL,
            reviewer TEXT NOT NULL, signer TEXT NOT NULL,
            legal INTEGER REFERENCES legal_documents(id), procurement INTEGER REFERENCES procurement_requests(id),
            PRIMARY KEY(submission,version)
        );
        CREATE TABLE IF NOT EXISTS document_submission_files (
            id INTEGER PRIMARY KEY, submission INTEGER NOT NULL, version INTEGER NOT NULL,
            name TEXT NOT NULL, data BLOB NOT NULL, signed INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(submission,version) REFERENCES document_submission_versions(submission,version)
        );
        CREATE TABLE IF NOT EXISTS document_submission_events (
            id INTEGER PRIMARY KEY, submission INTEGER NOT NULL, version INTEGER NOT NULL,
            actor TEXT NOT NULL REFERENCES users(username), action TEXT NOT NULL, note TEXT NOT NULL,
            recipient TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(submission,version) REFERENCES document_submission_versions(submission,version)
        );
        CREATE INDEX IF NOT EXISTS document_submission_inbox ON document_submission_events(recipient,seen,id);
    """)


def can_sign(user):
    return is_ceo(user) or ('management' in user_departments(user) and SIGN_PERMISSION in (user[2] or '').split(','))


def can_review(user, department, kind):
    teams = user_departments(user)
    lead = job_title(user).startswith(('truong phong', 'pho phong', 'truong bo phan', 'pho bo phan', 'giam doc', 'pho giam doc'))
    legal = kind in CONTRACTS and 'ra' in teams and (user[2] is None or 'ra' in user[2].split(','))
    sales_finance_review = department == 'sales' and review_scope(user)[0] == 'hr'
    return user[1] == 'admin' or 'management' in teams or (department in teams and lead) or legal or sales_finance_review


def can_choose_reviewer(user, department, kind):
    return bool(MANAGEMENT_TITLE.match(job_title(user))) and can_review(user, department, kind)


def can_choose_signer(user):
    return bool(MANAGEMENT_TITLE.match(job_title(user))) and can_sign(user)


def people(db):
    return db.execute("""SELECT username,role,modules,full_name,department,position FROM users
                         WHERE active=1 ORDER BY full_name,username""").fetchall()


CURRENT_VERSION = """FROM document_submissions s JOIN document_submission_versions v
                     ON v.submission=s.id AND v.version=s.version"""
SELECT = f"""SELECT s.id,s.author,s.department,s.state,s.revision,v.version,v.kind,v.title,v.description,v.due,
                    v.partner,v.number,v.effective,v.expires,v.reviewer,v.signer,v.legal,v.procurement
             {CURRENT_VERSION}"""
VISIBLE = "(s.author=:actor OR :oversight OR (s.state<>'draft' AND (v.reviewer=:actor OR v.signer=:actor)))"
VISIBLE_FILES = """FROM document_submission_files f
                   WHERE f.submission=:submission AND (f.version=:version OR f.version IN (
                       SELECT version FROM document_submission_events
                       WHERE submission=:submission AND action='submit'))"""


def rows(db, user, identity=None):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(f"""{SELECT} WHERE {VISIBLE} AND (:identity IS NULL OR s.id=:identity)
                               ORDER BY s.id DESC""",
                          dict(actor=user[0], identity=identity, oversight=user[1] == 'admin' or is_ceo(user)))


def visible_files(db, row):
    return db.execute(f'SELECT f.id,f.version,f.name,f.signed {VISIBLE_FILES} ORDER BY f.signed DESC,f.version DESC,f.id',
                      dict(submission=row['id'], version=row['version']))


def file_data(db, row, file_id):
    return db.execute(f'SELECT f.name,f.data {VISIBLE_FILES} AND f.id=:file',
                      dict(submission=row['id'], version=row['version'], file=file_id)).fetchone()


def actions(row, user):
    actor = user[0]
    if row['state'] == 'draft' and row['author'] == actor:
        return ('save', 'submit')
    if row['state'] == 'returned' and row['author'] == actor:
        return ('submit',)
    if row['state'] == 'review' and row['reviewer'] == actor and can_review(user, row['department'], row['kind']):
        return ('review', 'return', 'reject')
    if row['signer'] == actor and can_sign(user):
        if row['state'] == 'signing':
            return ('approve_content', 'sign', 'return', 'reject')
        if row['state'] == 'content_approved':
            return ('attach_signed',)
    if user[1] == 'admin' and row['state'] in ('review', 'signing'):
        return ('assign',)
    return ()


def read_id(value):
    return int(value) if re.fullmatch(r'[1-9][0-9]{0,17}', value) else None


def read_date(fields, key, label):
    value = fields.get(key, '')
    if not value:
        return ''
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError(f'{label} không hợp lệ.') from error


def legal_choices(db, access):
    from legal_documents import visible
    # visible() returns the newest accessible revision first, including history for managers.
    choices = {}
    for row in visible(db, access):
        choices.setdefault(row['document'], row['title'])
    return choices



def procurement_choices(db, actor):
    return dict(db.execute('SELECT id,title FROM procurement_requests WHERE author=? ORDER BY id DESC', (actor,)))


def retained_attachments(db, identity, version, fields, incoming):
    managing = fields.get(MANAGE_ATTACHMENTS) == '1'
    if incoming and not managing:
        return []
    saved = [key for (key,) in db.execute('''SELECT id FROM document_submission_files
        WHERE submission=? AND version=? AND signed=0 ORDER BY id''', (identity, version))]
    if not managing:
        return saved
    removed = {read_id(key.removeprefix(REMOVE_FILE_PREFIX)) for key, value in fields.items()
               if key.startswith(REMOVE_FILE_PREFIX) and value == '1'}
    if removed.difference(saved):
        raise ValueError('Tệp được chọn không thuộc phiên bản hiện tại. Mở lại hồ sơ rồi thử lại.')
    retained = [key for key in saved if key not in removed]
    if len(retained) + len(incoming) > MAX_ATTACHMENTS:
        raise ValueError(f'Mỗi phiên bản giữ tối đa {MAX_ATTACHMENTS} tệp kể cả tệp đã lưu. Bỏ bớt tệp rồi thử lại.')
    return retained


def version_fields(db, user, department, fields, access, *, submitting):
    kind = fields.get('kind')
    if kind not in KINDS:
        raise ValueError('Chọn loại hồ sơ.')
    contract = kind in CONTRACTS
    title = field(fields, 'title', 160, required=True)
    description = field(fields, 'description', 3500, required=submitting)
    due = read_date(fields, 'due', 'Hạn xử lý')
    partner = fields.get('partner', '').strip()
    if submitting and contract and not partner:
        raise ValueError('Nhập tên đối tác hoặc bên ký trong phần Thông tin hồ sơ.')
    if len(partner) > PARTNER_LIMIT:
        raise ValueError(f'Tên đối tác hoặc bên ký tối đa {PARTNER_LIMIT} ký tự.')
    number = field(fields, 'number', 100)
    effective, expires = (read_date(fields, key, label) for key, label in
                          (('effective', 'Ngày hiệu lực'), ('expires', 'Ngày hết hiệu lực')))
    if effective and expires and expires < effective:
        raise ValueError('Ngày hết hiệu lực phải từ ngày bắt đầu hiệu lực trở đi.')
    reviewer, signer = (field(fields, key, 40) for key in ('reviewer', 'signer'))
    active = {person[0]: person for person in people(db)}
    if (submitting and not reviewer) or (reviewer and (reviewer not in active or
                                                       not can_choose_reviewer(active[reviewer], department, kind))):
        raise ValueError('Chọn người duyệt thuộc cấp quản lý, đang hoạt động và có quyền xử lý loại hồ sơ này.')
    if (submitting and contract and not signer) or (signer and (signer not in active or not can_choose_signer(active[signer]))):
        raise ValueError('Chọn người ký thuộc cấp quản lý, đang hoạt động và có thẩm quyền ký hồ sơ.')
    legal, procurement = (read_id(fields.get(key, '')) for key in ('legal', 'procurement'))
    if fields.get('legal') and legal not in legal_choices(db, access):
        raise ValueError('Chọn hồ sơ pháp lý trong danh sách được phép xem.')
    if fields.get('procurement') and procurement not in procurement_choices(db, user[0]):
        raise ValueError('Chọn đề xuất mua/sửa do anh/chị lập.')
    return kind,title,description,due,partner,number,effective,expires,reviewer,signer,legal,procurement


def save(db, user, identity, fields, attachments, access):
    action, actor = fields.get('action'), user[0]
    with db:
        db.execute('BEGIN IMMEDIATE')
        user = db.execute("""SELECT username,role,modules,full_name,department,position FROM users
                             WHERE active=1 AND username=?""", (actor,)).fetchone()
        if user is None:
            raise PermissionError
        row = rows(db, user, identity).fetchone() if identity else None
        if identity and not row:
            raise LookupError
        if action not in (actions(row, user) if row else ('save', 'submit')):
            raise PermissionError
        if row and fields.get('revision') != str(row['revision']):
            raise ValueError('Hồ sơ đã thay đổi. Mở lại trang trước khi thao tác.')
        version = row['version'] if row else 0
        department = row['department'] if row else user[4]
        files = validated_attachments(attachments)
        note = field(fields, 'note', 2000, required=action in ('return', 'reject', 'assign'))
        signing = action in ('sign', 'attach_signed')
        if files and action not in ('save', 'submit') and not signing:
            raise ValueError('Thao tác này chỉ nhận ghi chú.')
        if action in ('save', 'submit'):
            values = version_fields(db, user, department, fields, access, submitting=action == 'submit')
            recipient = values[8] if action == 'submit' else ''
            retained = retained_attachments(db, identity, version, fields, files)
            if action == 'submit' and not (files or retained):
                raise ValueError('Đính kèm tài liệu trước khi trình hồ sơ.')
            version += 1
            state = 'review' if action == 'submit' else 'draft'
            if not row:
                identity = db.execute('INSERT INTO document_submissions(author,department,state,version) VALUES (?,?,?,?)',
                                      (actor, department, state, version)).lastrowid
            db.execute('INSERT INTO document_submission_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (identity, version, *values))
            db.executemany('''INSERT INTO document_submission_files(submission,version,name,data)
                              SELECT submission,?,name,data FROM document_submission_files WHERE id=?''',
                           ((version, key) for key in retained))
        else:
            recipient = row['author']
            if action == 'review':
                state = 'signing' if row['signer'] else 'approved'
                if row['signer']:
                    if not any(person[0] == row['signer'] and can_sign(person) for person in people(db)):
                        raise ValueError('Người ký không còn thẩm quyền. Trả hồ sơ để chọn người ký khác.')
                    recipient = row['signer']
            elif action == 'approve_content':
                state = 'content_approved'
            elif signing:
                if len(files) != 1:
                    raise ValueError('Đính kèm một tệp hồ sơ đã ký.')
                state = 'signed'
            elif action == 'assign':
                state = row['state']
                recipient = fields.get('assignee', '')
                review = state == 'review'
                eligible = [person[0] for person in people(db)
                            if (can_choose_reviewer(person, department, row['kind']) if review else can_choose_signer(person))]
                key = 'reviewer' if review else 'signer'
                if recipient not in eligible or recipient == row[key]:
                    raise ValueError('Chọn người xử lý khác có thẩm quyền.')
                db.execute(f'UPDATE document_submission_versions SET {key}=? WHERE submission=? AND version=?',
                           (recipient, identity, version))
                note = f'{row[key]} → {recipient} · {note}'
            else:
                state = 'returned' if action == 'return' else 'rejected'
        db.executemany('INSERT INTO document_submission_files(submission,version,name,data,signed) VALUES (?,?,?,?,?)',
                       ((identity, version, name, attachment_store.put(db, data), int(signing)) for name, data in files))
        if row:
            db.execute('UPDATE document_submissions SET state=?,version=?,revision=revision+1 WHERE id=?',
                       (state, version, identity))
        db.execute("""INSERT INTO document_submission_events(submission,version,actor,action,note,recipient)
                      VALUES (?,?,?,?,?,?)""", (identity,version,actor,action,note,recipient if recipient != actor else ''))
    return identity


def attention(db, user):
    for row in rows(db, user):
        available = actions(row, user)
        if 'review' in available or 'sign' in available:
            yield DecisionAction(f'{URL}/{row["id"]}', row['title'],
                                 'Duyệt hồ sơ trình' if 'review' in available else 'Duyệt ký hồ sơ', row['due'])
        elif row['author'] == user[0] and row['state'] == 'returned':
            yield f'{URL}/{row["id"]}', row['title'], 'Bổ sung hồ sơ trình', row['due']


def notices(db, user):
    return db.execute(f"""SELECT e.id,s.id,v.title,e.action {CURRENT_VERSION}
        JOIN document_submission_events e ON e.submission=s.id
        WHERE e.recipient=:actor AND e.seen=0 AND {VISIBLE} ORDER BY e.id DESC""",
        dict(actor=user[0], oversight=user[1] == 'admin' or is_ceo(user))).fetchall()


def read_notices(db, user, event=None):
    eligible = [(key, identity) for key, identity, _, _ in notices(db, user) if event is None or key == event]
    with db:
        db.executemany('UPDATE document_submission_events SET seen=1 WHERE id=?',
                       ((key,) for key, _ in eligible))
    return eligible[0][1] if eligible and event else None
