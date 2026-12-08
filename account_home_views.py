from html import escape

from auth import DEPARTMENTS
from avatars import profile_image_picker
from community import cover_markup, feed_markup
from community_chat import CHAT_URL, chat_unread
from daily_queue_views import QUEUE_URL
from salary_advances import ADVANCE_URL


PASSWORD_FIELDS = """<label>Mật khẩu mới<input type="password" name="new_password" autocomplete="new-password" required minlength="12" maxlength="200"></label>
<label>Nhập lại mật khẩu mới<input type="password" name="confirm_password" autocomplete="new-password" required minlength="12" maxlength="200"></label>"""


def count_badge(count, description):
    if not count:
        return ''
    return f'<span class="account-count" aria-label="{count} {description}">{count}</span>'


def account_home(db, user, csrf, *, message='', status=200, password_error=None, community_error='', draft=''):
    username, role, _, full_name, department, position = user
    display_name = full_name or username
    initials = ''.join(part[0] for part in display_name.split()[-2:]).upper()
    uploaded = db.execute('SELECT 1 FROM account_avatars WHERE username=?', (username,)).fetchone()
    avatar = '<img src="/account/avatar" alt="" width="112" height="112">' if uploaded else escape(initials)
    cover = profile_image_picker(csrf, 'cover', cover_markup(db, username))
    portrait = profile_image_picker(csrf, 'avatar', avatar)
    context = ''.join(f'<span>{escape(value)}</span>' for value in (position, DEPARTMENTS.get(department)) if value)
    member_link = ''
    if role == 'admin':
        context += '<span class="account-role">Quản trị viên</span>'
        pending = db.execute("SELECT count(*) FROM users WHERE role='member' AND active=0 AND locked=0").fetchone()[0]
        member_link = f'<a href="/account/approve">Quản lý nhân sự{count_badge(pending, "tài khoản chờ duyệt")}</a>'
    chat_count = count_badge(chat_unread(db, username), 'cuộc trò chuyện có tin mới')
    shortcuts = ''.join(
        f'<a class="account-utility" href="{href}"><span class="account-utility-icon" aria-hidden="true">{symbol}</span>'
        f'<span class="account-utility-text"><strong>{label}</strong><small>{description}</small></span></a>'
        for href, symbol, label, description in (
            ('/leave', '▦', 'Nghỉ phép', 'Nộp đơn và xem kết quả'),
            (ADVANCE_URL, '₫', 'Ứng lương', 'Gửi đề xuất và theo dõi'),
            (QUEUE_URL, '✓', 'Bàn làm việc', 'Xem các việc cần xử lý'),
        )
    )
    feedback_role = 'alert' if status >= 400 else 'status'
    feedback = f'<p class="account-feedback" role="{feedback_role}">{escape(message)}</p>' if message else ''
    editing_password = ' open' if password_error == username else ''
    token = escape(csrf)
    timeline = feed_markup(db, username, csrf, embedded=True, error=community_error, draft=draft)
    return f"""<div class="account-page account-home">{feedback}
<p class="account-feedback" role="alert" data-profile-image-error hidden></p>
<section class="account-hero account-profile" aria-labelledby="account-name">{cover}
<div class="account-profile-bar">{portrait}
<div class="account-profile-identity"><h1 id="account-name">{escape(display_name)}</h1><p>@{escape(username)}</p>
<div class="account-profile-context">{context}</div></div></div>
<nav class="account-profile-nav" aria-label="Tài khoản và cộng đồng">
<a href="/community">Bản tin</a><a href="{CHAT_URL}">Tin nhắn{chat_count}</a>
<a href="/people/{escape(username)}">Hồ sơ của tôi</a><a href="#account-settings">Cài đặt</a>{member_link}</nav></section>
<div class="account-home-layout">
<aside class="account-home-side" aria-label="Tiện ích và cài đặt">
<section class="account-shortcuts" id="account-utilities" aria-labelledby="account-utility-heading">
<h2 id="account-utility-heading">Tiện ích</h2><div class="account-utility-list">{shortcuts}</div></section>
<details class="account-preferences"{editing_password}><summary>Cài đặt tài khoản</summary>
<div class="account-preferences-body" id="account-settings">
<details{editing_password}><summary>Đổi mật khẩu</summary>
<form method="post" action="/account/password"><input type="hidden" name="csrf" value="{token}">
<label>Mật khẩu hiện tại<input type="password" name="current_password" autocomplete="current-password" required maxlength="200"></label>
{PASSWORD_FIELDS}<button>Đổi mật khẩu</button></form></details>
<form class="account-logout" method="post" action="/logout"><input type="hidden" name="csrf" value="{token}">
<button>Đăng xuất</button></form></div></details></aside>{timeline}</div></div>
<script defer src="/profile-images.js"></script>"""
