"""One read assignment per person and approved SOP revision."""
from html import escape

from auth import DEPARTMENTS, user_departments
from legal_documents import LEGAL_URL, SOP, iso_date, status, today
from records import field

ACK = '/notifications/sop'


def review(db, access, versions, fields):
    if not access.can_train:
        raise PermissionError
    row = next((r for r in versions if str(r['id']) == fields.get('version')), None)
    if not row or row['section'] != 'factory' or row['category'] != SOP or status(row) not in ('Đang sử dụng', 'Sắp hết hiệu lực'):
        raise ValueError('Chỉ đánh giá SOP đang có hiệu lực.')
    decision = fields.get('impact')
    reason = field(fields, 'reason', 500, required=True)
    if decision not in ('read', 'skip'):
        raise ValueError('Chọn hình thức cập nhật SOP.')
    teams, readers, due = [], [], ''
    if decision == 'read':
        if row['sharing'] != 'internal' or not row['filename']:
            raise ValueError('Cần bản SOP đính kèm đã duyệt ở chế độ Tra cứu nội bộ để giao đọc.')
        due = iso_date(fields, 'due', 'Hạn đọc')
        if not due or due < today().isoformat() or (row['expires'] and due > row['expires']):
            raise ValueError('Chọn hạn đọc từ hôm nay đến ngày hết hiệu lực.')
        teams = [team for team in DEPARTMENTS if fields.get('team_' + team) == '1']
        readers = [u[0] for u in db.execute(
            'SELECT username,role,modules,full_name,department,position FROM users WHERE active=1')
            if set(teams).intersection(user_departments(u))]
        if not readers:
            raise ValueError('Chọn phòng ban có nhân viên đang hoạt động.')
    if not db.execute("""INSERT OR IGNORE INTO sop_reviews(revision,reviewer,reason,due,teams)
                         VALUES (?,?,?,?,?)""", (row['id'], access.actor, reason, due, ','.join(teams))).rowcount:
        raise ValueError('Phiên bản này đã được đánh giá. Mở lại để xem kết quả.')
    db.executemany('INSERT INTO sop_readers(revision,actor) VALUES (?,?)', [(row['id'], a) for a in readers])


def awaiting_review(db, access):
    if not access or not access.can_train:
        return []
    return db.execute("""SELECT v.document,v.id,coalesce(l.title,d.title),v.version
        FROM legal_document_versions v JOIN legal_documents d ON d.id=v.document
        JOIN legal_subjects s ON s.document=d.id JOIN legal_revision_details m ON m.revision=v.id
        LEFT JOIN legal_version_labels l ON l.revision=v.id
        WHERE s.section='factory' AND coalesce(l.category,d.category)=? AND m.revoked_by IS NULL
        AND NOT EXISTS(SELECT 1 FROM sop_reviews WHERE revision=v.id)
        AND (v.expires='' OR v.expires>=?) AND v.id=(SELECT max(id) FROM legal_document_versions
        WHERE document=v.document AND approved_by IS NOT NULL)""", (SOP, today().isoformat())).fetchall()


def assigned(db, actor, *, pending=True, document=None):
    sql = """SELECT v.document,v.id,coalesce(l.title,d.title),v.version,r.due
        FROM sop_readers a JOIN sop_reviews r ON r.revision=a.revision
        JOIN legal_document_versions v ON v.id=a.revision JOIN legal_documents d ON d.id=v.document
        JOIN legal_revision_details m ON m.revision=v.id LEFT JOIN legal_version_labels l ON l.revision=v.id
        WHERE a.actor=? AND m.sharing='internal' AND m.revoked_by IS NULL AND v.approved_by IS NOT NULL
        AND (v.expires='' OR v.expires>=?) AND v.id=(SELECT max(id) FROM legal_document_versions
        WHERE document=v.document AND approved_by IS NOT NULL)"""
    args = [actor, today().isoformat()]
    if pending:
        sql += ' AND a.confirmed_at IS NULL'
    if document is not None:
        sql += ' AND v.document=?'
        args.append(document)
    return db.execute(sql + ' ORDER BY r.due,v.id', args).fetchall()


