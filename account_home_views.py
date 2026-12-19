from datetime import datetime, timedelta, timezone
import storage_views
from html import escape
from pathlib import Path
import time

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


BACKUP_STATUS = Path('/var/lib/life-gift-erp-backup')


def backup_status():
    """Read only timestamps from systemd. The web process cannot open backup files."""
    try:
        attempt = (BACKUP_STATUS / 'attempt').stat().st_mtime
    except OSError:
        return '<p>Chưa có thông tin sao lưu. Kiểm tra dịch vụ sao lưu trên VPS.</p>'
    try:
        success = (BACKUP_STATUS / 'success').stat().st_mtime
    except OSError:
        success = 0
    now = time.time()
    if attempt > success:
        try:
            finished = (BACKUP_STATUS / 'finished').stat().st_mtime
        except OSError:
            finished = 0
        if finished >= attempt or now - attempt > 7200:
            state = 'Sao lưu chưa thành công. Kiểm tra nhật ký trên VPS.'
        else:
            state = 'Chưa xác nhận lần chạy mới nhất'
    elif now - success > 26 * 3600:
        state = 'Quá 26 giờ chưa có bản mới'
    else:
        state = 'Đã sao lưu và khôi phục thử'
    detail = 'Chưa có lần thành công.'
    if success:
        when = datetime.fromtimestamp(success, timezone(timedelta(hours=7)))
        detail = f'Lần thành công gần nhất lúc {when:%H:%M ngày %d/%m/%Y} (giờ Việt Nam).'
    return f'<strong>{state}</strong><p>{detail}</p><small>Bản sao nằm trên cùng VPS. Cần lưu dự phòng bên ngoài.</small>'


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
    backup = ''
    if role == 'admin':
        backup = f'<section class="account-shortcuts"><h2>Sao lưu mã hóa</h2>{backup_status()}</section>'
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
<button>Đăng xuất</button></form></div></details>{storage_views.indicator(db, user, detail=True)}{backup}</aside>{timeline}</div></div>
<script defer src="/profile-images.js"></script>"""
