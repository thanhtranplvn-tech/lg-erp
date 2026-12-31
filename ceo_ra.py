"""Internal cross-references between RA work and the product declaration register."""
from collections import defaultdict
from datetime import date, timedelta
from html import escape

from auth import is_ceo
from legal_documents import LEGAL_URL, is_declaration, legal_access, visible
from records import research_people


# Relationships apply to a document, independent of later version uploads.
# Explicit removals win over earlier decisions for the same pair.
ACTIVE_LINKS = """
    WITH decisions AS (
        SELECT v.document,e.ra_record,max(e.id) last_event
        FROM legal_product_link_events e JOIN legal_document_versions v ON v.id=e.revision
        JOIN work_records r ON r.id=e.ra_record AND r.module='ra' AND r.kind='live'
        WHERE e.ra_record IS NOT NULL AND (:record IS NULL OR e.ra_record=:record)
        GROUP BY v.document,e.ra_record
    )
    SELECT d.document,d.ra_record FROM decisions d
    JOIN legal_product_link_events e ON e.id=d.last_event AND e.linked=1
    ORDER BY d.document,d.ra_record
"""


def record_links(db, identity, user, allowed):
    access = legal_access(user, allowed)
    if not access or not access.ra_records:
        return ''
    docs = []
    for document, _ in db.execute(ACTIVE_LINKS, dict(record=identity)):
        versions = visible(db, access, document)
        if versions and is_declaration(versions[0]):
            title = escape(versions[0]['title'])
            docs.append(f'<li><a href="{LEGAL_URL}/{document}">{title} · HS #{document}</a></li>')
    listing = ('<ul>' + ''.join(docs) + '</ul>') if docs else '<p>Chưa có liên kết.</p>'
    return (f'<h3>Hồ sơ công bố liên quan</h3>{listing}'
            f'<a href="{LEGAL_URL}?section=product">Mở hồ sơ sản phẩm để quản lý liên kết</a>')


def work(db):
    active = research_people(db, 'ra')
    for identity, code, title, owner, due, status, updated in db.execute("""
        SELECT r.id,r.code,r.title,r.owner,r.due_date,r.status,
               (SELECT date(max(created_at),'+7 hours') FROM work_updates WHERE record_id=r.id)
        FROM work_records r WHERE r.module='ra' AND r.kind='live' AND r.status<>'Đã hủy'
        ORDER BY r.id"""):
        yield identity, dict(title=f'{code or f"HS-{identity:04d}"} · {title}',
                             owner=active.get(owner, ''), due=due or '', updated=updated or '', status=status)


def work_row(identity, source, linked, current):
    pending = source['status'] != 'Hoàn thành'
    missing = []
    if not linked:
        missing.append('liên kết công bố')
    if not source['updated']:
        missing.append('mốc cập nhật')
    if pending and not source['owner']:
        missing.append('người phụ trách đang hoạt động')
    if pending and not source['due']:
        missing.append('hạn xử lý')
    overdue = pending and source['due'] and source['due'] < current
    detail = [source['status'], f'{len(linked)} công bố liên kết']
    if missing:
        detail.append('Thiếu ' + ', '.join(missing))
    return dict(title=source['title'], detail=' · '.join(detail), href=f'/records/ra/{identity}',
                owner=source['owner'], due=source['due'], updated=source['updated'],
                links=[(f'Hồ sơ công bố #{doc}', f'{LEGAL_URL}/{doc}') for doc in linked[:2]],
                severity=1 if overdue else 3 if missing else 4,
                label='RA quá hạn' if overdue else 'RA thiếu dữ liệu' if missing else 'Hồ sơ RA'), not missing


def declarations(db, access):
    documents = defaultdict(list)
    for row in visible(db, access):
        if row['section'] == 'product':
            documents[row['document']].append(row)
    return {key: versions for key, versions in documents.items() if is_declaration(versions[0])}


def latest_activity(db):
    return dict(db.execute("""
        WITH events AS (
            SELECT id,uploaded_at stamp FROM legal_document_versions
            UNION ALL SELECT id,approved_at FROM legal_document_versions
            UNION ALL SELECT revision,revoked_at FROM legal_revision_details
            UNION ALL SELECT revision,changed_at FROM legal_expiry_changes
            UNION ALL SELECT revision,changed_at FROM legal_title_changes
        )
        SELECT v.document,max(date(e.stamp,'+7 hours')) FROM events e
        JOIN legal_document_versions v ON v.id=e.id
        JOIN legal_subjects s ON s.document=v.document AND s.section='product'
        GROUP BY v.document"""))


