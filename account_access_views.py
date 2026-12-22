from html import escape

from account_removal import delete_link
from auth import DEPARTMENTS
from crm import search_text
from discussion_views import discussion_time


ACCESS_URL = '/account/approve/access'
VIEWS = {'active': 'Đang hoạt động', 'locked': 'Đã khóa'}
ACTIONS = {'lock': 'Khóa tài khoản', 'restore': 'Mở khóa tài khoản'}


def access_history(db):
    history = {}
    for username, actor, action, reason, created in db.execute("""
        SELECT e.username,coalesce(nullif(u.full_name,''),e.actor),e.action,e.reason,e.created_at
        FROM account_lock_events e JOIN users u ON u.username=e.actor ORDER BY e.id DESC
    """):
        history.setdefault(username, []).append(
            f'<li>{ACTIONS[action]} · {escape(actor)} · {discussion_time(created)}'
            f'<p class="record-text">{escape(reason)}</p></li>'
        )
    return history


def account_access_page(db, user, csrf, *, view='active', query='', message='', status=200):
    if user[1] != 'admin':
        raise PermissionError
    view = view if view in VIEWS else 'active'
    query = query.strip()[:120]
    terms = search_text(query).split()
    locked = view == 'locked'
    action = 'restore' if locked else 'lock'
    label = ACTIONS[action]
    token = escape(csrf)
    tabs = ''.join(
        f'<a href="{ACCESS_URL}?view={key}"' + (' aria-current="page"' if key == view else '') + f'>{title}</a>'
        for key, title in VIEWS.items()
    )
    history = access_history(db)
    cards = []
    for username, name, department, position, role in db.execute("""
        SELECT username,full_name,department,position,role FROM users
        WHERE locked=? AND active=? AND username<>? ORDER BY full_name,username
    """, (locked, not locked, user[0])):
        details = [username, DEPARTMENTS.get(department, ''), position]
        if role == 'admin':
            details.append('Quản trị viên')
        subtitle = ' · '.join(item for item in details if item)
        searchable = search_text(f'{name} {subtitle}')
        if not all(term in searchable for term in terms):
            continue
        events = history.get(username, ())
        trail = f'<details><summary>Lịch sử ({len(events)})</summary><ol>{"".join(events)}</ol></details>' if events else ''
        remove = delete_link(username) if locked and role == 'member' else ''
        css = ' class="member-row"' if remove else ''
        cards.append(f'''<li{css}><details><summary><strong>{escape(name or username)}</strong><span>{escape(subtitle)}</span></summary>
<form method="post" action="{ACCESS_URL}">
<input type="hidden" name="csrf" value="{token}">
<input type="hidden" name="username" value="{escape(username)}">
<label>Lý do<textarea name="reason" maxlength="500" rows="2" required></textarea></label>
<button name="action" value="{action}">{label}</button></form>{trail}</details>{remove}</li>''')
    feedback = 'alert' if status >= 400 else 'status'
    notice = f'<p class="account-feedback" role="{feedback}">{escape(message)}</p>' if message else ''
    listing = ''.join(cards) or '<li>Không có tài khoản phù hợp.</li>'
    return f'''<div class="account-admin member-directory">
<header class="page-intro member-directory-header"><a class="back-link" href="/account/approve">← Quản lý nhân sự</a>
<h1>Khóa tài khoản</h1><p>Khi khóa, các phiên đăng nhập bị thu hồi và lịch sử công việc được giữ lại.</p></header>{notice}
<nav class="member-directory-tabs" aria-label="Trạng thái tài khoản">{tabs}</nav>
<form class="member-directory-filter" method="get" action="{ACCESS_URL}">
<input type="hidden" name="view" value="{view}">
<label>Tìm tài khoản<input name="q" type="search" maxlength="120" value="{escape(query)}"></label>
<div class="member-directory-filter-actions"><button>Tìm</button></div></form>
<section class="panel account-card member-directory-panel"><div class="panel-heading"><h2>{VIEWS[view]}</h2>
<span class="member-directory-count">{len(cards)}</span></div>
<ul class="account-members member-directory-list">{listing}</ul></section></div>'''
