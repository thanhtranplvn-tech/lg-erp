import re
from html import escape
from urllib.parse import urlencode

from auth import DEPARTMENTS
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


def chat_index(db, username, csrf, query, alert):
    threads = db.execute("""
        SELECT t.id,t.title,
          (SELECT count(*) FROM community_messages p WHERE p.thread=t.id AND p.id>m.last_read AND p.author<>?) AS unread,
          (SELECT max(id) FROM community_messages WHERE thread=t.id) AS recent,
          coalesce(nullif(u.full_name,''),u.username,'')
        FROM community_thread_members m JOIN community_threads t ON t.id=m.thread
        LEFT JOIN community_thread_members other ON other.thread=t.id AND t.direct_key IS NOT NULL AND other.username<>?
        LEFT JOIN users u ON u.username=other.username WHERE m.username=? ORDER BY recent DESC,t.id DESC
    """, (username, username, username))
    links = ''.join(f'<a class="work-row" href="{CHAT_URL}/{thread}"><strong>{escape(title or person)}</strong>'
                    f'<small>{unread} tin mới</small></a>' for thread, title, unread, _, person in threads)
    people = chat_people(db, username)
    query_text = search_text(query)
    options, contacts = [], []
    for person, label, dept in people:
        caption = f'{label} · {DEPARTMENTS.get(dept, "Life Gift")}'
        options.append(f'<label><input type="checkbox" name="member_{escape(person)}" value="{escape(person)}"> {escape(caption)}</label>')
        if query_text in search_text(f'{caption} {person}'):
            contacts.append(f"""<form method="post" action="{CHAT_URL}" class="work-row">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="direct">
<input type="hidden" name="person" value="{escape(person)}"><span>{escape(caption)}</span><button>Nhắn tin</button></form>""")
    return f"""<a href="/community" class="back-link">← Life Gift Community</a><h1>Tin nhắn nội bộ</h1>{alert}
<div class="grid"><section class="panel"><h2>Cuộc trò chuyện</h2>
{links or '<p>Chưa có cuộc trò chuyện.</p>'}
<details class="action-panel"><summary>Tạo nhóm</summary><form method="post" action="{CHAT_URL}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="group">
<label>Tên nhóm<input name="title" maxlength="120" required></label>
<fieldset class="chat-members"><legend>Thêm đồng nghiệp</legend>{''.join(options)}</fieldset>
<button>Tạo nhóm</button></form></details></section>
<section class="panel"><h2>Danh bạ công ty</h2><form method="get" action="{CHAT_URL}">
<label>Tìm theo tên hoặc phòng ban<input type="search" name="q" maxlength="160" value="{escape(query)}"></label>
<button>Tìm</button></form>{''.join(contacts) or '<p>Không tìm thấy đồng nghiệp.</p>'}</section></div>"""


def chat_page(db, username, csrf, thread, query, before, *, error=''):
    alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    if thread is None:
        return chat_index(db, username, csrf, query, alert)
    title, _, last_read = chat_member(db, thread, username)
    people = db.execute("""
        SELECT coalesce(nullif(u.full_name,''),u.username) FROM community_thread_members m
        JOIN users u ON u.username=m.username WHERE m.thread=? AND m.username<>? ORDER BY 1
    """, (thread, username)).fetchall()
    participants = ', '.join(name[0] for name in people)
    title = title or participants
    db.create_function('chat_search', 1, search_text)
    messages = db.execute("""
        SELECT p.id,coalesce(nullif(u.full_name,''),u.username),p.body,p.work_link,p.filename,p.sent_at,p.author
        FROM community_messages p JOIN users u ON u.username=p.author WHERE p.thread=?
          AND (? IS NULL OR p.id<?) AND instr(chat_search(p.body || ' ' || coalesce(p.filename,'')),?)>0
        ORDER BY p.id DESC LIMIT 51
    """, (thread, before, before, search_text(query))).fetchall()
    url = f'{CHAT_URL}/{thread}'
    entries = []
    for identity, name, body, linked, filename, sent, _ in reversed(messages[:50]):
        link = f'<p><a href="{linked}">Mở công việc liên quan</a></p>' if linked else ''
        file = f'<p><a href="{url}/file/{identity}">Tải {escape(filename)}</a></p>' if filename else ''
        entries.append(f'<li><strong>{escape(name)}</strong><small>{sent} UTC</small>'
                       f'<p class="record-text">{escape(body)}</p>{link}{file}</li>')
    more = escape(urlencode({'before': messages[49][0], 'q': query})) if len(messages) > 50 else ''
    older = f'<p><a href="{url}?{more}">Xem tin cũ hơn</a></p>' if more else ''
    mark_read = ''
    if messages and not query and before is None and any(row[0] > last_read and row[6] != username for row in messages):
        mark_read = f"""<form method="post" action="{url}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="read">
<input type="hidden" name="through" value="{messages[0][0]}"><button>Đánh dấu đã đọc</button></form>"""
    live = f' data-chat-latest="{messages[0][0] if messages else 0}"' if not query and before is None else ''
    return f"""<a href="{CHAT_URL}" class="back-link">← Tin nhắn nội bộ</a><header class="page-intro">
<h1>{escape(title)}</h1>{f'<p>{escape(participants)}</p>' if title != participants else ''}</header>{alert}
<section class="panel"><form method="get" action="{url}">
<label>Tìm tin nhắn hoặc tên tệp<input type="search" name="q" maxlength="160" value="{escape(query)}"></label>
<button>Tìm</button></form><div{live}>{older}<ul>{''.join(entries) or '<li>Chưa có tin nhắn phù hợp.</li>'}</ul>{mark_read}</div></section>
<section class="panel"><h2>Gửi tin nhắn</h2><form method="post" enctype="multipart/form-data" action="{url}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="message">
<label>Nội dung<textarea name="body" maxlength="2000" rows="3"></textarea></label>
<label>Đường dẫn công việc (ví dụ /workplace/9)<input name="work_link" maxlength="120"></label>
<label>Đính kèm tài liệu hoặc hình ảnh, tối đa 4 MB<input type="file" name="attachment"></label>
<button>Gửi</button></form></section><script defer src="/community-chat.js"></script>"""
