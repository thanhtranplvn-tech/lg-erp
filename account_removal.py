"""Admin review and permanent removal of unused member logins."""
import hashlib
import json
import sqlite3
from html import escape
from urllib.parse import urlencode

from auth import DEPARTMENTS
from crm import search_text

URL = '/account/approve/delete'
DIRECTORY = '/account/approve'
# Technical data without work history. Login sessions are keyed by numeric id.
PERSONAL = {'account_avatars', 'profile_covers', 'work_desk_pins', 'work_desk_preferences', 'daily_brief_views',
            'workplace_review_weeks'}
# Older workflows also store usernames without a foreign key.
NAMES = set("""actor username recipient owner requester reviewer author approver signer
    sales organizer created_by approved_by revoked_by received_by qa_by qc_by finalized_by
    handled_by void_by removed_by next_owner previous_owner preparer result_recipient
    assignee assigned_by creator applicant trainer sampler tester closed_by support""".split())


def same_name(name):
    return ' '.join(search_text(name).split())


def delete_link(username):
    return (f'<a class="member-delete-link" href="{URL}?{urlencode({"username": username})}" '
            f'aria-label="Xóa tài khoản {escape(username)}">Xóa</a>')


def dependencies(db, username, identity):
    """Check actual DB schema, including legacy and cascading references before deletion."""
    tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for name in sorted(tables - PERSONAL - {'users', 'sessions', 'account_deletions'}):
        table = '"' + name.replace('"', '""') + '"'
        refs = {r[3]: identity if r[4] in (None, 'id') else username
                for r in db.execute(f'PRAGMA foreign_key_list({table})') if r[2] == 'users'}
        for col in db.execute(f'PRAGMA table_info({table})'):
            if col[1] in NAMES and col[2].upper() == 'TEXT':
                refs.setdefault(col[1], username)
        if name == 'account_lock_events':
            refs.pop('username', None)  # Archived in the deletion log.
        if not refs:
            continue
        condition = ' OR '.join('"' + col.replace('"', '""') + '"=?' for col in refs)
        if db.execute(f'SELECT 1 FROM {table} WHERE {condition} LIMIT 1', tuple(refs.values())).fetchone():
            return name
    return ''


def member(db, actor, username):
    if not db.execute("SELECT 1 FROM users WHERE username=? AND role='admin' AND active=1 AND locked=0",
                      (actor,)).fetchone() or actor == username:
        raise PermissionError
    row = db.execute("""SELECT id,username,full_name,department,position,active,locked,modules
                        FROM users WHERE username=? AND role='member'""", (username,)).fetchone()
    if not row:
        raise LookupError
    return row


def revision(row):
    return hashlib.sha256(json.dumps(tuple(row)).encode()).hexdigest()