def confirm(db, actor, fields):
    with db:
        db.execute('BEGIN IMMEDIATE')
        for doc, revision, *_ in assigned(db, actor):
            if str(revision) == fields.get('version') and fields.get('read') == '1':
                db.execute('UPDATE sop_readers SET confirmed_at=CURRENT_TIMESTAMP WHERE revision=? AND actor=?',
                           (revision, actor))
                return doc
        raise PermissionError


def inbox(db, actor):
    items = ''.join(f'<li><a href="{LEGAL_URL}/{doc}#phien-ban-{key}">{escape(title)} · V{version}</a>'
                    f' · Hạn {due}</li>' for doc, key, title, version, due in assigned(db, actor))
    return f'<section class="panel"><h2>SOP cần đọc và xác nhận</h2><ul>{items}</ul></section>' if items else ''


def panel(db, access, row, csrf):
    if row['category'] != SOP or row['section'] != 'factory' or not row['approved_by']:
        return ''
    key = row['id']
    active = status(row) in ('Đang sử dụng', 'Sắp hết hiệu lực')
    token = f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="version" value="{key}">'
    body = ''
    reader = db.execute('SELECT confirmed_at FROM sop_readers WHERE revision=? AND actor=?', (key, access.actor)).fetchone()
    if reader and active:
        body = (f'<p>Đã xác nhận đọc lúc {reader[0]} UTC</p>' if reader[0] else
                f'<form method="post" action="{ACK}">{token}<label class="quote-check">'
                '<input type="checkbox" name="read" value="1" required>Tôi đã đọc bản SOP đính kèm của phiên bản này.</label>'
                '<button>Xác nhận đã đọc</button></form>')
    if not access.can_train:
        return body
    result = db.execute('SELECT reviewer,reason,due,teams,reviewed_at FROM sop_reviews WHERE revision=?', (key,)).fetchone()
    if result:
        actor, reason, due, teams, stamp = result
        body += f'<p>QA · {escape(actor)} · {stamp} UTC · {escape(reason)}</p>'
        if not teams:
            return body + '<p>Không yêu cầu đọc lại.</p>'
        readers = db.execute("""SELECT coalesce(nullif(u.full_name,''),a.actor),a.confirmed_at FROM sop_readers a
                LEFT JOIN users u ON u.username=a.actor WHERE a.revision=? ORDER BY a.confirmed_at,1""", (key,)).fetchall()
        done = sum(bool(t) for _, t in readers)
        names = ', '.join(DEPARTMENTS.get(k,k) for k in teams.split(','))
        details = ''.join(f'<li>{escape(name)} · {stamp + " UTC" if stamp else "Chưa xác nhận"}</li>' for name, stamp in readers)
        return body + (f'<details><summary>Đã xác nhận {done}/{len(readers)} · Hạn {due}</summary>'
                       f'<p>{escape(names)}</p><ul>{details}</ul></details>')
    if not active:
        return body
    teams = ''.join(f'<label class="quote-check"><input type="checkbox" name="team_{k}" value="1">{v}</label>'
                    for k, v in DEPARTMENTS.items())
    return body + f"""<details class="action-panel sop-review"><summary>QA · Đánh giá nhu cầu đào tạo</summary>
    <form method="post">{token}<label>Hình thức<select name="impact" required><option value="">Chọn cách xử lý</option>
    <option value="read">Giao đọc và xác nhận</option><option value="skip">Không cần đọc lại</option></select></label>
    <label>Lý do và nội dung thay đổi<textarea name="reason" maxlength="500" required></textarea></label>
    <fieldset><legend>Khi giao đọc · Chọn phòng ban</legend><div class="profile-fields">{teams}</div>
    <label>Hạn đọc<input type="date" name="due"></label></fieldset>
    <p class="subtle">Giao cho nhân viên đang hoạt động tại thời điểm lưu. Xác nhận đọc được lưu riêng từng phiên bản.
    Nếu cần đánh giá năng lực, hãy lên lịch trong Đào tạo.</p>
    <button name="action" value="sop_review">Lưu đánh giá phiên bản</button></form></details>"""
