import re
from crm import search_text
from records import field, validated_attachment


CHAT_URL = '/records/community-chat'
CHAT_PATH = re.compile(CHAT_URL + r'(?:/([1-9][0-9]{0,17})(?:/file/([1-9][0-9]{0,17}))?)?')
WORK_LINK = re.compile(r'/(?:workplace(?:/plans)?|production-plans|quotations)/[1-9][0-9]{0,17}')


def initialize_chat(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS community_threads (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, direct_key TEXT UNIQUE,
            created_by TEXT NOT NULL REFERENCES users(username)
        );
        CREATE TABLE IF NOT EXISTS community_thread_members (
            thread INTEGER NOT NULL REFERENCES community_threads(id),
            username TEXT NOT NULL REFERENCES users(username), last_read INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(thread,username)
        );
        CREATE INDEX IF NOT EXISTS community_chat_inbox ON community_thread_members(username,thread);
        CREATE TABLE IF NOT EXISTS community_messages (
            id INTEGER PRIMARY KEY, thread INTEGER NOT NULL REFERENCES community_threads(id),
            author TEXT NOT NULL REFERENCES users(username), body TEXT NOT NULL, work_link TEXT NOT NULL,
            filename TEXT, content BLOB, sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS community_chat_messages ON community_messages(thread,id);
    """)


def chat_member(db, thread, username):
    row = db.execute("""
        SELECT t.title,t.direct_key,m.last_read FROM community_threads t
        JOIN community_thread_members m ON m.thread=t.id WHERE t.id=? AND m.username=?
    """, (thread, username)).fetchone()
    if not row:
        raise LookupError
    return row


def chat_people(db, username):
    return db.execute("""
        SELECT username,coalesce(nullif(full_name,''),username),department FROM users
        WHERE active=1 AND username<>? ORDER BY full_name,username
    """, (username,)).fetchall()


def change_chat(db, thread, username, fields, attachment):
    action = fields.get('action')
    if thread is None and action in ('direct', 'group'):
        title = field(fields, 'title', 120, required=action == 'group')
        participants = ({fields.get('person', '')} if action == 'direct' else
                        {value for key, value in fields.items() if key.startswith('member_')})
        if not 1 <= len(participants) <= 30:
            raise ValueError('Chọn từ 1 đến 30 đồng nghiệp.')
        with db:
            db.execute('BEGIN IMMEDIATE')
            if participants - {name for name, _, _ in chat_people(db, username)}:
                raise ValueError('Chỉ chọn tài khoản đồng nghiệp đang hoạt động.')
            participants.add(username)
            direct = ':'.join(sorted(participants)) if action == 'direct' else None
            if direct:
                row = db.execute('SELECT id FROM community_threads WHERE direct_key=?', (direct,)).fetchone()
                if row:
                    return row[0]
            thread = db.execute('INSERT INTO community_threads(title,direct_key,created_by) VALUES (?,?,?)',
                                (title if direct is None else '', direct, username)).lastrowid
            db.executemany('INSERT INTO community_thread_members(thread,username) VALUES (?,?)',
                           ((thread, person) for person in participants))
        return thread
    if thread is None or action not in ('message', 'read'):
        raise ValueError('Thao tác trò chuyện không hợp lệ.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        chat_member(db, thread, username)
        if action == 'read':
            token = fields.get('through', '')
            if not re.fullmatch(r'[0-9]{1,18}', token):
                raise ValueError('Mốc đọc tin nhắn không hợp lệ.')
            db.execute("""
                UPDATE community_thread_members SET last_read=max(last_read,coalesce((
                    SELECT max(id) FROM community_messages WHERE thread=? AND id<=?
                ),0)) WHERE thread=? AND username=?
            """, (thread, int(token), thread, username))
            return thread
        body = field(fields, 'body', 2000)
        link = field(fields, 'work_link', 120)
        filename, data = validated_attachment(attachment)
        if link and link != '/workplace/plans' and not WORK_LINK.fullmatch(link):
            raise ValueError('Nhập đường dẫn nội bộ đến giao việc, kế hoạch sản xuất, kế hoạch cá nhân hoặc báo giá.')
        if not (body or link or filename):
            raise ValueError('Nhập tin nhắn, đính kèm tệp hoặc liên kết công việc.')
        db.execute("""
            INSERT INTO community_messages(thread,author,body,work_link,filename,content) VALUES (?,?,?,?,?,?)
        """, (thread, username, body, link, filename, data))
    return thread


def chat_file(db, thread, identity, username):
    return db.execute("""
        SELECT p.filename,p.content FROM community_messages p
        JOIN community_thread_members m ON m.thread=p.thread
        WHERE p.thread=? AND p.id=? AND m.username=? AND p.filename IS NOT NULL
    """, (thread, identity, username)).fetchone()


def chat_unread(db, username):
    return db.execute("""
        SELECT count(*) FROM community_thread_members m WHERE m.username=? AND EXISTS (
            SELECT 1 FROM community_messages p WHERE p.thread=m.thread AND p.id>m.last_read AND p.author<>m.username
        )
    """, (username,)).fetchone()[0]


def chat_conversations(db, username):
    return db.execute("""
        SELECT t.id,t.title,t.direct_key,
            coalesce(nullif(u.full_name,''),u.username,''),u.username,coalesce(u.department,''),
            CASE WHEN u.active=1 THEN a.username END, recent.body,recent.filename,recent.sent_at,
            recent.author,
            (SELECT count(*) FROM community_messages p
             WHERE p.thread=t.id AND p.id>m.last_read AND p.author<>m.username) AS unread
        FROM community_thread_members m JOIN community_threads t ON t.id=m.thread
        LEFT JOIN community_thread_members other
            ON other.thread=t.id AND t.direct_key IS NOT NULL AND other.username<>m.username
        LEFT JOIN users u ON u.username=other.username
        LEFT JOIN account_avatars a ON a.username=u.username
        LEFT JOIN community_messages recent ON recent.id=(
            SELECT max(id) FROM community_messages WHERE thread=t.id
        )
        WHERE m.username=? ORDER BY recent.id DESC,t.id DESC
    """, (username,)).fetchall()


def chat_participants(db, thread, username):
    return db.execute("""
        SELECT u.username,coalesce(nullif(u.full_name,''),u.username),
               u.department,CASE WHEN u.active=1 THEN a.username END
        FROM community_thread_members m JOIN users u ON u.username=m.username
        LEFT JOIN account_avatars a ON a.username=u.username
        WHERE m.thread=? AND m.username<>? ORDER BY 2,1
    """, (thread, username)).fetchall()


def chat_messages(db, thread, query, before):
    db.create_function('chat_search', 1, search_text)
    return db.execute("""
        SELECT p.id,coalesce(nullif(u.full_name,''),u.username),p.body,p.work_link,p.filename,p.sent_at,p.author
        FROM community_messages p JOIN users u ON u.username=p.author
        WHERE p.thread=? AND (? IS NULL OR p.id<?)
          AND (?='' OR instr(chat_search(p.body || ' ' || coalesce(p.filename,'')),?)>0)
        ORDER BY p.id DESC LIMIT 51
    """, (thread, before, before, query, search_text(query))).fetchall()