def remove(db, actor, fields):
    username = fields.get('username', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = member(db, actor, username)
        if fields.get('confirm', '').strip() != username or fields.get('revision') != revision(row):
            raise ValueError('Kiểm tra lại thông tin và nhập đúng tên đăng nhập cần xóa.')
        if dependencies(db, username, row[0]):
            raise ValueError('Tài khoản đã có dữ liệu liên quan. Không thể xóa vĩnh viễn.')
        history = db.execute("""SELECT actor,action,reason,created_at FROM account_lock_events
                                WHERE username=? ORDER BY id""", (username,)).fetchall()
        db.execute('INSERT INTO account_deletions(username,actor,lock_history) VALUES (?,?,?)',
                   (username, actor, json.dumps(history, ensure_ascii=False)))
        db.execute('DELETE FROM account_lock_events WHERE username=?', (username,))
        db.execute('DELETE FROM sessions WHERE user_id=?', (row[0],))
        for table in PERSONAL:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                db.execute(f'DELETE FROM {table} WHERE username=?', (username,))
        try:
            db.execute("DELETE FROM users WHERE id=? AND role='member'", (row[0],))
        except sqlite3.IntegrityError:
            raise ValueError('Tài khoản còn liên kết dữ liệu. Hãy khóa tài khoản để giữ lịch sử.') from None
        return 'locked' if row[6] else 'active' if row[5] else 'pending'


def state(active, locked):
    return 'Đã khóa' if locked else 'Đang hoạt động' if active else 'Chờ duyệt'


def review_page(db, actor, username, csrf, error=''):
    row = member(db, actor, username)
    identity, _, name, team, position, active, locked, _ = row
    back = DIRECTORY + ('/access?view=locked' if locked else '?view=active' if active else '?view=pending')
    other = []
    if same_name(name):
        for login, full_name, department, enabled, blocked in db.execute(
                'SELECT username,full_name,department,active,locked FROM users WHERE username<>? ORDER BY username',
                (username,)):
            if same_name(full_name) == same_name(name):
                other.append(f'<li><strong>{escape(login)}</strong> · {escape(DEPARTMENTS.get(department, department))}'
                             f' · {state(enabled, blocked)}</li>')
    similar = ('<h3>Tài khoản trùng họ tên được giữ lại</h3><ul>' + ''.join(other) +
               '</ul><p>Hai người có thể trùng tên. Hãy đối chiếu tên đăng nhập trước khi xóa.</p>') if other else ''
    related = dependencies(db, username, identity)
    login = escape(username)
    notice = f'<p role="alert">{escape(error)}</p>' if error else ''
    if related:
        area = next((label for prefix, label in (
            ('quotation', 'Báo giá'), ('customer', 'Khách hàng'), ('sales_', 'Kinh doanh'),
            ('community', 'Cộng đồng và tin nhắn'), ('work', 'Công việc'), ('legal', 'Thư viện hồ sơ'),
            ('document_', 'Trình ký'), ('production', 'Kế hoạch sản xuất'), ('training', 'Đào tạo'),
            ('sop_', 'Quy trình SOP'), ('quality', 'Chất lượng'), ('leave_', 'Nghỉ phép'),
            ('qc_', 'Kiểm nghiệm'), ('design', 'Thiết kế'), ('manufacturing', 'Sản xuất'), ('factory_', 'Nhà máy'),
            ('delivery', 'Giao hàng'), ('deliveries', 'Giao hàng'), ('purchase', 'Mua hàng'),
            ('procurement', 'Đề xuất mua hàng'), ('research', 'Nghiên cứu'), ('personal_', 'Kế hoạch cá nhân'),
            ('salary_', 'Tạm ứng'), ('so_', 'Đơn hàng'), ('supplier_', 'Nhà cung cấp'))
                     if related.startswith(prefix)), 'Hồ sơ nghiệp vụ')
        body = f'<p role="alert">Chưa thể xóa vĩnh viễn. Tài khoản có dữ liệu tại mục <strong>{area}</strong>.</p>'
        if active:
            body += (f'<p>Khóa để ngắt đăng nhập, ẩn khỏi danh sách hoạt động và giữ lịch sử.</p>'
                     f'<a href="{DIRECTORY}/access?view=active&amp;{urlencode({"q": username})}">Đến trang khóa tài khoản</a>')
    else:
        body = f"""<form method="post" action="{URL}" autocomplete="off">
        <input type="hidden" name="csrf" value="{escape(csrf)}">
        <input type="hidden" name="username" value="{login}">
        <input type="hidden" name="revision" value="{revision(row)}">
        <p>Xóa vĩnh viễn tài khoản và đăng xuất mọi thiết bị. Không thể khôi phục.
        Tên đăng nhập được giữ trong nhật ký và không thể đăng ký lại.</p>
        <label>Nhập <strong>{login}</strong> để xác nhận
        <input name="confirm" required maxlength="40" autocomplete="off" autocapitalize="none" spellcheck="false"></label>
        <button>Xóa vĩnh viễn</button></form>"""
    return f"""<section class="panel member-removal"><a href="{back}">← Quản lý nhân sự</a>
    <h1>Xóa tài khoản nhân viên</h1>{notice}
    <div class="member-removal-target">Tên đăng nhập cần xóa<br><strong>{login}</strong><p>{escape(name)} · {state(active, locked)}</p>
    <p>{escape(DEPARTMENTS.get(team, team))} · {escape(position)}</p></div>{similar}
    {body}<a href="{back}">Hủy và quay lại</a></section>"""
