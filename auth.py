import hashlib
import hmac
import re
import secrets
import time
import unicodedata


SESSION_SECONDS = 8 * 60 * 60
DEPARTMENTS = {
    'management': 'BOD – Ban Tổng giám đốc',
    'sales': 'Phòng Kinh doanh',
    'production': 'Phòng Sản xuất',
    'planning': 'Phòng KHVT – Kho',
    'qa': 'Phòng QA',
    'qc': 'Phòng QC',
    'finance-hr': 'Phòng Nhân sự – Kế toán',
    'maintenance': 'Phòng Cơ điện',
    'rnd': 'Nghiên cứu R&D',
    'design': 'Thiết kế',
    'ra': 'RA',
}
DEPARTMENT_PERMISSION = 'department_membership_'


def user_departments(user):
    tokens = set((user[2] or '').split(','))
    primary = (user[4],) if user[4] in DEPARTMENTS else ()
    return primary + tuple(team for team in DEPARTMENTS if team not in primary and DEPARTMENT_PERMISSION + team in tokens)


def has_department_membership(modules):
    return any(token.startswith(DEPARTMENT_PERMISSION) and token.removeprefix(DEPARTMENT_PERMISSION) in DEPARTMENTS
               for token in (modules or '').split(','))


class PendingApproval(Exception):
    pass


def job_title(user):
    title = unicodedata.normalize('NFD', user[5].casefold().replace('đ', 'd'))
    return ' '.join(re.findall(r'[a-z0-9]+', ''.join(ch for ch in title if not unicodedata.combining(ch))))


def is_ceo(user):
    return user[4] == 'management' and bool(re.match(r'^(tong giam doc|tgd|ceo)(?:$| )', job_title(user)))


