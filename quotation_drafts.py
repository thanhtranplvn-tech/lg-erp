import json
import re

import quote_intake
from records import field, validated_attachments


FILE_ROUTE = re.compile(r'/quotations/drafts/([0-9]{1,18})/files/([1-5])')
FORM_FIELDS = {'customer_id': 18, 'opportunity_id': 18, 'product': 160, 'specification': 2000,
               'quantity': 100, 'due': 10, 'market_comparison': 3000}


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
    ''')


def load(db, actor, identity):
    row = db.execute('SELECT revision, fields FROM quotation_request_drafts WHERE id=? AND owner=?', (identity, actor)).fetchone()
    if row is None:
        raise LookupError('Không tìm thấy bản nháp.')
    return json.loads(row[1]) | {'draft_id': str(identity), 'draft_revision': str(row[0])}


def revision(db, actor, fields):
    identity = fields.get('draft_id', '')
    if not identity or not re.fullmatch(r'[0-9]{1,18}', identity):
        raise LookupError('Không tìm thấy bản nháp.')
    stored = load(db, actor, identity)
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


def recent(db, actor):
    return db.execute('''SELECT id,title,updated_at FROM quotation_request_drafts
        WHERE owner=? ORDER BY updated_at DESC,id DESC''', (actor,))


def save(db, actor, fields, attachment):
    pending = {key: field(fields, key, limit) for key, limit in FORM_FIELDS.items()}
    pending.update(quote_intake.draft_payload(fields))
    files = validated_attachments(attachment)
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
        if files:
            db.execute('DELETE FROM quotation_request_draft_files WHERE draft_id=?', (identity,))
            db.executemany('INSERT INTO quotation_request_draft_files VALUES (?,?,?,?)',
                           [(identity, ordinal, name, data) for ordinal, (name, data) in enumerate(files, 1)])
    return identity


def submit(db, actor, fields, files):
    identity = revision(db, actor, fields)
    stored = files or db.execute('SELECT name,data FROM quotation_request_draft_files WHERE draft_id=? ORDER BY ordinal',
                                 (identity,)).fetchall()
    db.execute('DELETE FROM quotation_request_drafts WHERE id=?', (identity,))
    return stored
