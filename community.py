from html import escape

from auth import DEPARTMENTS
from avatars import image_content

COMMUNITY_NAME = 'Life gift community'
POST_LIMIT = 280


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
    ''')


def save_cover(db, username, attachment):
    mime, image = image_content(attachment, 'Ảnh bìa')
    with db:
        db.execute('''INSERT INTO profile_covers VALUES (?, ?, ?) ON CONFLICT(username)
                      DO UPDATE SET mime=excluded.mime, image=excluded.image''', (username, mime, image))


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


def update_feed(db, user, action, fields, attachment=None):
    with db:
        if action == 'post':
            body = fields.get('body', '').strip()
            if len(body) > POST_LIMIT or not (body or attachment):
                raise ValueError(f'Nhập tối đa {POST_LIMIT} ký tự hoặc chọn ảnh để đăng.')
            image = image_content(attachment, 'Ảnh bài viết') if attachment else None
            identity = db.execute('INSERT INTO community_posts(author,body) VALUES (?,?)', (user, body)).lastrowid
            if image:
                db.execute('INSERT INTO community_images VALUES (?,?,?)', (identity, *image))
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
        if not db.execute('''SELECT 1 FROM community_posts p JOIN users u ON p.author=u.username
                             WHERE p.id=? AND u.active=1''', (post,)).fetchone():
            raise PermissionError
        if action == 'heart':
            db.execute('INSERT INTO community_hearts VALUES (?,?) ON CONFLICT DO NOTHING', (post, user))
        else:
            db.execute('DELETE FROM community_hearts WHERE post=? AND username=?', (post, user))


def feed_markup(db, user, csrf, *, person=None, before=None, error='', draft='', embedded=False):
    target = f'/people/{person}' if person else '/community'
    profile = ''
    if person:
        row = db.execute('''SELECT u.full_name,u.department,u.position,a.username FROM users u
                            LEFT JOIN account_avatars a USING(username) WHERE u.username=? AND u.active=1''', (person,)).fetchone()
        if not row:
            raise LookupError
        name, team, position, avatar = row
        portrait = f'<img src="/people/{person}/avatar" alt="">' if avatar else escape((name or person)[:1].upper())
        profile = f'''<section class="account-hero"><div class="profile-banner">{cover_markup(db, person)}</div>
<span class="account-avatar" aria-hidden="true">{portrait}</span><div class="profile-identity"><h1>{escape(name or person)}</h1>
<p class="account-title">{escape(' · '.join(filter(None, (DEPARTMENTS.get(team), position))))}</p></div></section>'''
    posts = db.execute('''SELECT p.id,p.author,p.body,p.created,u.full_name,a.username,
                      (SELECT count(*) FROM community_hearts h JOIN users hv ON hv.username=h.username
                       WHERE h.post=p.id AND hv.active=1),
                      EXISTS(SELECT 1 FROM community_hearts h WHERE h.post=p.id AND h.username=?),
                      EXISTS(SELECT 1 FROM community_images i WHERE i.post=p.id)
                      FROM community_posts p JOIN users u ON p.author=u.username
                      LEFT JOIN account_avatars a ON a.username=u.username
                      WHERE u.active=1 AND (? IS NULL OR p.author=?) AND (? IS NULL OR p.id<?)
                      ORDER BY p.id DESC LIMIT 26''', (user, person, person, before, before)).fetchall()
    entries = []
    for identity, author, body, created, name, avatar, hearts, liked, has_image in posts[:25]:
        display = name or author
        photo = f'<img src="/people/{author}/avatar" loading="lazy" alt="">' if avatar else escape(display[:1].upper())
        form = f'''<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="post" value="{identity}">
<input type="hidden" name="person" value="{person or ''}"><input type="hidden" name="surface" value="{'account' if embedded else ''}">'''
        image = f'<img class="community-image" src="/community/images/{identity}" loading="lazy" alt="Ảnh do {escape(display)} chia sẻ">' if has_image else ''
        delete = f'<form method="post" action="/community/delete">{form}<button class="community-delete">Xóa bài của tôi</button></form>' if author == user else ''
        status_text = f'<p class="community-body">{escape(body)}</p>' if body else ''
        entries.append(f'''<article class="community-post" id="post-{identity}"><header>
<a href="/people/{author}" class="community-avatar" aria-hidden="true" tabindex="-1">{photo}</a>
<div><a href="/people/{author}"><strong>{escape(display)}</strong></a>
<time datetime="{created.replace(' ', 'T')}Z">{created[:10]}</time></div></header>
{status_text}{image}<footer>
<form method="post" action="/community/{'unheart' if liked else 'heart'}">{form}
<button class="community-heart" aria-pressed="{'true' if liked else 'false'}"><span aria-hidden="true">♥</span> Thả tim · {hearts}</button></form>{delete}</footer></article>''')
    compose = f'''<form class="community-compose" data-community-compose method="post" action="/account/avatar" enctype="multipart/form-data">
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
<small id="community-limit"><span data-community-counter>{len(draft)}/{POST_LIMIT}</span> · 1 ảnh JPEG hoặc PNG, tối đa 2 MB</small>
<button type="submit">Đăng bài</button></div></form><script defer src="/community-compose.js"></script>''' if not person else ''
    notice = f'<p class="account-feedback" role="alert">{escape(error)}</p>' if error else ''
    paging = f'<p class="community-pagination"><a href="{target}?before={posts[24][0]}">Xem bài cũ hơn</a></p>' if len(posts) > 25 else ''
    label = 'h2' if embedded else 'h1'
    heading = '<h2 class="profile-section-title">Bài viết</h2>' if person else f'<div class="community-heading"><{label}>{COMMUNITY_NAME}</{label}><p>Kết nối sức mạnh nội sinh</p></div>'
    nav = f'''<nav class="profile-links" aria-label="Mạng xã hội nội bộ">
<a href="/account">Trang cá nhân của tôi</a>{f'<a href="/community">{COMMUNITY_NAME}</a>' if person else ''}</nav>''' if not embedded else ''
    return f'''<div class="community-page" id="community">{nav}
{profile}{heading}{notice}{compose}
{''.join(entries) or '<p class="community-empty">Chưa có bài viết.</p>'}{paging}</div>'''
