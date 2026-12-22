from collections import Counter
from html import escape

from account_home_views import PASSWORD_FIELDS
from account_removal import delete_link, same_name
from auth import DEPARTMENTS, members
from crm import search_text
from dashboard import MODULES
from member_permission_views import permission_inputs


DIRECTORY_URL = '/account/approve'
TABS = {'pending': 'Chờ duyệt', 'active': 'Đang hoạt động', 'create': 'Tạo tài khoản'}


def directory_tabs(view, counts):
    links = []
    for key, label in TABS.items():
        count = f' <span class="member-directory-count">{counts[key]}</span>' if key in counts else ''
        current = ' aria-current="page"' if key == view else ''
        links.append(f'<a href="{DIRECTORY_URL}?view={key}"{current}>{label}{count}</a>')
    return f'<nav class="member-directory-tabs" aria-label="Quản lý tài khoản">{"".join(links)}</nav>'


def directory_filter(view, phrase, department):
    options = ''.join(f'<option value="{key}"{" selected" if key == department else ""}>{escape(label)}</option>'
                      for key, label in DEPARTMENTS.items())
    clear = (f'<a href="{DIRECTORY_URL}?view={view}">Xóa bộ lọc</a>' if phrase or department else '')
    return f'''<form class="member-directory-filter" method="get" action="{DIRECTORY_URL}" aria-label="Tìm nhân sự">
<input type="hidden" name="view" value="{view}">
<label>Tìm nhân sự<input type="search" name="q" value="{escape(phrase)}" maxlength="120"
placeholder="Họ tên, tài khoản hoặc chức danh"></label>
<label>Phòng ban<select name="department"><option value="">Tất cả phòng ban</option>{options}</select></label>
<div class="member-directory-filter-actions"><button>Tìm</button>{clear}</div></form>'''


def requested_permissions(fields, extra_permissions):
    return {key for key in (*MODULES, *extra_permissions) if fields.get(f'allow_{key}') == '1'}


def member_item(row, csrf, profile_fields, modules_for, extra_permissions, *, expanded=False, reset=False, draft=None,
                return_filters=(), duplicate=False):
    username, employee, division, job, modules, active = row
    action = '/account/edit' if active else '/account/approve'
    label = 'Lưu thông tin và quyền' if active else 'Duyệt tài khoản'
    selected = set()
    if active:
        selected.update(modules_for(modules, division))
        selected.update(set(extra_permissions) & set((modules or '').split(',')))
    editor = (employee, division, job)
    if draft is not None:
        editor = tuple(draft.get(key, value) for key, value in zip(('full_name', 'department', 'position'), editor))
        selected = requested_permissions(draft, extra_permissions)
    subtitle = ' · '.join(escape(item) for item in (DEPARTMENTS.get(division, ''), job, username if employee else '') if item)
    heading = f'<strong>{escape(employee or username)}</strong>' + (f'<span>{subtitle}</span>' if subtitle else '')
    if duplicate:
        heading += '<small class="member-duplicate">Trùng họ tên</small>'
    remove = delete_link(username)
    username = escape(username)
    listing = ''.join(f'<input type="hidden" name="return_{key}" value="{escape(value)}">'
                      for key, value in return_filters if value) if active else ''
    reset_form = f'''<details{' open' if reset else ''}><summary>Đặt lại mật khẩu</summary>
<form method="post" action="/account/password/reset">
<input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="username" value="{username}">
{PASSWORD_FIELDS}<button>Đặt lại mật khẩu</button></form></details>''' if active else ''
    return f'''<li class="member-row"><details{' open' if expanded else ''}><summary>{heading}</summary>
<form method="post" action="{action}">
<input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="username" value="{username}">
{listing}{profile_fields(*editor)}{permission_inputs(selected, editor[1])}
<button>{label}</button></form>{reset_form}</details>{remove}</li>'''