def product_row(versions, linked, updated, current, soon, extra):
    newest = versions[0]
    # Drafts must never mask the expiry or withdrawal of the current published revision.
    row = next((v for v in versions if v['id'] == newest['published']), newest)
    document = row['document']
    missing = []
    if not row['reference'].strip():
        missing.append('số công bố')
    if not row['issued']:
        missing.append('ngày công bố')
    if not (row['filename'] or row['drive_url'] or row['id'] in extra):
        missing.append('tệp hoặc liên kết tài liệu')
    if linked is not None and not linked:
        missing.append('liên kết RA')
    expiry = row['expires']
    detail = [f'Phiên bản {row["version"]}', row['regulatory'] or 'Chưa ghi tiến trình công bố']
    if not expiry:
        detail.append('Chưa ghi hạn hiệu lực')
    if linked is not None:
        detail.append(f'{len(linked)} hồ sơ RA')
    if missing:
        detail.append('Thiếu ' + ', '.join(missing))
    if newest['id'] != row['id']:
        detail.append(f'V{newest["version"]} chờ duyệt')
    if row['revoked_by']:
        severity, label = 1, 'Công bố đã thu hồi trên ERP'
    elif not row['approved_by']:
        severity, label = 2, 'Chờ duyệt ERP'
    elif expiry and expiry < current:
        severity, label = 1, 'Công bố hết hiệu lực'
    elif expiry and expiry <= soon:
        severity, label = 2, 'Công bố sắp hết hạn'
    elif missing:
        severity, label = 3, 'Công bố thiếu dữ liệu'
    elif newest['id'] != row['id']:
        severity, label = 2, 'Có phiên bản chờ duyệt'
    else:
        severity, label = 4, 'Hồ sơ sản phẩm'
    title = row['title'] + (' · ' + row['customer_name'] if row['customer_name'] else '')
    return dict(title=title, detail=' · '.join(detail), href=f'{LEGAL_URL}/{document}',
                links=[(f'Phiếu RA #{record}', f'/records/ra/{record}') for record in (linked or [])[:2]],
                owner='', due=expiry, updated=updated or '', severity=severity, label=label), not missing


def snapshot(db, user, allowed, current):
    """Return coverage of records, never a count of unique SKUs or certification of legal validity."""
    access = legal_access(user, allowed)
    if not is_ceo(user) or not access or 'product' not in access.sections:
        return None
    docs = declarations(db, access)
    records = dict(work(db)) if access.ra_records else {}
    by_doc, by_record = defaultdict(list), defaultdict(list)
    if docs and records:
        for document, record in db.execute(ACTIVE_LINKS, dict(record=None)):
            if document in docs and record in records:
                by_doc[document].append(record)
                by_record[record].append(document)
    pairs = [work_row(k, r, by_record[k], current) for k, r in records.items()]
    if docs:
        soon = (date.fromisoformat(current) + timedelta(days=30)).isoformat()
        stamps = latest_activity(db)
        extra = {r[0] for r in db.execute('SELECT DISTINCT revision FROM legal_extra_files')}
        pairs.extend(product_row(versions, by_doc[k] if access.ra_records else None, stamps.get(k), current,
                                 soon, extra) for k, versions in docs.items())
    rows = [dict(row, complete=complete) for row, complete in pairs]
    coverage = (' và liên kết RA. Phiếu RA cần báo cáo, liên kết công bố và nếu đang mở cần phụ trách, hạn xử lý.'
                if access.ra_records else '. Không tính phiếu hoặc liên kết RA ngoài quyền xem.')
    definition = (f'{len(docs)} hồ sơ công bố' + (f' và {len(records)} phiếu RA thật chưa hủy' if access.ra_records else '')
                  + '. Mỗi đầu hồ sơ tính một lần. Công bố cần số, ngày, tệp hoặc liên kết tài liệu' + coverage
                  + ' Cập nhật tính theo lần ghi báo cáo RA hoặc đổi hồ sơ thư viện. Cảnh báo trước hết hạn 30 ngày.')
    return dict(total=len(rows), covered=sum(complete for _,complete in pairs),
                latest=max((r['updated'] for r in rows), default=''), definition=definition,
                source='Hồ sơ sản phẩm và phiếu RA' if access.ra_records else 'Hồ sơ sản phẩm',
                sources=[('Hồ sơ sản phẩm','/records/legal-documents?section=product')] +
                        ([('Tiến trình RA','/module/ra')] if access.ra_records else []),
                rows=sorted(rows, key=lambda r: (r['severity'], r['due'] or '9999', r['title'])))
