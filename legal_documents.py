from datetime import date, datetime, timedelta, timezone
from html import escape
import re

from auth import is_ceo, job_title, user_departments
from crm import search_text
from document_submissions import URL as SUBMISSION_URL
from file_views import attachment_links
from records import field, validated_attachment


LEGAL_URL = '/records/legal-documents'
LEGAL_PATH = re.compile(LEGAL_URL + r'(?:/([1-9][0-9]{0,17})(?:/file/([1-9][0-9]{0,17}))?)?')


def legal_access(user, allowed):
    if user[1] == 'admin' or is_ceo(user) or ('ra' in user_departments(user) and 'ra' in allowed):
        return 'editor'
    if 'sales' in user_departments(user) or re.match(r'^(truong phong|pho phong|giam doc)(?:$| )', job_title(user)):
        return 'reader'
    return ''


def initialize_legal_documents(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS legal_documents (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL, reference TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS legal_document_versions (
            id INTEGER PRIMARY KEY, document INTEGER NOT NULL REFERENCES legal_documents(id),
            version INTEGER NOT NULL, expires TEXT NOT NULL, note TEXT NOT NULL,
            filename TEXT NOT NULL, content BLOB NOT NULL, author TEXT NOT NULL,
            uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, approved_by TEXT, approved_at TEXT,
            UNIQUE(document,version)
        );
    """)


def save_legal_document(db, user, identity, fields, attachment):
    action = fields.get('action')
    if action == 'approve' and identity:
        with db:
            db.execute('BEGIN IMMEDIATE')
            updated = db.execute("""
                UPDATE legal_document_versions SET approved_by=?,approved_at=CURRENT_TIMESTAMP
                WHERE document=? AND id=? AND approved_by IS NULL AND id=(
                    SELECT max(id) FROM legal_document_versions WHERE document=?
                )
            """, (user, identity, fields.get('version'), identity))
            if not updated.rowcount:
                raise ValueError('Phiên bản vừa thay đổi. Mở lại hồ sơ để kiểm tra.')
        return identity
    if action != 'upload':
        raise ValueError('Thao tác hồ sơ không hợp lệ.')
    filename, content = validated_attachment(attachment)
    if not filename:
        raise ValueError('Chọn tệp hồ sơ cần tải lên.')
    expires = fields.get('expires', '')
    if expires:
        try:
            expires = date.fromisoformat(expires).isoformat()
        except ValueError as error:
            raise ValueError('Ngày hết hiệu lực không hợp lệ.') from error
    note = field(fields, 'note', 1000)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if identity is None:
            identity = db.execute('INSERT INTO legal_documents(title,category,reference) VALUES (?,?,?)', (
                field(fields, 'title', 160, required=True), field(fields, 'category', 80, required=True),
                field(fields, 'reference', 80),
            )).lastrowid
        elif not db.execute('SELECT 1 FROM legal_documents WHERE id=?', (identity,)).fetchone():
            raise LookupError
        db.execute("""
            INSERT INTO legal_document_versions(document,version,expires,note,filename,content,author)
            SELECT ?,coalesce(max(version),0)+1,?,?,?,?,? FROM legal_document_versions WHERE document=?
        """, (identity, expires, note, filename, content, user, identity))
    return identity


def legal_file(db, identity, version, editor):
    return db.execute("""
        SELECT filename,content FROM legal_document_versions WHERE document=? AND id=?
          AND (? OR id=(SELECT max(id) FROM legal_document_versions WHERE document=? AND approved_by IS NOT NULL)
               AND (expires='' OR expires>=date('now','+7 hours')))
    """, (identity, version, editor, identity)).fetchone()


def legal_upload(identity, csrf, values):
    action = f'{LEGAL_URL}/{identity}' if identity else LEGAL_URL
    metadata = ''.join(
        f'<label>{label}<input name="{name}" maxlength="{limit}" value="{escape(values.get(name, ""))}"{required}></label>'
        for name, label, limit, required in (
            ('title', 'Tên hồ sơ', 160, ' required'), ('category', 'Nhóm tài liệu', 80, ' required'),
            ('reference', 'Số hiệu', 80, ''),
        )
    ) if not identity else ''
    return f"""<details class="action-panel"{' open' if values else ''}><summary>{'Tải phiên bản mới' if identity else 'Tạo hồ sơ'}</summary>
<form method="post" enctype="multipart/form-data" action="{action}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="upload">
<div class="profile-fields">{metadata}<label>Ngày hết hiệu lực<input type="date" name="expires" value="{escape(values.get('expires', ''))}"></label></div>
<label>Ghi chú phiên bản<textarea name="note" maxlength="1000">{escape(values.get('note', ''))}</textarea></label>
<label>Tệp hồ sơ, tối đa 10 MB<input type="file" name="attachment" required></label>
<button>Lưu để duyệt</button></form></details>"""


def legal_page(db, identity, csrf, editor, query, *, values=None, error=''):
    alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    values = values or {}
    if identity is None:
        entries = []
        matches = search_text(query)
        for number, title, category, reference, expires, approved in db.execute("""
            SELECT d.id,d.title,d.category,d.reference,v.expires,v.approved_by
            FROM legal_documents d JOIN legal_document_versions v ON v.id=(
                SELECT max(id) FROM legal_document_versions WHERE document=d.id AND (? OR approved_by IS NOT NULL)
            )
            WHERE ? OR v.expires='' OR v.expires>=date('now','+7 hours') ORDER BY d.title,d.id
        """, (editor, editor)):
            if matches in search_text(f'{title} {category} {reference}'):
                status = legal_status(expires, approved)
                entries.append(f'<a class="work-row" href="{LEGAL_URL}/{number}"><span>{escape(category)}</span>'
                               f'<strong>{escape(title)}</strong><span>{status}</span></a>')
        create = legal_upload(None, csrf, values) if editor else ''
        return f"""<header class="page-intro"><h1>Hồ sơ pháp lý</h1><div class="filters">
<a class="button" href="{SUBMISSION_URL}/new?kind=contract">Trình hợp đồng</a>
<a href="{SUBMISSION_URL}/new?kind=appendix">Trình phụ lục</a><a href="{SUBMISSION_URL}">Hồ sơ tôi trình</a></div></header>
<section class="panel">{alert}{create}<form method="get" action="{LEGAL_URL}">
<label>Tìm tên, nhóm tài liệu hoặc số hiệu<input name="q" type="search" maxlength="160" value="{escape(query)}"></label>
<button>Tìm</button></form>{''.join(entries) or '<p>Chưa có hồ sơ phù hợp.</p>'}</section>"""
    document = db.execute('SELECT title,category,reference FROM legal_documents WHERE id=?', (identity,)).fetchone()
    versions = db.execute("""
        SELECT id,version,expires,note,filename,author,uploaded_at,approved_by,approved_at
        FROM legal_document_versions WHERE document=? AND (? OR (id=(
            SELECT max(id) FROM legal_document_versions WHERE document=? AND approved_by IS NOT NULL
        ) AND (expires='' OR expires>=date('now','+7 hours'))))
        ORDER BY version DESC
    """, (identity, editor, identity)).fetchall()
    if not document or not versions:
        raise LookupError
    title, category, reference = document
    entries = []
    for number, version, expires, note, filename, author, uploaded, approved, approved_at in versions:
        approve = ''
        if editor and not approved and not entries:
            approve = f"""<form method="post" action="{LEGAL_URL}/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="approve">
<input type="hidden" name="version" value="{number}"><button>Duyệt chia sẻ</button></form>"""
        audit = f' · Đã duyệt bởi {escape(approved)} vào {approved_at} UTC' if approved else ''
        entries.append(f"""<li><strong>Phiên bản {version} · {legal_status(expires, approved)}</strong>
<span>{'Hết hiệu lực ' + expires if expires else 'Không có ngày hết hiệu lực'}</span>
{attachment_links(f'{LEGAL_URL}/{identity}/file/{number}', filename)}
<p class="record-text">{escape(note)}</p><small>{escape(author)} · {uploaded} UTC{audit}</small>{approve}</li>""")
    upload = legal_upload(identity, csrf, values) if editor else ''
    return f"""<a href="{LEGAL_URL}" class="back-link">← Hồ sơ pháp lý</a>
<header class="page-intro"><h1>{escape(title)}</h1><p>{escape(category)} {escape(reference)}</p>
<a class="button" href="{SUBMISSION_URL}/new?kind=contract&amp;legal={identity}">Trình hồ sơ liên quan</a></header>
{alert}{upload}<section class="panel"><h2>Tài liệu</h2><ul>{''.join(entries)}</ul></section>"""


def legal_status(expires, approved):
    if not approved:
        return 'Chờ duyệt chia sẻ'
    today = datetime.now(timezone(timedelta(hours=7))).date()
    if expires and expires < today.isoformat():
        return 'Hết hiệu lực'
    if expires and expires <= (today + timedelta(days=30)).isoformat():
        return 'Sắp hết hiệu lực'
    return 'Đã duyệt chia sẻ'