def create_panel(csrf, profile_fields, extra_permissions, draft, *, import_open=False):
    fields = draft or {}
    full_name = fields.get('full_name', '')
    department = fields.get('department', '')
    position = fields.get('position', '')
    username = escape(fields.get('username', '')[:40])
    selected = requested_permissions(fields, extra_permissions)
    return f'''<section class="panel account-card member-directory-panel member-directory-create">
<h2>Tạo tài khoản thành viên</h2>
<form method="post" action="/account/members" autocomplete="off">
<input type="hidden" name="csrf" value="{csrf}">
{profile_fields(full_name, department, position)}
<label>Tên đăng nhập<input name="username" required maxlength="40" value="{username}"></label>
<label>Mật khẩu ban đầu<input type="password" name="password" required minlength="12" maxlength="200" autocomplete="new-password"></label>
{permission_inputs(selected, department)}<button>Tạo thành viên</button></form></section>
<section class="panel account-card member-directory-panel member-directory-import">
<details{' open' if import_open else ''}><summary>Nhập dữ liệu Drive</summary>
<form method="post" action="/records/import-drive" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}">
<label>Tệp dữ liệu CRM và roadmap (tối đa 10 MB)<input type="file" name="attachment" accept=".json" required></label>
<button>Nhập dữ liệu</button></form></details></section>'''


def member_page(db, csrf, *, profile_fields, modules_for, extra_permissions, query=None, message='', status=200,
                mode='', selected_member='', draft=None):
    query = query or {}
    csrf = escape(csrf)
    grouped = {'pending': [], 'active': []}
    rows = members(db)
    names = Counter(same_name(row[1]) for row in rows if row[1].strip())
    for row in rows:
        grouped['active' if row[-1] else 'pending'].append(row)
    counts = {key: len(rows) for key, rows in grouped.items()}
    requested = {'reset': 'active', 'import': 'create'}.get(mode, mode) or query.get('view', [''])[0]
    view = requested if requested in TABS else 'pending' if counts['pending'] else 'active'
    feedback = 'alert' if status >= 400 else 'status'
    notice = f'<p class="account-feedback" role="{feedback}">{escape(message)}</p>' if message else ''
    if view == 'create':
        content = create_panel(csrf, profile_fields, extra_permissions, draft, import_open=mode == 'import')
    else:
        phrase = query.get('q', [''])[0][:120].strip()
        department = query.get('department', [''])[0]
        if department not in DEPARTMENTS:
            department = ''
        terms = search_text(phrase).split()
        return_filters = (('q', phrase), ('department', department))
        entries = []
        for row in grouped[view]:
            username, employee, division, job, _, _ = row
            if department and department != division:
                continue
            searchable = search_text(' '.join((username, employee, job, DEPARTMENTS.get(division, ''))))
            if terms and not all(term in searchable for term in terms):
                continue
            focused = username == selected_member
            entry = member_item(row, csrf, profile_fields, modules_for, extra_permissions, expanded=focused,
                                reset=focused and mode == 'reset', draft=draft if focused else None,
                                return_filters=return_filters, duplicate=names[same_name(employee)] > 1)
            if focused:
                entries.insert(0, entry)
            else:
                entries.append(entry)
        heading = 'Đăng ký chờ duyệt' if view == 'pending' else 'Thành viên đã kích hoạt'
        empty = 'Không có nhân sự phù hợp.' if phrase or department else (
            'Không có đăng ký chờ duyệt.' if view == 'pending' else 'Chưa có thành viên.')
        items = ''.join(entries) or f'<li>{empty}</li>'
        content = f'''{directory_filter(view, phrase, department)}
<section class="panel account-card member-directory-panel"><div class="panel-heading"><h2>{heading}</h2>
<span class="member-directory-count">{len(entries)}</span></div>
<ul class="account-members member-directory-list">{items}</ul></section>'''
    return f'''<div class="account-admin member-directory">
<header class="page-intro member-directory-header"><a class="back-link" href="/account">← Tài khoản</a>
<div class="panel-heading"><h1>Quản lý nhân sự</h1><a href="/account/approve/access">Khóa tài khoản</a></div></header>
{notice}{directory_tabs(view, counts)}{content}</div>
<script defer src="/member-permissions.js"></script>'''
