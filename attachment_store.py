"""Lossless storage for ERP attachments, within the same SQLite transaction and backup.

Legacy bytes, empty placeholders and small files stay inline. Only an INTEGER in
one of the listed binary columns is an internal reference. Uploaded bytes are
never interpreted as an ID. Always check record permissions before resolving.
"""
import hashlib
import sqlite3
import zlib

MIN_SIZE = 1024
MAX_SIZE = 150 * 1024**2
COLUMNS = {
    'work_updates': ('file_data',), 'work_update_files': ('data',),
    'workplace_task_files': ('file_data',), 'workplace_event_files': ('file_data',),
    'community_messages': ('content',), 'account_avatars': ('image',),
    'profile_covers': ('image',), 'community_images': ('image',),
    'qc_files': ('data',), 'quality_incident_files': ('data',),
    'design_requests': ('reference_data',), 'design_versions': ('data',),
    'procurement_events': ('data',), 'supplier_payment_events': ('data',),
    'legal_document_versions': ('content',), 'legal_extra_files': ('content',),
    'research_intake_files': ('data',), 'manufacturing_documents': ('data',),
    'training_materials': ('data',), 'document_submission_files': ('data',),
    'production_ra_files': ('data',), 'delivery_history': ('data',),
    'quotation_requirement_files': ('data',), 'quotation_request_draft_files': ('data',),
    'quotation_versions': ('file_data', 'result_data'),
    'quotation_finance_reviews': ('feedback_data', 'result_data'),
    'quotation_signatures': ('data',), 'quotation_cost_estimates': ('pdf',),
    'quotation_margin_base': ('pdf',), 'quotation_demo_cases': ('pdf',),
}


def columns(db):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, fields in COLUMNS.items():
        if table in tables:
            for field in fields:
                yield table, field


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS attachment_objects(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        digest BLOB NOT NULL UNIQUE CHECK(length(digest)=32),
        original_size INTEGER NOT NULL CHECK(original_size>0),
        codec TEXT NOT NULL CHECK(codec IN ('raw','zlib')),
        payload BLOB NOT NULL,
        refs INTEGER NOT NULL DEFAULT 0 CHECK(refs>=0)
    )""")
    # Cover SQL copies, cascades, reassignment, replacement and recall. Only
    # the final unlink frees the object. All identifiers are static above.
    for table, col in columns(db):
        prefix = f'attachment_{table}_{col}'
        link = f"""UPDATE attachment_objects SET refs=refs+1 WHERE id=NEW.{col};
                   SELECT CASE WHEN changes()<>1 THEN RAISE(ABORT,'missing attachment') END;"""
        unlink = f"""UPDATE attachment_objects SET refs=refs-1 WHERE id=OLD.{col};
                     DELETE FROM attachment_objects WHERE id=OLD.{col} AND refs=0;"""
        for name, event, condition, body in (
                ('add', 'INSERT', f"typeof(NEW.{col})='integer'", link),
                ('drop', 'DELETE', f"typeof(OLD.{col})='integer'", unlink),
                ('new', f'UPDATE OF {col}', f"typeof(NEW.{col})='integer' AND NEW.{col} IS NOT OLD.{col}", link),
                ('old', f'UPDATE OF {col}', f"typeof(OLD.{col})='integer' AND NEW.{col} IS NOT OLD.{col}", unlink)):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS {prefix}_{name} AFTER {event}
                        ON {table} WHEN {condition} BEGIN {body} END""")


