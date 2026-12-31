"""Corporate document library. Files and sharing decisions belong to an immutable revision."""
import attachment_store
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import PurePath
import re
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from auth import is_ceo, job_title, user_departments
from drive_links import drive_link
from records import EXTENSIONS, MAX_ATTACHMENTS, MAX_FILE, field, validated_attachments

LEGAL_URL = '/records/legal-documents'
ID = r'([1-9][0-9]{0,17})'
LEGAL_PATH = re.compile(LEGAL_URL + rf'(?:/{ID}(?:/file/{ID}(?:/{ID})?)?)?')
SECTIONS = {'company': 'Doanh nghiệp', 'factory': 'Nhà máy', 'product': 'Sản phẩm'}
LIBRARY_EXTENSIONS = EXTENSIONS | {'.pptx'}
LARGE_FILE_LIMIT = 150 * 1024 * 1024
LIBRARY_BATCH_LIMIT = LARGE_FILE_LIMIT
# Use existing company records and their access rules, including earlier profiles and videos.
SALES_COLLECTIONS = {
    'profile': 'Hồ sơ năng lực',
    'catalogue': 'Catalogue',
    'kit': 'Sale kit',
    'video': 'Video giới thiệu',
}
SOP = 'Quy trình thao tác chuẩn (SOP)'
CATEGORIES = {
    'company': (*SALES_COLLECTIONS.values(), 'Đăng ký doanh nghiệp', 'Tài liệu doanh nghiệp khác'),
    'factory': ('Điều kiện sản xuất', 'GMP', 'ISO', 'Hồ sơ FDA', 'Chứng nhận khác', SOP),
    'product': ('Hồ sơ công bố sản phẩm', 'Hồ sơ quảng cáo', 'Tài liệu sản phẩm khác'),
}
SHARING = {'restricted': 'Chỉ bộ phận quản lý', 'internal': 'Tra cứu nội bộ', 'external': 'Được gửi khách', 'customer': 'Chỉ gửi khách hàng chỉ định'}
REGULATORY = ('', 'Đang chuẩn bị', 'Đã nộp', 'Đã có kết quả')
PRODUCT_CLASSES = {'Thuốc': 'Thuốc', 'TPBVSK': 'Thực phẩm bảo vệ sức khỏe', 'TPBS': 'Thực phẩm bổ sung'}


def product_classification(value):
    """Recognize the old full names without rewriting historical revisions."""
    term = ' '.join(value.split()).casefold()
    return next((code for code, name in PRODUCT_CLASSES.items() if term in (code.casefold(), name.casefold())), '')


def library_file_limit(section, category):
    if section == 'company' and category in (SALES_COLLECTIONS['catalogue'], SALES_COLLECTIONS['profile']):
        return LARGE_FILE_LIMIT
    return MAX_FILE

@dataclass(frozen=True)
class Access:
    actor: str
    sections: frozenset
    all_customers: bool
    can_train: bool = False
    ra_records: bool = False
    own_skus: bool = False

