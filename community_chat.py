import attachment_store
import hashlib
import re
from crm import search_text
from records import field, validated_attachment


CHAT_URL = '/records/community-chat'
CHAT_PATH = re.compile(CHAT_URL + r'(?:/([1-9][0-9]{0,17})(?:/file/([1-9][0-9]{0,17}))?)?')
WORK_LINK = re.compile(r'/(?:workplace(?:/plans)?|production-plans|quotations)/[1-9][0-9]{0,17}')
REACTIONS = {
    'like': ('👍', 'Thích'), 'love': ('❤️', 'Yêu thích'), 'laugh': ('😂', 'Vui'),
    'wow': ('😮', 'Ngạc nhiên'), 'sad': ('😢', 'Buồn'), 'angry': ('😠', 'Giận'),
}
MESSAGE_ACTIONS = ('react', 'recall', 'delete', 'save', 'unsave')
MEMBER_ACTIONS = ('member_add', 'member_remove')
CHAT_BACKGROUND_ACTIONS = ('read', *MESSAGE_ACTIONS)
MEMBER_LIMIT = 31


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
        CREATE TABLE IF NOT EXISTS community_saved_messages (
            message INTEGER NOT NULL REFERENCES community_messages(id) ON DELETE CASCADE,
            username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
            PRIMARY KEY(message,username)
        );
        CREATE INDEX IF NOT EXISTS community_saved_by_user ON community_saved_messages(username,message);
        CREATE TABLE IF NOT EXISTS community_file_policy (
            id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL, actor TEXT NOT NULL,
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS community_file_pending (
            message INTEGER PRIMARY KEY REFERENCES community_messages(id) ON DELETE CASCADE,
            expires TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS community_file_deadline ON community_file_pending(expires);
        CREATE INDEX IF NOT EXISTS community_attachment_age ON community_messages(sent_at)
            WHERE filename IS NOT NULL AND content IS NOT NULL;
        CREATE TABLE IF NOT EXISTS community_task_copies (
            message INTEGER NOT NULL REFERENCES community_messages(id),
            task INTEGER NOT NULL, PRIMARY KEY(message,task)
        );
        CREATE TABLE IF NOT EXISTS community_message_reactions (
            message INTEGER NOT NULL REFERENCES community_messages(id),
            username TEXT NOT NULL REFERENCES users(username), reaction TEXT NOT NULL,
            PRIMARY KEY(message,username)
        );
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        for table, fields in (
            ('community_threads', ('revision',)),
            ('community_thread_members', ('visible_after',)),
            ('community_messages', ('recalled', 'author_hidden')),
        ):
            columns = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
            for name in fields:
                if name not in columns:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0')


def chat_member(db, thread, username):
    row = db.execute("""
        SELECT t.title,t.direct_key,m.last_read,t.created_by,m.visible_after,t.revision FROM community_threads t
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


def change_group_member(db, thread, creator, action, person):
    if person == creator:
        raise ValueError('Người tạo nhóm luôn là thành viên của nhóm.')
    if action == 'member_remove':
        if not db.execute('DELETE FROM community_thread_members WHERE thread=? AND username=?', (thread, person)).rowcount:
            raise ValueError('Thành viên này hiện không có trong nhóm.')
        db.execute("""DELETE FROM community_saved_messages WHERE username=? AND message IN
                      (SELECT id FROM community_messages WHERE thread=?)""", (person, thread))
        return
    if not db.execute('SELECT 1 FROM users WHERE username=? AND active=1', (person,)).fetchone():
        raise ValueError('Chọn tài khoản đồng nghiệp đang hoạt động.')
    if db.execute('SELECT 1 FROM community_thread_members WHERE thread=? AND username=?', (thread, person)).fetchone():
        raise ValueError('Đồng nghiệp này đã có trong nhóm.')
    count = db.execute('SELECT count(*) FROM community_thread_members WHERE thread=?', (thread,)).fetchone()[0]
    if count >= MEMBER_LIMIT:
        raise ValueError(f'Nhóm có tối đa {MEMBER_LIMIT} thành viên.')
    latest = db.execute('SELECT coalesce(max(id),0) FROM community_messages WHERE thread=?', (thread,)).fetchone()[0]
    db.execute('INSERT INTO community_thread_members(thread,username,last_read,visible_after) VALUES (?,?,?,?)',
               (thread, person, latest, latest))


def change_message(db, thread, username, visible_after, action, fields):
    raw = fields.get('message_id', '')
    if not re.fullmatch(r'[1-9][0-9]{0,17}', raw):
        raise ValueError('Mã tin nhắn không hợp lệ.')
    message = int(raw)
    target = db.execute("""SELECT author,recalled,author_hidden FROM community_messages
                           WHERE thread=? AND id=? AND id>?""", (thread, message, visible_after)).fetchone()
    if not target:
        raise LookupError
    author, recalled, hidden = target
    if action in ('save', 'unsave', 'react') and (recalled or (author == username and hidden)):
        raise LookupError
    if action == 'save':
        db.execute('DELETE FROM community_file_pending WHERE message=?', (message,))
        return db.execute('INSERT OR IGNORE INTO community_saved_messages VALUES (?,?)', (message, username)).rowcount
    if action == 'unsave':
        return db.execute('DELETE FROM community_saved_messages WHERE message=? AND username=?',
                          (message, username)).rowcount
    if action == 'react':
        reaction = fields.get('reaction', '')
        if reaction == 'clear':
            return db.execute('DELETE FROM community_message_reactions WHERE message=? AND username=?',
                              (message, username)).rowcount
        if reaction not in REACTIONS:
            raise ValueError('Chọn cảm xúc hợp lệ.')
        return db.execute("""INSERT INTO community_message_reactions VALUES (?,?,?)
            ON CONFLICT(message,username) DO UPDATE SET reaction=excluded.reaction WHERE reaction<>excluded.reaction""",
                          (message, username, reaction)).rowcount
    if author != username:
        raise PermissionError
    if action == 'delete':
        db.execute('DELETE FROM community_saved_messages WHERE message=? AND username=?', (message, username))
        return db.execute('UPDATE community_messages SET author_hidden=1 WHERE id=? AND author_hidden=0', (message,)).rowcount
    if recalled:
        return 0
    db.execute("""UPDATE community_messages SET recalled=1,body='',work_link='',filename=NULL,content=NULL
                  WHERE id=?""", (message,))
    db.execute('DELETE FROM community_message_reactions WHERE message=?', (message,))
    db.execute('DELETE FROM community_saved_messages WHERE message=?', (message,))
    db.execute('DELETE FROM community_file_pending WHERE message=?', (message,))
    return 1


def change_chat(db, thread, username, fields, attachment):
    action = fields.get('action')
    if thread is None and action in ('direct', 'group'):
        title = field(fields, 'title', 120, required=action == 'group')
        participants = ({fields.get('person', '')} if action == 'direct' else
                        {value for key, value in fields.items() if key.startswith('member_')})
        if not 1 <= len(participants) < MEMBER_LIMIT:
            raise ValueError(f'Chọn từ 1 đến {MEMBER_LIMIT - 1} đồng nghiệp.')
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
    if thread is None or action not in ('message', 'read', *MESSAGE_ACTIONS, *MEMBER_ACTIONS):
        raise ValueError('Thao tác trò chuyện không hợp lệ.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        _, direct, _, creator, visible_after, _ = chat_member(db, thread, username)
        if action in MEMBER_ACTIONS:
            if direct is not None or creator != username:
                raise PermissionError
            change_group_member(db, thread, creator, action, fields.get('person', ''))
            db.execute('UPDATE community_threads SET revision=revision+1 WHERE id=?', (thread,))
            return thread
        if action in MESSAGE_ACTIONS:
            if change_message(db, thread, username, visible_after, action, fields):
                db.execute('UPDATE community_threads SET revision=revision+1 WHERE id=?', (thread,))
            return thread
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
        """, (thread, username, body, link, filename, attachment_store.put(db, data)))
    return thread


def chat_file(db, thread, identity, username):
    row = db.execute("""
        SELECT p.filename,p.content FROM community_messages p
        JOIN community_thread_members m ON m.thread=p.thread
        WHERE p.thread=? AND p.id=? AND m.username=? AND p.filename IS NOT NULL AND p.content IS NOT NULL
          AND p.id>m.visible_after AND p.recalled=0 AND (p.author<>m.username OR p.author_hidden=0)
    """, (thread, identity, username)).fetchone()
    return attachment_store.resolve(db, row)


UNREAD_MESSAGES = """FROM community_thread_members m JOIN community_messages p
    ON p.thread=m.thread AND p.id>max(m.last_read,m.visible_after)
    WHERE m.username=? AND p.author<>m.username AND p.recalled=0"""


def chat_notice_summary(db, username):
    return db.execute('SELECT count(DISTINCT m.thread),coalesce(max(p.id),0) ' + UNREAD_MESSAGES, (username,)).fetchone()


def unread_chat_threads(db, username):
    return db.execute(f"""WITH unread AS (
        SELECT m.thread,count(*) AS total,max(p.id) AS latest {UNREAD_MESSAGES} GROUP BY m.thread
    )
    SELECT t.id,coalesce(nullif(t.title,''),nullif(u.full_name,''),u.username,'Cuộc trò chuyện'),unread.total
    FROM unread JOIN community_threads t ON t.id=unread.thread
    LEFT JOIN community_thread_members other ON other.thread=t.id AND t.direct_key IS NOT NULL AND other.username<>?
    LEFT JOIN users u ON u.username=other.username ORDER BY unread.latest DESC""", (username, username)).fetchall()


def read_all_chat(db, username):
    db.execute("""UPDATE community_thread_members SET last_read=max(last_read,coalesce((
        SELECT max(p.id) FROM community_messages p WHERE p.thread=community_thread_members.thread
    ),0)) WHERE username=?""", (username,))


def chat_unread(db, username):
    return db.execute("""
        SELECT count(*) FROM community_thread_members m WHERE m.username=? AND EXISTS (
            SELECT 1 FROM community_messages p
            WHERE p.thread=m.thread AND p.id>m.last_read AND p.author<>m.username AND p.recalled=0
        )
    """, (username,)).fetchone()[0]


def sync_stamp(db, username):
    # Use indexed thread heads instead of building the full inbox and message list on idle polls.
    rows = db.execute("""SELECT t.id,t.revision,m.last_read,m.visible_after,
                        (SELECT max(id) FROM community_messages WHERE thread=t.id)
                        FROM community_thread_members m JOIN community_threads t ON t.id=m.thread
                        WHERE m.username=? ORDER BY t.id""", (username,))
    return hashlib.sha256(repr([tuple(row) for row in rows]).encode()).hexdigest()


def chat_conversations(db, username):
    return db.execute("""
        SELECT t.id,t.title,t.direct_key,
            coalesce(nullif(u.full_name,''),u.username,''),u.username,coalesce(u.department,''),
            CASE WHEN u.active=1 THEN a.username END, recent.body,
            CASE WHEN recent.content IS NULL AND recent.filename IS NOT NULL THEN 'Tệp đã hết hạn'
                 ELSE recent.filename END,recent.sent_at,
            recent.author,recent.recalled,
            (SELECT count(*) FROM community_messages p
             WHERE p.thread=t.id AND p.id>m.last_read AND p.author<>m.username AND p.recalled=0) AS unread
        FROM community_thread_members m JOIN community_threads t ON t.id=m.thread
        LEFT JOIN community_thread_members other
            ON other.thread=t.id AND t.direct_key IS NOT NULL AND other.username<>m.username
        LEFT JOIN users u ON u.username=other.username
        LEFT JOIN account_avatars a ON a.username=u.username
        LEFT JOIN community_messages recent ON recent.id=(
            SELECT max(p.id) FROM community_messages p WHERE p.thread=t.id AND p.id>m.visible_after
              AND (p.author<>m.username OR p.author_hidden=0)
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


def chat_messages(db, thread, username, visible_after, query, before):
    db.create_function('chat_search', 1, search_text)
    return db.execute("""
        SELECT p.id,coalesce(nullif(u.full_name,''),u.username),p.body,p.work_link,p.filename,p.sent_at,p.author,
               p.content IS NULL,s.message IS NOT NULL,d.expires,p.recalled
        FROM community_messages p JOIN users u ON u.username=p.author
        LEFT JOIN community_saved_messages s ON s.message=p.id AND s.username=?
        LEFT JOIN community_file_pending d ON d.message=p.id
        WHERE p.thread=? AND p.id>? AND (p.author<>? OR p.author_hidden=0) AND (? IS NULL OR p.id<?)
          AND (?='' OR (p.recalled=0 AND instr(chat_search(p.body || ' ' || coalesce(p.filename,'')),?)>0))
        ORDER BY p.id DESC LIMIT 51
    """, (username, thread, visible_after, username, before, before, query, search_text(query))).fetchall()


def chat_reactions(db, messages, username):
    if not messages:
        return {}
    slots = ','.join('?' for _ in messages)
    grouped = {}
    for message, reaction, count, mine in db.execute(f"""
        SELECT message,reaction,count(*),max(username=?) FROM community_message_reactions
        WHERE message IN ({slots}) GROUP BY message,reaction
    """, (username, *messages)):
        grouped.setdefault(message, {})[reaction] = (count, bool(mine))
    return grouped