def enabled(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='attachment_objects'").fetchone() is not None


def load(db, value):
    if value is None or isinstance(value, (bytes, memoryview)):
        return value
    if type(value) is not int:
        raise sqlite3.DataError('Invalid attachment reference')
    row = db.execute('SELECT digest,original_size,codec,payload FROM attachment_objects WHERE id=?',
                     (value,)).fetchone()
    if not row or not 0 < row[1] <= MAX_SIZE:
        raise sqlite3.DataError('Missing or oversized attachment')
    digest, size, codec, data = row
    if codec == 'zlib':
        decoder = zlib.decompressobj()
        try:
            data = decoder.decompress(data, size + 1)
        except zlib.error as exc:
            raise sqlite3.DataError('Corrupt compressed attachment') from exc
        if not decoder.eof or decoder.unused_data:
            raise sqlite3.DataError('Invalid compressed attachment')
    elif codec != 'raw':
        raise sqlite3.DataError('Unknown attachment codec')
    if len(data) != size or hashlib.sha256(data).digest() != digest:
        raise sqlite3.DataError('Attachment integrity check failed')
    return data


def put(db, data):
    """Call inside the owner's write transaction. Never accept IDs from forms."""
    if data is None:
        return None
    if not isinstance(data, (bytes, memoryview)):
        raise TypeError('Expected file bytes')
    if len(data) < MIN_SIZE or len(data) > MAX_SIZE or not enabled(db):
        return data
    digest = hashlib.sha256(data).digest()
    found = db.execute('SELECT id FROM attachment_objects WHERE digest=?', (digest,)).fetchone()
    if found:
        if load(db, found[0]) != data:
            raise sqlite3.DataError('Attachment mismatch')
        return found[0]
    # Bound CPU time on large uploads. Keep the original stream if smaller.
    compressed = zlib.compress(data, 9 if len(data) <= 2**20 else 6)
    codec, payload = ('zlib', compressed) if len(compressed) < len(data) else ('raw', data)
    del compressed
    db.execute("""INSERT INTO attachment_objects(digest,original_size,codec,payload)
                  VALUES (?,?,?,?) ON CONFLICT(digest) DO NOTHING""", (digest, len(data), codec, payload))
    return db.execute('SELECT id FROM attachment_objects WHERE digest=?', (digest,)).fetchone()[0]


def resolve(db, pair):
    return (pair[0], load(db, pair[1])) if pair else pair


def verify(db):
    """Validate physical data and each link count, including copied versions."""
    counts = {}
    for table, field in columns(db):
        for key, n in db.execute(f"""SELECT {field},count(*) FROM {table}
                                  WHERE typeof({field})='integer' GROUP BY {field}"""):
            counts[key] = counts.get(key, 0) + n
    for key, refs in db.execute('SELECT id,refs FROM attachment_objects'):
        if counts.pop(key, 0) != refs or not refs:
            raise sqlite3.IntegrityError('Invalid attachment reference count')
        load(db, key)
    if counts:
        raise sqlite3.IntegrityError('Missing attachment object')


def convert(db, *, restore=False):
    """Offline conversion only. Leave versions, filenames, IDs and access control intact."""
    if db.in_transaction:
        raise ValueError('Close existing transaction before conversion')
    changed = 0
    with db:
        db.execute('BEGIN IMMEDIATE')
        initialize(db)
        verify(db)
        for table, field in columns(db):
            where = (f"typeof({field})='integer'" if restore else
                     f"typeof({field})='blob' AND length({field}) BETWEEN {MIN_SIZE} AND {MAX_SIZE}")
            ids = db.execute(f'SELECT rowid FROM {table} WHERE {where}').fetchall()
            for (rowid,) in ids:
                value, = db.execute(f'SELECT {field} FROM {table} WHERE rowid=?', (rowid,)).fetchone()
                result = load(db, value) if restore else put(db, value)
                db.execute(f'UPDATE {table} SET {field}=? WHERE rowid=?', (result, rowid))
                if not restore and load(db, result) != value:
                    raise sqlite3.IntegrityError('Content changed during conversion')
                changed += 1
        verify(db)
    return changed


def check_restored_copy(path):
    """Inspect an isolated, restored SQLite file without opening a writable connection."""
    from contextlib import closing
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or db.execute('PRAGMA foreign_key_check').fetchone():
            raise sqlite3.IntegrityError('Bản phục hồi bị lỗi SQLite hoặc thiếu liên kết.')
        if not enabled(db):
            raise ValueError('Không tìm thấy kho tệp của ERP. Kiểm tra phiên bản bản sao.')
        verify(db)
        return db.execute('SELECT count(*), coalesce(sum(refs),0) FROM attachment_objects').fetchone()


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description='Kiểm tra bản ERP đã phục hồi trên máy riêng, chỉ đọc.')
    parser.add_argument('copy', type=Path)
    unique, links = check_restored_copy(parser.parse_args().copy)
    print(f'Đã kiểm tra SQLite, liên kết và nội dung {unique} tệp trong kho tối ưu · {links} lượt sử dụng.')
