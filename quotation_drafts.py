import attachment_store
import json
import re

import quote_intake
from quotation_products import QuoteFieldError, checked_field
from records import MAX_ATTACHMENTS, field, validated_attachments


FILE_ROUTE = re.compile(r'/quotations/drafts/([0-9]{1,18})/files/([1-5])')
FILE_EDIT_FIELD = 'manage_attachments'
FILE_REMOVE_PREFIX = 'remove_attachment_'
FORM_FIELDS = {'customer_id': 18, 'opportunity_id': 18, 'product': 160, 'specification': 2000,
               'quantity': 100, 'due': 10, 'market_comparison': 3000}


class DraftAlreadySent(Exception):
    def __init__(self, quote_id):
        self.quote_id = quote_id
        super().__init__(quote_id)


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS quotation_request_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner TEXT NOT NULL REFERENCES users(username),
            revision INTEGER NOT NULL,
            title TEXT NOT NULL,
            fields TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS quotation_request_drafts_owner ON quotation_request_drafts(owner, id);
        CREATE TABLE IF NOT EXISTS quotation_request_draft_files (
            draft_id INTEGER NOT NULL REFERENCES quotation_request_drafts(id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL,
            name TEXT NOT NULL,
            data BLOB NOT NULL,
            PRIMARY KEY(draft_id,ordinal)
        );
        CREATE TABLE IF NOT EXISTS quotation_request_draft_submissions (
            draft_id INTEGER PRIMARY KEY,
            owner TEXT NOT NULL REFERENCES users(username),
            draft_revision INTEGER NOT NULL,
            quote_id INTEGER NOT NULL UNIQUE REFERENCES quotations(id) ON DELETE CASCADE
        );
    ''')


def load(db, actor, identity):
    row = db.execute('SELECT revision, fields FROM quotation_request_drafts WHERE id=? AND owner=?', (identity, actor)).fetchone()
    if row is None:
        raise LookupError('Không tìm thấy bản nháp.')
    return json.loads(row[1]) | {'draft_id': str(identity), 'draft_revision': str(row[0])}


def submitted_quote(db, actor, draft_id):
    return db.execute('''SELECT s.quote_id,s.draft_revision FROM quotation_request_draft_submissions s
        JOIN quotations q ON q.id=s.quote_id WHERE s.draft_id=? AND s.owner=?''', (draft_id, actor)).fetchone()


def record_submission(db, actor, draft_id, draft_revision, quote_id):
    db.execute('''INSERT INTO quotation_request_draft_submissions(draft_id,owner,draft_revision,quote_id)
        VALUES (?,?,?,?)''', (draft_id, actor, draft_revision, quote_id))


def revision(db, actor, fields, *, sending=False):
    identity = fields.get('draft_id', '')
    if not identity or not re.fullmatch(r'[0-9]{1,18}', identity):
        raise LookupError('Không tìm thấy bản nháp.')
    try:
        stored = load(db, actor, identity)
    except LookupError:
        sent = submitted_quote(db, actor, identity)
        if not sent:
            raise
        quote_id, sent_revision = sent
        if sending and fields.get('draft_revision') == str(sent_revision):
            raise DraftAlreadySent(quote_id) from None
        raise ValueError('Bản nháp này đã được gửi. Mở phiếu đã gửi trong danh sách yêu cầu báo giá để kiểm tra.') from None
    if fields.get('draft_revision') != stored['draft_revision']:
        raise ValueError('Bản nháp vừa thay đổi. Mở lại từ danh sách báo giá trước khi tiếp tục.')
    return int(identity)


def file_names(db, actor, identity):
    return db.execute('''SELECT f.ordinal,f.name FROM quotation_request_draft_files f
        JOIN quotation_request_drafts d ON d.id=f.draft_id WHERE d.owner=? AND d.id=? ORDER BY f.ordinal''', (actor, identity))


def file_data(db, actor, identity, ordinal):
    return db.execute('''SELECT f.name,f.data FROM quotation_request_draft_files f
        JOIN quotation_request_drafts d ON d.id=f.draft_id WHERE d.owner=? AND d.id=? AND f.ordinal=?''',
        (actor, identity, ordinal)).fetchone()


def stored_files(db, identity):
    rows = db.execute('SELECT ordinal,name,data FROM quotation_request_draft_files WHERE draft_id=? ORDER BY ordinal',
                      (identity,))
    return [(n, name, attachment_store.load(db, data)) for n, name, data in rows]


def combine_files(fields, saved, incoming):
    removals = fields if fields.get(FILE_EDIT_FIELD) == '1' else {}
    files = [(name, data) for ordinal, name, data in saved
             if removals.get(f'{FILE_REMOVE_PREFIX}{ordinal}') != '1']
    files.extend(incoming)
    if len(files) > MAX_ATTACHMENTS:
        raise QuoteFieldError('attachment', f'Chỉ giữ tối đa {MAX_ATTACHMENTS} tệp, gồm cả tệp đã lưu. Bỏ bớt tệp rồi thử lại.')
    return files


def recent(db, actor):
    return db.execute('''SELECT id,title,updated_at FROM quotation_request_drafts
        WHERE owner=? ORDER BY updated_at DESC,id DESC''', (actor,))


def save(db, actor, fields, attachment, *, receipt=False):
    pending = {key: field(fields, key, limit) for key, limit in FORM_FIELDS.items()}
    pending.update(quote_intake.draft_payload(fields))
    files = checked_field('attachment', validated_attachments, attachment)
    rows = json.loads(pending.get('quotation_products') or '[]')
    title = next((item['name'][:160] for item in rows if isinstance(item.get('name'), str) and item['name'].strip()),
                 pending['product']) or 'Yêu cầu chưa đặt tên'
    payload = json.dumps(pending, ensure_ascii=False)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if fields.get('draft_id'):
            identity = revision(db, actor, fields)
            db.execute('''UPDATE quotation_request_drafts SET title=?,fields=?,revision=revision+1,updated_at=CURRENT_TIMESTAMP
                WHERE id=?''', (title, payload, identity))
        else:
            identity = db.execute('INSERT INTO quotation_request_drafts(owner,revision,title,fields) VALUES (?,1,?,?)',
                                  (actor, title, payload)).lastrowid
        edit_files = fields.get(FILE_EDIT_FIELD) == '1'
        remove_saved = edit_files and any(
            fields.get(f'{FILE_REMOVE_PREFIX}{ordinal}') == '1' for ordinal in range(1, MAX_ATTACHMENTS + 1)
        )
        if files or remove_saved:
            if edit_files:
                files = combine_files(fields, stored_files(db, identity), files)
            db.execute('DELETE FROM quotation_request_draft_files WHERE draft_id=?', (identity,))
            db.executemany('INSERT INTO quotation_request_draft_files VALUES (?,?,?,?)',
                           [(identity, ordinal, name, attachment_store.put(db, data)) for ordinal, (name, data) in enumerate(files, 1)])
        if receipt:
            version = db.execute('SELECT revision FROM quotation_request_drafts WHERE id=?', (identity,)).fetchone()[0]
            return identity, version, list(file_names(db, actor, identity))
    return identity


def submit(db, actor, fields, files):
    identity = revision(db, actor, fields, sending=True)
    if fields.get(FILE_EDIT_FIELD) == '1':
        files = combine_files(fields, stored_files(db, identity), files)
    elif not files:
        files = [(name, data) for _, name, data in stored_files(db, identity)]
    db.execute('DELETE FROM quotation_request_drafts WHERE id=?', (identity,))
    return identity, files