def initialize_auth(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'member')),
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS account_deletions (
            username TEXT PRIMARY KEY, actor TEXT NOT NULL, lock_history TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS account_lock_events (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL REFERENCES users(username),
            actor TEXT NOT NULL REFERENCES users(username),
            action TEXT NOT NULL CHECK (action IN ('lock','restore')),
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS account_lock_history ON account_lock_events(username,id DESC);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = {column[1] for column in db.execute('PRAGMA table_info(users)')}
        definitions = {
            'active': 'INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))',
            'locked': 'INTEGER NOT NULL DEFAULT 0 CHECK (locked IN (0, 1))',
            'full_name': "TEXT NOT NULL DEFAULT ''",
            'department': "TEXT NOT NULL DEFAULT ''",
            'position': "TEXT NOT NULL DEFAULT ''",
            'modules': 'TEXT',
        }
        for name, definition in definitions.items():
            if name not in columns:
                db.execute(f'ALTER TABLE users ADD COLUMN {name} {definition}')


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()


def new_password_hash(password):
    if not 12 <= len(password) <= 200:
        raise ValueError('Mật khẩu cần từ 12 đến 200 ký tự.')
    salt = secrets.token_hex(16)
    return salt + ':' + password_digest(password, salt)


def change_password(db, username, password, confirmation, *, current_password=None):
    if password != confirmation:
        raise ValueError('Hai mật khẩu mới không khớp.')
    user = db.execute("""
        SELECT id, password_hash FROM users
        WHERE username = ? AND active = 1 AND (role = 'member' OR ?)
    """, (username, current_password is not None)).fetchone()
    if not user:
        raise ValueError('Không tìm thấy tài khoản thành viên đang hoạt động.')
    user_id, previous = user
    if current_password is not None:
        salt, expected = previous.split(':')
        if len(current_password) > 200 or not hmac.compare_digest(password_digest(current_password, salt), expected):
            raise ValueError('Mật khẩu hiện tại chưa đúng.')
    replacement = new_password_hash(password)
    with db:
        updated = db.execute("""
            UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ? AND active = 1
        """, (replacement, user_id, previous))
        if not updated.rowcount:
            raise ValueError('Tài khoản vừa thay đổi. Vui lòng thử lại.')
        db.execute('DELETE FROM sessions WHERE user_id = ?', (user_id,))


def validate_profile(full_name, department, position):
    full_name, position = full_name.strip(), position.strip()
    if not 2 <= len(full_name) <= 120:
        raise ValueError('Nhập họ và tên từ 2 đến 120 ký tự.')
    if department not in DEPARTMENTS:
        raise ValueError('Chọn phòng ban hợp lệ.')
    if not 2 <= len(position) <= 120:
        raise ValueError('Nhập chức danh từ 2 đến 120 ký tự.')
    return full_name, department, position


def add_user(db, username, password, role='member', *, active=True, profile=('', '', ''), modules=None):
    username = username.strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}', username):
        raise ValueError('Tên đăng nhập cần 3–40 ký tự chữ Latin, số, dấu chấm, gạch dưới hoặc gạch ngang.')
    encoded = new_password_hash(password)
    with db:
        cursor = db.execute(
            """INSERT INTO users (username, password_hash, role, active, full_name, department, position, modules)
               SELECT ?, ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS
               (SELECT 1 FROM account_deletions WHERE username=?) ON CONFLICT(username) DO NOTHING""",
            (username, encoded, role, active, *profile, modules, username),
        )
        if not cursor.rowcount:
            raise ValueError('Tên đăng nhập đã được sử dụng.')


def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def members(db):
    return db.execute("""
        SELECT username, full_name, department, position, modules, active
        FROM users WHERE role = 'member' AND locked=0 ORDER BY active, department, full_name, username
    """).fetchall()


def update_member(db, username, profile, modules, *, approve=False):
    expected = 0 if approve else 1
    with db:
        updated = db.execute(
            """UPDATE users SET active = 1, full_name = ?, department = ?, position = ?, modules = ?
               WHERE username = ? AND role = 'member' AND active = ? AND locked=0""",
            (*profile, modules, username, expected),
        )
        if not updated.rowcount:
            raise ValueError('Trạng thái tài khoản đã thay đổi. Vui lòng kiểm tra lại.')


def set_account_lock(db, actor, username, action, reason):
    if action not in ('lock', 'restore') or not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}', username):
        raise ValueError('Chọn tài khoản và thao tác hợp lệ.')
    reason = reason.strip()
    if not 1 <= len(reason) <= 500:
        raise ValueError('Nhập lý do từ 1 đến 500 ký tự.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM users WHERE username=? AND role='admin' AND active=1 AND locked=0",
                          (actor,)).fetchone():
            raise PermissionError
        if username == actor:
            raise ValueError('Bạn đang sử dụng tài khoản này.')
        target = db.execute('SELECT id,role,active,locked FROM users WHERE username=?', (username,)).fetchone()
        locking = action == 'lock'
        expected = (1, 0) if locking else (0, 1)
        if not target or target[2:] != expected:
            raise ValueError('Tài khoản chưa phù hợp với thao tác này. Vui lòng kiểm tra lại.')
        identity, role, _, _ = target
        if locking and role == 'admin' and not db.execute(
            "SELECT 1 FROM users WHERE role='admin' AND active=1 AND locked=0 AND id<>?", (identity,),
        ).fetchone():
            raise ValueError('Cần giữ ít nhất một quản trị viên đang hoạt động.')
        db.execute('UPDATE users SET active=?,locked=? WHERE id=?', (int(not locking), int(locking), identity))
        db.execute('DELETE FROM sessions WHERE user_id=?', (identity,))
        db.execute('INSERT INTO account_lock_events(username,actor,action,reason) VALUES (?,?,?,?)',
                   (username, actor, action, reason))


def login(db, username, password):
    if len(username) > 40 or len(password) > 200:
        return None
    user = db.execute('SELECT id, password_hash, active, locked FROM users WHERE username = ?', (username.strip().lower(),)).fetchone()
    salt, expected = user[1].split(':') if user else ('0' * 32, '0' * 64)
    if not hmac.compare_digest(password_digest(password, salt), expected) or not user:
        return None
    if user[3]:
        return None
    if not user[2]:
        raise PendingApproval
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with db:
        db.execute('DELETE FROM sessions WHERE expires_at <= ?', (now,))
        created = db.execute("""
            INSERT INTO sessions
            SELECT ?, id, ? FROM users WHERE id = ? AND password_hash = ? AND active = 1 AND locked=0
        """, (fingerprint(token), now + SESSION_SECONDS, user[0], user[1]))
        if not created.rowcount:
            return None
    return token


def session_user(db, token):
    if not token:
        return None
    return db.execute("""
        SELECT users.username, users.role, users.modules, users.full_name, users.department, users.position
        FROM sessions JOIN users ON users.id = sessions.user_id
        WHERE token_hash = ? AND expires_at > ? AND users.active = 1 AND users.locked=0
    """, (fingerprint(token), int(time.time()))).fetchone()


def logout(db, token):
    with db:
        db.execute('DELETE FROM sessions WHERE token_hash = ?', (fingerprint(token),))