def legal_access(user, allowed):
    teams = user_departments(user)
    manager = bool(re.match(r'^(truong phong|pho phong|giam doc)(?:$| )', job_title(user)))
    sections = set()
    if user[1] == 'admin' or is_ceo(user) or ('ra' in teams and 'ra' in allowed):
        sections.update(SECTIONS)
    if 'qa' in teams and ('qa' in allowed or 'quality-lots' in allowed):
        sections.add('factory')
    if 'finance-hr' in teams and ('finance' in allowed or 'hr' in allowed):
        sections.add('company')
    if sections or manager or 'sales' in teams:
        return Access(user[0], frozenset(sections), manager or 'product' in sections,
                      user[1] == 'admin' or ('qa' in teams and 'factory' in sections and manager),
                      'product' in sections and 'ra' in allowed,
                      'product' in sections and 'products' in allowed)
    return None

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
        CREATE TABLE IF NOT EXISTS legal_subjects (
            document INTEGER PRIMARY KEY REFERENCES legal_documents(id), section TEXT NOT NULL,
            product INTEGER REFERENCES opportunities(id)
        );
        CREATE TABLE IF NOT EXISTS legal_revision_details (
            revision INTEGER PRIMARY KEY REFERENCES legal_document_versions(id), sharing TEXT NOT NULL,
            holder TEXT, issuer TEXT, issued TEXT, site TEXT, scope TEXT, regulatory TEXT, video TEXT,
            recipient INTEGER REFERENCES customers(id), reference_number TEXT,
            revoked_by TEXT, revoked_at TEXT
        );
        CREATE TABLE IF NOT EXISTS legal_version_labels (
            revision INTEGER PRIMARY KEY REFERENCES legal_document_versions(id),
            title TEXT NOT NULL, category TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS legal_product_profiles (
            revision INTEGER PRIMARY KEY REFERENCES legal_document_versions(id),
            classification TEXT NOT NULL, dosage_form TEXT NOT NULL, packaging TEXT NOT NULL,
            uses TEXT NOT NULL, audience TEXT NOT NULL, ingredients TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS legal_product_link_events (
            id INTEGER PRIMARY KEY,
            revision INTEGER NOT NULL REFERENCES legal_document_versions(id),
            ra_record INTEGER REFERENCES work_records(id), sku INTEGER REFERENCES own_skus(id),
            linked INTEGER NOT NULL CHECK(linked IN (0,1)),
            actor TEXT NOT NULL REFERENCES users(username), reason TEXT NOT NULL,
            recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK((ra_record IS NULL) <> (sku IS NULL))
        );
        CREATE INDEX IF NOT EXISTS legal_link_version ON legal_product_link_events(revision,id);
        CREATE INDEX IF NOT EXISTS legal_link_record ON legal_product_link_events(ra_record,id);
        CREATE TABLE IF NOT EXISTS legal_drive_links (
            revision INTEGER PRIMARY KEY REFERENCES legal_document_versions(id), url TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS legal_extra_files (
            id INTEGER PRIMARY KEY, revision INTEGER NOT NULL REFERENCES legal_document_versions(id),
            filename TEXT NOT NULL, content BLOB NOT NULL, internal INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS legal_coverage (
            revision INTEGER NOT NULL REFERENCES legal_document_versions(id),
            product INTEGER NOT NULL REFERENCES opportunities(id), PRIMARY KEY(revision,product)
        );
        CREATE TABLE IF NOT EXISTS legal_expiry_reads (
            actor TEXT NOT NULL, revision INTEGER NOT NULL, threshold INTEGER NOT NULL,
            PRIMARY KEY(actor,revision,threshold)
        );
        CREATE TABLE IF NOT EXISTS legal_expiry_changes (
            id INTEGER PRIMARY KEY, revision INTEGER NOT NULL REFERENCES legal_document_versions(id),
            previous TEXT NOT NULL, replacement TEXT NOT NULL, actor TEXT NOT NULL,
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS legal_expiry_changes_revision ON legal_expiry_changes(revision,id);
        CREATE TABLE IF NOT EXISTS legal_title_changes (
            id INTEGER PRIMARY KEY, revision INTEGER NOT NULL REFERENCES legal_document_versions(id),
            previous TEXT NOT NULL, replacement TEXT NOT NULL, actor TEXT NOT NULL,
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sop_reviews (
            revision INTEGER PRIMARY KEY REFERENCES legal_document_versions(id),
            reviewer TEXT NOT NULL, reason TEXT NOT NULL, due TEXT NOT NULL,
            teams TEXT NOT NULL, reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS sop_readers (
            revision INTEGER NOT NULL REFERENCES sop_reviews(revision), actor TEXT NOT NULL,
            confirmed_at TEXT, PRIMARY KEY(revision,actor));
        CREATE INDEX IF NOT EXISTS sop_pending ON sop_readers(actor,confirmed_at);
        CREATE INDEX IF NOT EXISTS legal_title_changes_revision ON legal_title_changes(revision,id);
        CREATE INDEX IF NOT EXISTS legal_files_revision ON legal_extra_files(revision);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        sync_published_titles(db)


def sync_published_titles(db, document=None):
    """Repair stale master titles from issued labels, preserving every historical title."""
    changed = db.execute('''SELECT d.id, l.title
        FROM (SELECT document,max(id) AS latest FROM legal_document_versions
              WHERE approved_by IS NOT NULL AND (? IS NULL OR document=?) GROUP BY document) p
        JOIN legal_documents d ON d.id=p.document
        JOIN legal_version_labels l ON l.revision=p.latest
        LEFT JOIN legal_revision_details m ON m.revision=p.latest
        WHERE m.revoked_by IS NULL AND d.title<>l.title''', (document, document)).fetchall()
    for identity, title in changed:
        # Legacy revisions used the master title directly until the first reissue.
        db.execute('''INSERT INTO legal_version_labels(revision,title,category)
            SELECT v.id,d.title,d.category FROM legal_document_versions v
            JOIN legal_documents d ON d.id=v.document WHERE v.document=?
            ON CONFLICT(revision) DO NOTHING''', (identity,))
        db.execute('UPDATE legal_documents SET title=? WHERE id=?', (title, identity))

def today():
    return datetime.now(timezone(timedelta(hours=7))).date()

def status(row):
    if row['revoked_by']:
        return 'Đã thu hồi'
    if not row['approved_by']:
        return 'Chờ duyệt'
    if row['id'] != row['published']:
        return 'Đã thay thế'
    if row['expires'] and row['expires'] < today().isoformat():
        return 'Hết hiệu lực'
    if row['expires'] and row['expires'] <= (today() + timedelta(days=30)).isoformat():
        return 'Sắp hết hiệu lực'
    return 'Đang sử dụng'

def visible(db, access, document=None, *, shared=False):
    """The same access decision covers list, detail, downloads and reference pickers."""
    if not access:
        return []
    sql = """SELECT v.id,v.document,v.version,v.expires,v.note,v.filename,v.author,v.uploaded_at,
        v.approved_by,v.approved_at,coalesce(l.title,d.title) title,coalesce(l.category,d.category) category,coalesce(m.reference_number,d.reference) reference,coalesce(s.section,'company') section,
        s.product,o.product product_name,coalesce(o.customer_id,m.recipient) customer_id,c.name customer_name,c.owner,
        coalesce(m.sharing,'internal') sharing,m.recipient,m.holder,m.issuer,m.issued,m.site,m.scope,m.regulatory,
        p.classification,p.dosage_form,p.packaging,p.uses,p.audience,p.ingredients,
        m.video,coalesce(g.url,'') drive_url,m.revoked_by,m.revoked_at,(SELECT max(id) FROM legal_document_versions
        WHERE document=d.id AND approved_by IS NOT NULL) published
        FROM legal_document_versions v JOIN legal_documents d ON d.id=v.document
        LEFT JOIN legal_version_labels l ON l.revision=v.id
        LEFT JOIN legal_drive_links g ON g.revision=v.id
        LEFT JOIN legal_product_profiles p ON p.revision=v.id
        LEFT JOIN legal_subjects s ON s.document=d.id LEFT JOIN opportunities o ON o.id=s.product
        LEFT JOIN legal_revision_details m ON m.revision=v.id LEFT JOIN customers c ON c.id=coalesce(o.customer_id,m.recipient)"""
    args = ()
    if document is not None:
        sql += ' WHERE d.id=?'
        args = (document,)
    cur = db.execute(sql + ' ORDER BY d.title,d.id,v.version DESC', args)
    result = []
    columns = [col[0] for col in cur.description]
    for record in cur:
        row = dict(zip(columns, record))
        if row['classification']:
            row['classification'] = product_classification(row['classification']) or row['classification']
        if not shared and row['section'] in access.sections:
            result.append(row)
            continue
        if row['customer_id'] and not access.all_customers and row['owner'] != access.actor:
            continue
        if row['sharing'] == 'restricted' or (shared and row['sharing'] not in ('external','customer')):
            continue
        if status(row) in ('Đang sử dụng', 'Sắp hết hiệu lực'):
            result.append(row)
    return result

def products(db, access, *, for_coverage=False):
    return db.execute("""SELECT o.id,o.product,c.id,c.name FROM opportunities o
        JOIN customers c ON c.id=o.customer_id WHERE ? OR c.owner=? ORDER BY c.name,o.product,o.id""",
                      (access.all_customers or (for_coverage and 'factory' in access.sections), access.actor)).fetchall()

def iso_date(fields, key, label):
    value = fields.get(key, '')
    if not value:
        return ''
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError(f'{label} không hợp lệ.') from exc

YOUTUBE_HOSTS = ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be')
YOUTUBE_PLAYER = 'https://www.youtube-nocookie.com'


def youtube_embed_url(url):
    """Rebuild an individual player URL without forwarding arbitrary query parameters."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ''
    if parts.scheme != 'https' or parts.netloc.lower() not in YOUTUBE_HOSTS:
        return ''
    path = parts.path.strip('/')
    query = parse_qs(parts.query)
    if parts.netloc.lower() == 'youtu.be':
        video_id = path
    elif path == 'watch':
        video_id = query.get('v', [''])[0]
    else:
        route, _, video_id = path.partition('/')
        if route not in ('embed', 'shorts', 'live', 'v'):
            return ''
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
        return ''
    player = f'{YOUTUBE_PLAYER}/embed/{video_id}'
    stamp = query.get('start', query.get('t', ['']))[0]
    match = re.fullmatch(r'(?:(\d{1,3})h)?(?:(\d{1,4})m)?(?:(\d{1,6})s?)?', stamp)
    if match and stamp:
        hours, minutes, seconds = map(int, match.groups('0'))
        player += f'?start={hours * 3600 + minutes * 60 + seconds}'
    return player


def video_url(fields):
    url = field(fields, 'video', 1024)
    if url:
        parts = urlsplit(url)
        if (parts.scheme != 'https' or parts.netloc.lower() not in YOUTUBE_HOSTS
            or not parts.path.strip('/') or any(c.isspace() for c in url)):
            raise ValueError('Dán liên kết video HTTPS của YouTube hoặc youtu.be.')
    return url

def can_correct_metadata(row, latest_id):
    return not row['revoked_by'] and row['id'] in (latest_id, row['published'])


def correct_metadata(db, access, versions, fields):
    row = next((item for item in versions if str(item['id']) == fields.get('version')), None)
    if not row or not can_correct_metadata(row, versions[0]['id']):
        raise ValueError('Phiên bản đã thay đổi hoặc đã thu hồi. Mở lại hồ sơ để kiểm tra.')
    revision = row['id']
    if fields['action'] == 'correct_title':
        last_change = db.execute('SELECT coalesce(max(id),0) FROM legal_title_changes WHERE revision=?',
                                 (revision,)).fetchone()[0]
        if fields.get('last_change') != str(last_change):
            raise ValueError('Tên hồ sơ vừa được người khác sửa. Kiểm tra tên hiện tại trước khi lưu.')
        title = fields.get('title', '').strip()
        if not title or len(title) > 160 or len(title.splitlines()) != 1:
            raise ValueError('Tên hồ sơ cần có từ 1 đến 160 ký tự trên một dòng.')
        if title != row['title']:
            # The original document title is shared by older revisions without their own label.
            db.execute('''INSERT INTO legal_version_labels(revision,title,category) VALUES (?,?,?)
                          ON CONFLICT(revision) DO UPDATE SET title=excluded.title''',
                       (revision, title, row['category']))
            db.execute('INSERT INTO legal_title_changes(revision,previous,replacement,actor) VALUES (?,?,?,?)',
                       (revision, row['title'], title, access.actor))
            if row['approved_by']:
                sync_published_titles(db, row['document'])
        return
    last_change = db.execute('SELECT coalesce(max(id),0) FROM legal_expiry_changes WHERE revision=?',
                             (revision,)).fetchone()[0]
    if fields.get('last_change') != str(last_change):
        raise ValueError('Ngày hết hiệu lực vừa được người khác sửa. Kiểm tra ngày hiện tại trước khi lưu.')
    expires = iso_date(fields, 'expires', 'Ngày hết hiệu lực')
    if expires and row['issued'] and expires < row['issued']:
        raise ValueError('Ngày hết hiệu lực phải từ ngày cấp trở đi.')
    if expires != row['expires']:
        db.execute('UPDATE legal_document_versions SET expires=? WHERE id=?', (expires, revision))
        db.execute('INSERT INTO legal_expiry_changes(revision,previous,replacement,actor) VALUES (?,?,?,?)',
                   (revision, row['expires'], expires, access.actor))
        db.execute('DELETE FROM legal_expiry_reads WHERE revision=?', (revision,))


def is_declaration(row):
    return row['section'] == 'product' and (bool(row['classification']) or
            (bool(row['product']) and row['category'] == CATEGORIES['product'][0]))


def product_link_events(db, document, access, row):
    """Follow the product identity across revisions, retaining the exact version used for each decision."""
    if 'product' not in access.sections or not is_declaration(row):
        return []
    return db.execute("""SELECT e.id,e.ra_record,e.sku,e.linked,e.actor,e.reason,
                               datetime(e.recorded_at,'+7 hours'),v.version
                         FROM legal_product_link_events e JOIN legal_document_versions v ON v.id=e.revision
                         WHERE v.document=? AND ((? AND e.ra_record IS NOT NULL) OR (? AND e.sku IS NOT NULL))
                         ORDER BY e.id DESC""",
                      (document, access.ra_records, access.own_skus and bool(row['classification']))).fetchall()


def change_product_link(db, access, current, fields):
    if not is_declaration(current):
        raise PermissionError
    kind, _, raw = fields.get('target', '').partition(':')
    if not re.fullmatch(ID, raw) or kind not in ('ra','sku'):
        raise ValueError('Chọn đúng mã hồ sơ RA hoặc sản phẩm Life Gift.')
    if kind == 'ra':
        if not access.ra_records:
            raise PermissionError
        exists = db.execute("SELECT status FROM work_records WHERE id=? AND module='ra' AND kind='live'",
                            (raw,)).fetchone()
        key = (int(raw), None)
    else:
        if not access.own_skus or not current['classification']:
            raise PermissionError
        exists = db.execute('SELECT sku FROM own_skus WHERE id=?', (raw,)).fetchone()
        key = (None, int(raw))
    linking = fields['action'] == 'link_product'
    if not exists or (linking and kind == 'ra' and exists[0] == 'Đã hủy'):
        raise ValueError('Hồ sơ cần liên kết không còn phù hợp. Mở lại danh sách để chọn.')
    if linking and current['revoked_by']:
        raise ValueError('Không tạo liên kết trên hồ sơ đã thu hồi.')
    events = product_link_events(db, current['document'], access, current)
    prior = next((event for event in events if event[1:3] == key), None)
    if (fields.get('version') != str(current['id']) or
            fields.get('last_link') != str(events[0][0] if events else 0) or
            bool(prior and prior[3]) == linking):
        raise ValueError('Hồ sơ hoặc liên kết đã thay đổi. Kiểm tra lại trước khi lưu.')
    reason = fields.get('reason','').strip()
    if len(reason) > 400 or (not linking and not reason):
        raise ValueError('Nhập lý do gỡ liên kết, tối đa 400 ký tự.')
    db.execute("""INSERT INTO legal_product_link_events(revision,ra_record,sku,linked,actor,reason)
                  VALUES(?,?,?,?,?,?)""", (current['id'], *key, int(linking), access.actor, reason))


def save_legal_document(db, access, identity, fields, attachment):
    action = fields.get('action')
    with db:
        db.execute('BEGIN IMMEDIATE')
        current = None
        if identity is not None:
            versions = visible(db, access, identity)
            current = versions[0] if versions else None
            if not current:
                raise LookupError
        section = current['section'] if current else fields.get('section', 'company')
        if section not in access.sections:
            raise PermissionError
        if action in ('link_product','unlink_product') and current:
            change_product_link(db, access, current, fields)
            return identity
        if action == 'sop_review' and current:
            import sop_training
            sop_training.review(db, access, versions, fields)
            return identity
        if action in ('correct_expiry', 'correct_title') and current:
            correct_metadata(db, access, versions, fields)
            return identity
        if action in ('approve', 'revoke') and current:
            key = fields.get('version', '')
            if action == 'approve' and str(current['id']) == key and not current['approved_by']:
                db.execute('UPDATE legal_document_versions SET approved_by=?,approved_at=CURRENT_TIMESTAMP WHERE id=?',
                           (access.actor, key))
                sync_published_titles(db, identity)
                return identity
            if action == 'revoke' and str(current['published']) == key:
                db.execute("""INSERT OR IGNORE INTO legal_revision_details(revision,sharing)
                              VALUES (?,'internal')""", (key,))
                if db.execute("""UPDATE legal_revision_details SET revoked_by=?,revoked_at=CURRENT_TIMESTAMP
                    WHERE revision=? AND revoked_by IS NULL""", (access.actor, key)).rowcount:
                    return identity
            raise ValueError('Phiên bản đã thay đổi. Mở lại hồ sơ trước khi thực hiện.')
        correcting = action == 'revise'
        if correcting and (not current or not current['revoked_by'] or fields.get('base') != str(current['id'])):
            raise ValueError('Hồ sơ đã thay đổi. Mở lại hồ sơ để sửa phiên bản mới nhất.')
        if not correcting and action != 'upload':
            raise ValueError('Thao tác hồ sơ không hợp lệ.')
        if current and fields.get('base') and fields['base'] != str(current['id']):
            raise ValueError('Đã có phiên bản mới. Mở lại hồ sơ để cập nhật.')
        profile = fields.get('company_product') == '1'
        if current and profile != bool(current['classification']):
            raise ValueError('Vui lòng dùng đúng biểu mẫu của hồ sơ hiện tại.')
        if profile:
            if section != 'product' or fields.get('product') or fields.get('sharing') == 'customer':
                raise ValueError('Hồ sơ Life Gift không gắn với khách hàng CRM.')
            if current and fields.get('base') != str(current['id']):
                raise ValueError('Mở phiên bản mới nhất trước khi cập nhật sản phẩm.')
            classification = product_classification(fields.get('classification', ''))
            if not classification:
                raise ValueError('Vui lòng chọn phân loại Thuốc, TPBVSK hoặc TPBS.')
            if not fields.get('title', '').strip():
                raise ValueError('Vui lòng nhập tên sản phẩm.')
            fields = {'sharing': 'restricted', **fields, 'category': CATEGORIES['product'][0], 'classification': classification}
            profile_data = tuple(field(fields, name, limit) for name, limit in (
                ('classification', 120), ('dosage_form', 120), ('packaging', 300),
                ('uses', 2000), ('audience', 500), ('ingredients', 1500)))
        # New versions inherit the stored category unless correcting a revoked document.
        category = current['category'] if current and not correcting else field(fields,'category',80,required=True)
        limit = library_file_limit(section,category)
        copies = attachment.get('copies') if isinstance(attachment,dict) else attachment
        originals = attachment.get('originals') if isinstance(attachment,dict) else []
        files = [item for item in validated_attachments(copies, extensions=LIBRARY_EXTENSIONS, max_size=limit) if item[0]]
        private = [item for item in validated_attachments(originals, extensions=LIBRARY_EXTENSIONS, max_size=limit) if item[0]]
        reuse = (current and fields.get('keep_files') == '1') if profile else correcting
        if reuse:
            if not files:
                files = db.execute("SELECT filename,content FROM legal_document_versions WHERE id=? AND filename<>''",
                                   (current['id'],)).fetchall()
                files.extend(db.execute('SELECT filename,content FROM legal_extra_files WHERE revision=? AND internal=0 ORDER BY id',
                                        (current['id'],)))
            if not private:
                private = db.execute('SELECT filename,content FROM legal_extra_files WHERE revision=? AND internal=1 ORDER BY id',
                                     (current['id'],)).fetchall()
            files = [attachment_store.resolve(db, pair) for pair in files]
            private = [attachment_store.resolve(db, pair) for pair in private]
        if len(files) + len(private) > MAX_ATTACHMENTS:
            raise ValueError(f'Mỗi phiên bản được lưu tối đa {MAX_ATTACHMENTS} tệp, gồm cả bản gốc nội bộ.')
        if reuse and any(len(data)>limit for _,data in files+private):
            raise ValueError(f'Loại hồ sơ mới chỉ cho phép {limit // 1024**2} MB mỗi tệp. Hãy thay tệp cũ vượt giới hạn.')
        if sum(len(data) for _,data in files+private) > LIBRARY_BATCH_LIMIT:
            raise ValueError(f'Tổng dung lượng tối đa {LIBRARY_BATCH_LIMIT // 1024**2} MB, gồm cả bản gốc nội bộ.')
        video = video_url(fields)
        drive = field(fields, 'drive_url', 1024)
        if drive and not drive_link(drive):
            raise ValueError('Dán liên kết HTTPS của tệp hoặc thư mục Google Drive, hoặc bài Google Slides.')
        if profile and fields['sharing'] == 'external' and not (files or drive):
            raise ValueError('Cần tệp công bố hoặc liên kết Drive trước khi cho phép gửi khách.')
        if not profile and not files and not video and not drive and not (private and fields.get('sharing')=='restricted'):
            raise ValueError('Chọn tệp hoặc dán liên kết Google Drive, Google Slides hay YouTube.')
        issued = iso_date(fields, 'issued', 'Ngày công bố' if profile else 'Ngày cấp')
        expires = iso_date(fields, 'expires', 'Ngày hết hiệu lực')
        if expires and issued and expires < issued:
            if profile:
                raise ValueError('Ngày hết hiệu lực phải từ ngày công bố trở đi.')
            raise ValueError('Ngày hết hiệu lực phải từ ngày cấp trở đi.')
        sharing = fields.get('sharing', 'internal')
        if category == SOP and (section != 'factory' or sharing not in ('restricted', 'internal')):
            raise ValueError('SOP chỉ lưu nội bộ. Chọn phạm vi quản lý hoặc Tra cứu nội bộ.')
        if sharing not in SHARING or fields.get('regulatory','') not in REGULATORY:
            raise ValueError('Kiểm tra phạm vi chia sẻ và tình trạng hồ sơ.')
        if identity is None:
            if 'section' in fields and category not in CATEGORIES[section]:
                raise ValueError('Chọn loại hồ sơ đúng nhóm đã chọn.')
            product = None
            if section == 'product' and not profile:
                product = fields.get('product')
                if not db.execute('SELECT 1 FROM opportunities WHERE id=?',(product,)).fetchone():
                    raise ValueError('Chọn sản phẩm và khách hàng từ CRM.')
            identity = db.execute('INSERT INTO legal_documents(title,category,reference) VALUES (?,?,?)', (
                field(fields,'title',160,required=True), category, field(fields,'reference',80))).lastrowid
            db.execute('INSERT INTO legal_subjects VALUES (?,?,?)',(identity,section,product))
        recipient = None
        if sharing == 'customer':
            if section == 'product':
                recipient = db.execute("""SELECT o.customer_id FROM opportunities o JOIN legal_subjects s
                    ON o.id=s.product WHERE s.document=?""",(identity,)).fetchone()[0]
            else:
                recipient = fields.get('recipient')
                if not db.execute('SELECT 1 FROM customers WHERE id=?',(recipient,)).fetchone():
                    raise ValueError('Chọn khách hàng được phép nhận bản này.')
        name, content = files[0] if files else ('', b'')
        revision = db.execute("""INSERT INTO legal_document_versions(document,version,expires,note,filename,content,author)
            SELECT ?,coalesce(max(version),0)+1,?,?,?,?,? FROM legal_document_versions WHERE document=?""",
            (identity, expires, field(fields,'note',1000), name, attachment_store.put(db, content), access.actor, identity)).lastrowid
        if profile:
            db.execute("""INSERT INTO legal_product_profiles
                          (revision,classification,dosage_form,packaging,uses,audience,ingredients)
                          VALUES (?,?,?,?,?,?,?)""", (revision, *profile_data))
        if drive:
            db.execute('INSERT INTO legal_drive_links(revision,url) VALUES (?,?)', (revision, drive))
        db.execute("""INSERT INTO legal_revision_details
            (revision,sharing,holder,issuer,issued,site,scope,regulatory,video,recipient,reference_number) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (revision, sharing,field(fields,'holder',200),field(fields,'issuer',200),issued,
             field(fields,'site',300),field(fields,'scope',500),fields.get('regulatory',''),video,recipient,field(fields,'reference',80) if 'reference' in fields else (current['reference'] if current else '')))
        if current:
            title = current['title']
            if correcting or profile:
                title = field(fields,'title',160,required=True)
                if category != current['category'] and category not in CATEGORIES[section]:
                    raise ValueError('Chọn loại hồ sơ đúng nhóm đã chọn.')
            db.execute('INSERT INTO legal_version_labels(revision,title,category) VALUES (?,?,?)',
                       (revision,title,category))
        db.executemany('INSERT INTO legal_extra_files(revision,filename,content) VALUES (?,?,?)',
                       [(revision,n,attachment_store.put(db, c)) for n,c in files[1:]])
        db.executemany('INSERT INTO legal_extra_files(revision,filename,content,internal) VALUES (?,?,?,1)',
                       [(revision,n,attachment_store.put(db, c)) for n,c in private])
        if section == 'factory':
            covered = set(filter(None,fields.get('coverage','').split(',')))
            for pid in covered:
                if not re.fullmatch(ID,pid) or not db.execute('SELECT 1 FROM opportunities WHERE id=?',(pid,)).fetchone():
                    raise ValueError('Sản phẩm áp dụng phải lấy từ CRM.')
                db.execute('INSERT INTO legal_coverage VALUES (?,?)',(revision,pid))
    return identity

def legal_file(db, identity, version, access, extra=None):
    row = next((r for r in visible(db,access,identity) if str(r['id'])==str(version)),None)
    if not row:
        return None
    if extra:
        file = db.execute('SELECT filename,content FROM legal_extra_files WHERE revision=? AND id=? AND (internal=0 OR ?)',
                          (version,extra,row['section'] in access.sections)).fetchone()
        return attachment_store.resolve(db, file)
    file = db.execute("SELECT filename,content FROM legal_document_versions WHERE id=? AND filename<>''",
                      (version,)).fetchone()
    return attachment_store.resolve(db, file)

def bundle(db, access, selections, customer, product=''):
    if not access:
        raise PermissionError
    if not selections or len(selections)>40:
        raise ValueError('Chọn từ 1 đến 40 hồ sơ được gửi khách.')
    rows = {str(r['id']):r for r in visible(db,access,shared=True)}
    if customer and not db.execute('SELECT 1 FROM customers WHERE id=? AND (? OR owner=?)',
                                   (customer,access.all_customers,access.actor)).fetchone():
        raise ValueError('Chọn khách hàng được phân công.')
    if product and not db.execute('SELECT 1 FROM opportunities WHERE customer_id=? AND id=?',(customer,product)).fetchone():
        raise ValueError('Sản phẩm phải thuộc khách hàng đã chọn.')
    selected = []
    for key in dict.fromkeys(selections):
        row = rows.get(key)
        if not row or (row['customer_id'] and str(row['customer_id']) != customer):
            raise ValueError('Chọn đúng khách hàng và phiên bản còn hiệu lực.')
        if product and not applies(db,row,product):
            raise ValueError('Hồ sơ chưa được liên kết với sản phẩm đã chọn.')
        selected.append(row)
    output = BytesIO()
    payload_size = 0
    with ZipFile(output,'w') as archive:
        for row in selected:
            prefix = f"HS-{row['document']}/v{row['version']}/"
            for index,(name,data) in enumerate(db.execute("""SELECT filename,content FROM legal_document_versions
                    WHERE id=? AND filename<>'' UNION ALL SELECT filename,content FROM legal_extra_files WHERE revision=? AND internal=0""",
                    (row['id'],row['id']))):
                data = attachment_store.load(db, data)
                payload_size += len(data)
                if payload_size > LIBRARY_BATCH_LIMIT:
                    raise ValueError('Bộ hồ sơ vượt 150 MB. Hãy chọn ít tài liệu hơn.')
                archive.writestr(prefix+f'{index+1}-'+PurePath(name.replace(chr(92),'/')).name,data)
            if row['video']:
                archive.writestr(prefix+'Video.txt',row['video'])
            if row['drive_url']:
                archive.writestr(prefix+'Google-Drive.txt',row['drive_url'])
    return output.getvalue()

def applies(db,row,product):
    if row['section']=='company':
        return True
    if row['section']=='product':
        return str(row['product'])==str(product)
    return bool(db.execute('SELECT 1 FROM legal_coverage WHERE revision=? AND product=?',(row['id'],product)).fetchone())

def expiry_notices(db,access):
    if not access or not access.sections:
        return []
    return db.execute("""SELECT v.id,d.id,coalesce(l.title,d.title),v.expires,
        CASE WHEN v.expires<=date('now','+7 hours','+7 days') THEN 7 ELSE 30 END threshold
        FROM legal_document_versions v JOIN legal_documents d ON d.id=v.document
        LEFT JOIN legal_subjects s ON s.document=d.id LEFT JOIN legal_revision_details m ON m.revision=v.id
        LEFT JOIN legal_version_labels l ON l.revision=v.id
        WHERE v.author=? AND v.approved_by IS NOT NULL AND m.revoked_by IS NULL
        AND v.expires BETWEEN date('now','+7 hours') AND date('now','+7 hours','+30 days')
        AND v.id=(SELECT max(id) FROM legal_document_versions WHERE document=d.id AND approved_by IS NOT NULL)
        AND NOT EXISTS(SELECT 1 FROM legal_expiry_reads WHERE actor=? AND revision=v.id AND threshold=
        CASE WHEN v.expires<=date('now','+7 hours','+7 days') THEN 7 ELSE 30 END)
        AND coalesce(s.section,'company') IN (""" + ','.join('?' for _ in access.sections) +
        ') ORDER BY v.expires,v.id',(access.actor,access.actor,*access.sections)).fetchall()

def read_expiry(db,access,document=None):
    db.executemany('INSERT OR IGNORE INTO legal_expiry_reads VALUES (?,?,?)',
        [(access.actor,revision,threshold) for revision,doc,_,_,threshold in expiry_notices(db,access)
         if document is None or str(doc)==str(document)])
