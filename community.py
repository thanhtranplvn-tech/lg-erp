import attachment_store
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from html import escape

from auth import DEPARTMENTS
from avatars import display_photo, profile_image_picker
from community_chat import CHAT_URL
from records import MAX_FILE, MAX_FILE_MB

COMMUNITY_NAME = 'Life gift community'
POST_LIMIT = 280
COMMENT_LIMIT = 500
COMMENT_ACTIONS = ('comment', 'comment_edit', 'comment_delete')
MENTION = re.compile(r'(?<![\w@.+-])@([a-z0-9][a-z0-9_.-]{2,39})(?![\w.-])', re.IGNORECASE | re.ASCII)
VIETNAM_TIME = timezone(timedelta(hours=7))


def initialize_community(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS profile_covers (
            username TEXT PRIMARY KEY REFERENCES users(username), mime TEXT NOT NULL, image BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS community_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT NOT NULL REFERENCES users(username),
            body TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS community_posts_author ON community_posts(author, id);
        CREATE TABLE IF NOT EXISTS community_images (
            post INTEGER PRIMARY KEY REFERENCES community_posts(id) ON DELETE CASCADE,
            mime TEXT NOT NULL, image BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS community_hearts (
            post INTEGER NOT NULL REFERENCES community_posts(id) ON DELETE CASCADE,
            username TEXT NOT NULL REFERENCES users(username), PRIMARY KEY(post, username)
        );
        CREATE TABLE IF NOT EXISTS community_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post INTEGER NOT NULL REFERENCES community_posts(id) ON DELETE CASCADE,
            author TEXT NOT NULL REFERENCES users(username),
            parent INTEGER REFERENCES community_comments(id) ON DELETE CASCADE,
            body TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, edited TEXT
        );
        CREATE INDEX IF NOT EXISTS community_comments_post ON community_comments(post, id);
        CREATE INDEX IF NOT EXISTS community_comments_parent ON community_comments(parent);
        CREATE TABLE IF NOT EXISTS community_comment_notices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            comment INTEGER NOT NULL REFERENCES community_comments(id) ON DELETE CASCADE,
            recipient TEXT NOT NULL REFERENCES users(username), seen INTEGER NOT NULL DEFAULT 0,
            UNIQUE(comment, recipient)
        );
        CREATE INDEX IF NOT EXISTS community_comment_notices_inbox ON community_comment_notices(recipient, seen, id);
    ''')


def save_cover(db, username, attachment):
    mime, image = display_photo(attachment, 'Ảnh bìa', 1920)
    with db:
        db.execute('''INSERT INTO profile_covers VALUES (?, ?, ?) ON CONFLICT(username)
                      DO UPDATE SET mime=excluded.mime, image=excluded.image''', (username, mime, attachment_store.put(db, image)))


def profile_image(db, username, kind):
    table = {'cover': 'profile_covers', 'avatar': 'account_avatars'}[kind]
    return db.execute(f'''SELECT mime, image FROM {table} JOIN users USING(username)
                          WHERE username=? AND active=1''', (username,)).fetchone()


def cover_markup(db, username):
    exists = db.execute('SELECT 1 FROM profile_covers WHERE username=?', (username,)).fetchone()
    return f'<img class="profile-cover" src="/people/{escape(username)}/cover" alt="">' if exists else ''


def post_image(db, identity):
    return db.execute('''SELECT i.mime, i.image FROM community_images i
                         JOIN community_posts p ON p.id=i.post JOIN users u ON u.username=p.author
                         WHERE p.id=? AND u.active=1''', (identity,)).fetchone()


def visible_post_author(db, post_id):
    row = db.execute('''SELECT p.author FROM community_posts p JOIN users u ON u.username=p.author
                        WHERE p.id=? AND u.active=1''', (post_id,)).fetchone()
    return row[0] if row else None


def comment_id(value):
    if not re.fullmatch(r'[1-9][0-9]{0,17}', value):
        raise ValueError('Bình luận không hợp lệ.')
    return int(value)


def notify_comment(db, identity, actor, body, recipients=()):
    recipients = set(recipients)
    for match in MENTION.finditer(body):
        username = match[1].lower()
        # Accept sentence-final punctuation while preferring a literal username.
        account = db.execute('''SELECT username FROM users WHERE username IN (?, ?) AND active=1
                                ORDER BY username=? DESC LIMIT 1''',
                             (username, username.rstrip('.'), username)).fetchone()
        if account:
            recipients.add(account[0])
    db.executemany('''INSERT INTO community_comment_notices(comment,recipient)
                      SELECT ?,username FROM users WHERE username=? AND active=1
                      ON CONFLICT(comment,recipient) DO NOTHING''',
                   [(identity, name) for name in sorted(recipients - {actor})])


def update_comment(db, user, action, post, post_author, fields):
    if action == 'comment_delete':
        identity = comment_id(fields.get('comment', ''))
        deleted = db.execute('''UPDATE community_comments SET body=''
                                WHERE post=? AND id=? AND author=? AND body<>'' ''', (post, identity, user))
        if not deleted.rowcount:
            raise PermissionError
        db.execute('DELETE FROM community_comment_notices WHERE comment=?', (identity,))
        return

    body = fields.get('body', '').strip()
    if not 1 <= len(body) <= COMMENT_LIMIT:
        raise ValueError(f'Nhập bình luận từ 1 đến {COMMENT_LIMIT} ký tự.')
    if action == 'comment_edit':
        identity = comment_id(fields.get('comment', ''))
        edited = db.execute('''UPDATE community_comments SET body=?,edited=CURRENT_TIMESTAMP
                               WHERE post=? AND id=? AND author=? AND body<>'' ''', (body, post, identity, user))
        if not edited.rowcount:
            raise PermissionError
        notify_comment(db, identity, user, body)
        return

    parent_id = fields.get('parent', '')
    recipients = [post_author]
    parent = None
    if parent_id:
        parent = comment_id(parent_id)
        root = db.execute('''SELECT author FROM community_comments
                             WHERE post=? AND id=? AND parent IS NULL AND body<>'' ''', (post, parent)).fetchone()
        if not root:
            raise ValueError('Chỉ có thể trả lời bình luận gốc còn hiển thị trên bài viết này.')
        recipients.append(root[0])
    identity = db.execute('INSERT INTO community_comments(post,author,parent,body) VALUES (?,?,?,?)',
                          (post, user, parent, body)).lastrowid
    notify_comment(db, identity, user, body, recipients)


COMMENT_NOTICES = '''FROM community_comment_notices n
    JOIN community_comments c ON c.id=n.comment
    JOIN community_posts p ON p.id=c.post
    JOIN users owner ON owner.username=p.author AND owner.active=1
    JOIN users commenter ON commenter.username=c.author
    WHERE n.recipient=? AND n.seen=0 AND c.body<>'' '''


def comment_notice_summary(db, actor):
    return db.execute('SELECT count(*),coalesce(max(n.id),0) ' + COMMENT_NOTICES, (actor,)).fetchone()


def read_comment_notices(db, actor, *, post_id=None):
    with db:
        db.execute('''UPDATE community_comment_notices SET seen=1
                      WHERE recipient=? AND seen=0 AND (? IS NULL OR comment IN (
                          SELECT id FROM community_comments WHERE post=?))''', (actor, post_id, post_id))


def comment_notice_inbox(db, actor, csrf):
    notices = db.execute('SELECT p.id,c.author,commenter.full_name,c.created ' + COMMENT_NOTICES
                         + ' ORDER BY n.id DESC LIMIT 50', (actor,))
    rows = ''.join(f'''<li><form method="post" action="/notifications">
<input type="hidden" name="csrf" value="{escape(csrf)}"><input type="hidden" name="community_post" value="{post}">
<button class="notice-open" name="action" value="community_comment_open">{escape(name or author)} đã bình luận</button>
<small>{community_time(created)}</small></form></li>''' for post, author, name, created in notices)
    return f'<section class="panel"><h2>Bình luận Community</h2><ul>{rows}</ul></section>' if rows else ''


def update_feed(db, user, action, fields, attachment=None):
    with db:
        if action == 'post':
            body = fields.get('body', '').strip()
            if len(body) > POST_LIMIT or not (body or attachment):
                raise ValueError(f'Nhập tối đa {POST_LIMIT} ký tự hoặc chọn ảnh để đăng.')
            image = display_photo(attachment, 'Ảnh bài viết', 2048) if attachment else None
            identity = db.execute('INSERT INTO community_posts(author,body) VALUES (?,?)', (user, body)).lastrowid
            if image:
                db.execute('INSERT INTO community_images VALUES (?,?,?)', (identity, image[0], attachment_store.put(db, image[1])))
            return
        post = fields.get('post', '')
        if not post.isascii() or not post.isdecimal() or len(post) > 18:
            raise ValueError('Bài viết không hợp lệ.')
        if action == 'delete':
            changed = db.execute('DELETE FROM community_posts WHERE id=? AND author=?', (post, user)).rowcount
            if not changed:
                raise PermissionError
            return
        db.execute('BEGIN IMMEDIATE')
        post_author = visible_post_author(db, post)
        if not post_author:
            raise PermissionError
        if action in COMMENT_ACTIONS:
            update_comment(db, user, action, post, post_author, fields)
        elif action == 'heart':
            db.execute('INSERT INTO community_hearts VALUES (?,?) ON CONFLICT DO NOTHING', (post, user))
        else:
            db.execute('DELETE FROM community_hearts WHERE post=? AND username=?', (post, user))


def person_profile(db, user, csrf, person, posts, paging, notice):
    row = db.execute('''SELECT u.full_name,u.department,u.position,a.username FROM users u
                        LEFT JOIN account_avatars a USING(username) WHERE u.username=? AND u.active=1''', (person,)).fetchone()
    if not row:
        raise LookupError
    name, team, position, avatar = row
    name = name or person
    division = DEPARTMENTS.get(team, '')
    handle = escape(person)
    initials = ''.join(part[0] for part in name.split()[-2:]).upper()
    portrait = f'<img src="/people/{handle}/avatar" alt="">' if avatar else escape(initials)
    cover = cover_markup(db, person)
    if user == person:
        cover = profile_image_picker(csrf, 'cover', cover, on_profile=True)
        portrait = profile_image_picker(csrf, 'avatar', portrait, on_profile=True)
        actions = '<a class="person-primary" href="/account#community">Viết bài</a>'
        image_feedback = '<p class="account-feedback" role="alert" data-profile-image-error hidden></p>'
        script = '<script defer src="/profile-images.js"></script>'
    else:
        cover = f'<div class="profile-banner" aria-hidden="true">{cover}</div>'
        portrait = f'<span class="account-avatar" aria-hidden="true">{portrait}</span>'
        actions = f'''<form method="post" action="{CHAT_URL}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="direct">
<input type="hidden" name="person" value="{handle}"><button class="person-primary">Nhắn tin</button></form>'''
        image_feedback = script = ''
    subtitle = ' · '.join(escape(value) for value in (position, division) if value)
    handle_css = ' class="person-desktop-handle"' if subtitle else ''
    subtitle_markup = f'<p class="person-mobile-title">{subtitle}</p>' if subtitle else ''
    details = ''.join(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>' for label, value in (
        ('Phòng ban', division), ('Chức danh', position),
    ) if value)
    about = (f'<aside class="person-about" aria-labelledby="person-about-title">'
             f'<h2 id="person-about-title">Giới thiệu</h2><dl>{details}</dl></aside>') if details else ''
    return f'''<div class="community-page person-page" id="community">
<a class="person-back" href="/community">← Bảng tin</a>
{notice}{image_feedback}
<header class="person-hero">{cover}
<div class="person-identity">{portrait}
<div class="person-name"><h1>{escape(name)}</h1>
<p{handle_css}>@{handle}</p>{subtitle_markup}</div>
<div class="person-actions">{actions}</div></div></header>
<div class="person-content">{about}
<section class="person-timeline" aria-labelledby="person-posts"><h2 id="person-posts">Bài viết</h2>
{posts or '<p class="community-empty">Chưa có bài viết.</p>'}{paging}</section></div>
</div>{script}'''


def community_time(value):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).astimezone(VIETNAM_TIME).strftime('%d/%m/%Y · %H:%M')


def comment_form(csrf, post, *, text='', parent=None, identity=None):
    action = 'comment'
    reference = ''
    label, submit = 'Viết bình luận', 'Gửi'
    if identity:
        action = 'comment_edit'
        reference = f'<input type="hidden" name="comment" value="{identity}">'
        label, submit = 'Sửa bình luận', 'Lưu'
    elif parent:
        reference = f'<input type="hidden" name="parent" value="{parent}">'
        label, submit = 'Viết trả lời', 'Gửi'
    return f'''<form class="community-comment-form" method="post" action="/community/{action}">
<input type="hidden" name="csrf" value="{escape(csrf)}"><input type="hidden" name="post" value="{post}">{reference}
<label><span class="chat-sr-only">{label}</span>
<textarea name="body" required maxlength="{COMMENT_LIMIT}" rows="2" placeholder="{label}…"
aria-describedby="community-comment-help">{escape(text[:COMMENT_LIMIT])}</textarea></label>
<button type="submit">{submit}</button></form>'''


def comment_entry(row, user, csrf, post, draft):
    identity, parent, author, text, created, edited, name, active = row
    if not text:
        return '<p class="community-comment-removed">Bình luận đã xóa</p>'
    name = escape(name or author)
    name = f'<a href="/people/{escape(author)}">{name}</a>' if active else name
    controls = []
    if not parent:
        replying = draft.get('parent') == str(identity)
        reply = comment_form(csrf, post, parent=identity, text=draft.get('body', '') if replying else '')
        controls.append(f'<details{" open" if replying else ""}><summary>Trả lời</summary>{reply}</details>')
    if user == author:
        editing = draft.get('comment') == str(identity)
        editor = comment_form(csrf, post, identity=identity, text=draft.get('body', '') if editing else text)
        controls.append(f'''<details{" open" if editing else ""}><summary>Sửa</summary>{editor}</details>
<form method="post" action="/community/comment_delete">
<input type="hidden" name="csrf" value="{escape(csrf)}"><input type="hidden" name="post" value="{post}">
<input type="hidden" name="comment" value="{identity}"><button class="community-delete">Xóa</button></form>''')
    control_markup = f'<div class="community-comment-controls">{"".join(controls)}</div>' if controls else ''
    return f'''<div class="community-comment-meta"><strong>{name}</strong>
<time datetime="{created.replace(' ', 'T')}Z">{community_time(created)}{' · Đã sửa' if edited else ''}</time></div>
<p class="community-comment-body">{escape(text)}</p>{control_markup}'''


def comments_panel(db, user, csrf, post, count, error, draft):
    roots, replies = [], defaultdict(list)
    for row in db.execute('''SELECT c.id,c.parent,c.author,c.body,c.created,c.edited,u.full_name,u.active
                              FROM community_comments c JOIN users u ON u.username=c.author
                              WHERE c.post=? ORDER BY c.id''', (post,)):
        if row[1] is None:
            roots.append(row)
        elif row[3]:
            replies[row[1]].append(row)
    threads = []
    for root in reversed(roots):
        if not root[3] and not replies[root[0]]:
            continue
        children = ''.join(f'<li id="comment-{row[0]}">{comment_entry(row, user, csrf, post, draft)}</li>'
                           for row in replies[root[0]])
        nested = f'<ul class="community-comment-replies">{children}</ul>' if children else ''
        threads.append(f'<li id="comment-{root[0]}">{comment_entry(root, user, csrf, post, draft)}{nested}</li>')
    listing = f'<ul class="community-comment-list">{"".join(threads)}</ul>' if threads else '<p>Chưa có bình luận.</p>'
    feedback = f'<p class="account-feedback" role="alert">{escape(error)}</p>' if error else ''
    body = '' if draft.get('parent') or draft.get('comment') else draft.get('body', '')
    return f'''<section class="community-comments" id="comments" aria-labelledby="community-comment-title">
<h2 id="community-comment-title">Bình luận · {count}</h2>{feedback}
{comment_form(csrf, post, text=body)}
<small id="community-comment-help">Tối đa {COMMENT_LIMIT} ký tự. Dùng @tên_đăng_nhập để nhắc tên.</small>
{listing}</section>'''


def feed_markup(db, user, csrf, *, person=None, before=None, error='', draft='', embedded=False,
                post_id=None, comment_draft=None):
    target = f'/people/{person}' if person else '/community'
    posts = db.execute('''SELECT p.id,p.author,p.body,p.created,u.full_name,a.username,
                      (SELECT count(*) FROM community_hearts h JOIN users hv ON hv.username=h.username
                       WHERE h.post=p.id AND hv.active=1),
                      EXISTS(SELECT 1 FROM community_hearts h WHERE h.post=p.id AND h.username=?),
                      EXISTS(SELECT 1 FROM community_images i WHERE i.post=p.id),
                      (SELECT count(*) FROM community_comments c WHERE c.post=p.id AND c.body<>'')
                      FROM community_posts p JOIN users u ON p.author=u.username
                      LEFT JOIN account_avatars a ON a.username=u.username
                      WHERE u.active=1 AND (? IS NULL OR p.author=?) AND (? IS NULL OR p.id<?)
                      AND (? IS NULL OR p.id=?)
                      ORDER BY p.id DESC LIMIT 26''', (user, person, person, before, before, post_id, post_id)).fetchall()
    if post_id is not None and not posts:
        raise LookupError
    entries = []
    for identity, author, body, created, name, avatar, hearts, liked, has_image, count in posts[:25]:
        display = name or author
        photo = f'<img src="/people/{author}/avatar" loading="lazy" alt="">' if avatar else escape(display[:1].upper())
        when = community_time(created) if person or post_id is not None else created[:10]
        surface = 'account' if embedded else 'post' if post_id is not None else ''
        page_field = f'<input type="hidden" name="before" value="{before}">' if person and before else ''
        form = f'''<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="post" value="{identity}">
<input type="hidden" name="person" value="{person or ''}"><input type="hidden" name="surface" value="{surface}">{page_field}'''
        image = f'<img class="community-image" src="/community/images/{identity}" loading="lazy" alt="Ảnh do {escape(display)} chia sẻ">' if has_image else ''
        delete = f'<form method="post" action="/community/delete">{form}<button class="community-delete">Xóa bài của tôi</button></form>' if author == user else ''
        options = (f'<details class="person-post-options"><summary aria-label="Tùy chọn bài viết">···</summary>'
                   f'{delete}</details>') if person and delete else ''
        status_text = f'<p class="community-body">{escape(body)}</p>' if body else ''
        comments = (comments_panel(db, user, csrf, identity, count, error, comment_draft or {})
                    if post_id is not None else '')
        comment_link = (f'<a href="/community/posts/{identity}#comments" class="community-comment-link">Bình luận · {count}</a>'
                        if post_id is None else '')
        entries.append(f'''<article class="community-post" id="post-{identity}"><header>
<a href="/people/{author}" class="community-avatar" aria-hidden="true" tabindex="-1">{photo}</a>
<div><a href="/people/{author}"><strong>{escape(display)}</strong></a>
<time datetime="{created.replace(' ', 'T')}Z">{when}</time></div>{options}</header>
{status_text}{image}<footer><div class="community-post-actions">
<form method="post" action="/community/{'unheart' if liked else 'heart'}">{form}
<button class="community-heart" aria-pressed="{'true' if liked else 'false'}"><span aria-hidden="true">♥</span> Thả tim · {hearts}</button></form>
{comment_link}</div>
{'' if options else delete}</footer>{comments}</article>''')
    if post_id is not None:
        return f'''<div class="community-page community-post-page">
<a class="person-back" href="/community">← Bảng tin</a>
<h1 class="chat-sr-only">Bài viết cộng đồng</h1>{entries[0]}</div>'''
    notice = f'<p class="account-feedback" role="alert">{escape(error)}</p>' if error else ''
    paging = f'<p class="community-pagination"><a href="{target}?before={posts[24][0]}">Xem bài cũ hơn</a></p>' if len(posts) > 25 else ''
    if person:
        return person_profile(db, user, csrf, person, ''.join(entries), paging, notice)
    compose = f'''<form class="community-compose" data-community-compose data-max-size="{MAX_FILE}" method="post" action="/account/avatar" enctype="multipart/form-data">
<input type="hidden" name="image_kind" value="post"><input type="hidden" name="surface" value="{'account' if embedded else ''}">
<input type="hidden" name="csrf" value="{csrf}">
<div class="community-compose-main">
<label class="chat-sr-only" for="community-body">Nội dung bài viết</label>
<textarea id="community-body" name="body" rows="1" maxlength="{POST_LIMIT}" aria-describedby="community-limit"
placeholder="Bạn đang nghĩ gì?">{escape(draft)}</textarea>
<label class="community-upload"><span aria-hidden="true">+ Ảnh</span><input class="chat-sr-only" type="file"
name="attachment" accept="image/jpeg,image/png,.jpg,.jpeg,.png" aria-label="Chọn ảnh đăng bài"
aria-describedby="community-limit"></label></div>
<div class="community-preview" data-community-preview hidden>
<canvas data-community-canvas role="img" aria-label="Xem trước ảnh đã chọn" hidden></canvas>
<div><span data-community-filename></span><button type="button" data-community-clear>Bỏ ảnh</button></div>
</div>
<p class="community-compose-error" data-community-error role="alert" hidden></p>
<div class="community-compose-actions">
<small id="community-limit"><span data-community-counter>{len(draft)}/{POST_LIMIT}</span> · 1 ảnh JPEG hoặc PNG, tối đa {MAX_FILE_MB} MB</small>
<button type="submit">Đăng bài</button></div></form><script defer src="/community-compose.js"></script>'''
    label = 'h2' if embedded else 'h1'
    heading = f'<div class="community-heading"><{label}>{COMMUNITY_NAME}</{label}><p>Kết nối sức mạnh nội sinh</p></div>'
    nav = f'''<nav class="profile-links" aria-label="Mạng xã hội nội bộ">
<a href="/account">Trang cá nhân của tôi</a></nav>''' if not embedded else ''
    return f'''<div class="community-page" id="community">{nav}
{heading}{notice}{compose}
{''.join(entries) or '<p class="community-empty">Chưa có bài viết.</p>'}{paging}</div>'''
