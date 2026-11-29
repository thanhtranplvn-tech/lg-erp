import hashlib
import hmac
import re
import secrets
import time


SESSION_SECONDS = 8 * 60 * 60


def initialize_auth(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'member'))
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            expires_at INTEGER NOT NULL
        );
    """)


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000).hex()


def add_user(db, username, password, role='member'):
    username = username.strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}', username):
        raise ValueError('Tên đăng nhập cần 3–40 ký tự chữ Latin, số, dấu chấm, gạch dưới hoặc gạch ngang.')
    if not 12 <= len(password) <= 200:
        raise ValueError('Mật khẩu cần từ 12 đến 200 ký tự.')
    salt = secrets.token_hex(16)
    with db:
        cursor = db.execute(
            'INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING',
            (username, salt + ':' + password_digest(password, salt), role),
        )
        if not cursor.rowcount:
            raise ValueError('Tên đăng nhập đã được sử dụng.')


def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login(db, username, password):
    if len(username) > 40 or len(password) > 200:
        return None
    user = db.execute('SELECT id, password_hash FROM users WHERE username = ?', (username.strip().lower(),)).fetchone()
    salt, expected = user[1].split(':') if user else ('0' * 32, '0' * 64)
    if not hmac.compare_digest(password_digest(password, salt), expected) or not user:
        return None
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with db:
        db.execute('DELETE FROM sessions WHERE expires_at <= ?', (now,))
        db.execute('INSERT INTO sessions VALUES (?, ?, ?)', (fingerprint(token), user[0], now + SESSION_SECONDS))
    return token


def session_user(db, token):
    if not token:
        return None
    return db.execute("""
        SELECT users.username, users.role FROM sessions JOIN users ON users.id = sessions.user_id
        WHERE token_hash = ? AND expires_at > ?
    """, (fingerprint(token), int(time.time()))).fetchone()


def logout(db, token):
    with db:
        db.execute('DELETE FROM sessions WHERE token_hash = ?', (fingerprint(token),))
