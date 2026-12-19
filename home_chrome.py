from datetime import date
from html import escape


SLOGAN = 'Kết nối sức mạnh nội sinh'


def deadline_label(value):
    if not value:
        return 'Chưa có hạn'
    try:
        return date.fromisoformat(value).strftime('%d/%m/%Y')
    except ValueError:
        return escape(value)


GLYPHS = {
    'book-open': '<path d="M12 6C9 4 6 4 2 5v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14M5 9h3m8 0h3"/>',
    'video-play': '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="M10 9v6l5-3z"/>',
    'bookmark': '<path d="M6 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16l-6-4z"/>',
    'home': '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
    'briefcase': '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18m-11 0v2h4v-2"/>',
    'bell': '<path d="M18 8a6 6 0 1 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0"/>',
    'menu': '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    'user-edit': '<circle cx="10" cy="7" r="4"/><path d="M2.5 21v-1a5 5 0 0 1 5-5h4m1 6 1-4 6-6a1.8 1.8 0 0 1 2.5 2.5l-6 6-3 1.5Z"/>',
    'user': '<circle cx="12" cy="7" r="4"/><path d="M4 21v-1a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v1"/>',
    'users': '<path d="M15 21v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2m14-6a4 4 0 0 1 4 4v2M16 3a4 4 0 0 1 0 8"/><circle cx="9" cy="7" r="4"/>',
    'factory': '<path d="M3 21V10l6 3V9l6 4V3h4l2 10v8zM7 17h1m4 0h1m4 0h1"/>',
    'shield': '<path d="M12 22s7-3 7-9V5l-7-3-7 3v8c0 6 7 9 7 9z"/><path d="m9 12 2 2 4-4"/>',
    'flask': '<path d="M9 3h6m-5 0v6l-6 10a1.4 1.4 0 0 0 1.3 2h13.4a1.4 1.4 0 0 0 1.3-2L14 9V3M7.5 14h9"/>',
    'wallet': '<path d="M20 8V6a2 2 0 0 0-2-2H6a3 3 0 0 0 0 6h14a1 1 0 0 1 1 1v7a2 2 0 0 1-2 2H6a3 3 0 0 1-3-3V7m14 8h.01"/>',
    'chart': '<path d="M3 3v18h18M8 16v-4m5 4V9m5 7V5"/>',
    'clipboard': '<rect x="5" y="5" width="14" height="16" rx="2"/><rect x="9" y="3" width="6" height="4" rx="1" fill="var(--home-icon-fill, white)"/><path d="M9 12h6m-6 4h6"/>',
    'clock': '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    'alert': '<path d="M10.3 4.7 3 18a1.5 1.5 0 0 0 1.3 2.2h15.4A1.5 1.5 0 0 0 21 18L13.7 4.7a2 2 0 0 0-3.4 0ZM12 9v4m0 3h.01"/>',
    'box': '<path d="m12 3 9 5-9 5-9-5zm9 5v8l-9 5-9-5V8m9 5v8M7.5 5.5l9 5"/>',
    'calendar': '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-13 5h3m3 0h2"/>',
    'arrow-right': '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    'arrow-up-right': '<path d="M6 18 18 6m-9 0h9v9"/>',
    'pin': '<path d="m15 3 6 6-3 1-3.5 3.5v3L12 19l-7-7 2.5-2.5h3L14 6zM8.5 15.5 3 21"/>',
    'search': '<circle cx="10.5" cy="10.5" r="6.8"/><path d="m16 16 5 5"/>',
    'paperclip': '<path d="M21 11 12 20a6 6 0 0 1-8.5-8.5l9-9a4 4 0 0 1 5.7 5.7l-9 9a2 2 0 0 1-2.8-2.8l8.4-8.4"/>',
    'link': '<path d="M10 13a5 5 0 0 0 7 .3l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7-.3l-3 3a5 5 0 0 0 7 7l2-2"/>',
    'send': '<path d="m3 3 18 9-18 9 3-9-3-9Zm3 9h15"/>',
    'smile': '<circle cx="12" cy="12" r="9.5"/><path d="M8 14a4.5 4.5 0 0 0 8 0M8.5 9h.1m6.8 0h.1"/>',
    'chat': '<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5H4l1.5-4A8.5 8.5 0 1 1 21 11.5Z"/><path d="M8 10h8m-8 4h5"/>',
    'filter': '<path d="M4 7h7m4 0h5M4 17h3m4 0h9"/><circle cx="13" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'file': '<path d="M7 3h7l5 5v12a1 1 0 0 1-1 1H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zm7 0v5h5M9 13h6m-6 4h6"/>',
    'truck': '<path d="M3 6h12v11H3zm12 4h3l3 4v3h-6"/><circle cx="7" cy="18" r="2"/><circle cx="17" cy="18" r="2"/>',
    'layers': '<path d="m12 3 9 5-9 5-9-5zm9 9-9 5-9-5m18 4-9 5-9-5"/>',
    'more': '<path d="M5 12h.01m7 0h.01m7 0h.01" stroke-width="2.8"/>',
}
AREA_GLYPHS = {
    'Hồ sơ và đào tạo': 'book-open',
    'Kinh doanh': 'briefcase', 'Sản xuất và cung ứng': 'factory', 'Chất lượng': 'shield',
    'Phát triển sản phẩm': 'flask', 'Tài chính và nhân sự': 'users', 'Điều hành': 'chart',
}


def home_icon(name, extra=''):
    glyph = GLYPHS[name]
    selector = escape(f'erp-home-icon {extra}'.strip(), quote=True)
    return (
        f'<svg class="{selector}" width="24" height="24" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true" focusable="false">{glyph}</svg>'
    )


def home_header(queue_url, area_links, assignment_allowed, active, title, launcher, breadcrumb=''):
    def current(tab):
        return ' aria-current="page"' if active == tab else ''

    heading = 'Trang chủ' if active == 'home' else escape(title)
    context = breadcrumb or f'<span class="topbar-brand">{heading}</span>'
    assignment = (
        f'<a class="assignment-link erp-home-desktop-assignment" href="/workplace#assign-task">'
        f'{home_icon("plus")}<span>Giao việc</span></a>' if assignment_allowed else ''
    )
    drawer_assignment = (
        f'<a href="/workplace#assign-task">{home_icon("plus")}<span>Giao việc</span></a>'
        if assignment_allowed else ''
    )
    return f'''<header class="topbar erp-home-topbar">
{context}
<a class="erp-home-mobile-brand" href="/" aria-label="Life Gift ERP · Về trang chủ">
<img src="/life-gift-icon.svg" alt="" width="34" height="34">
<span class="mobile-wordmark"><strong>LIFE GIFT ERP</strong><small>{SLOGAN}</small></span></a>
<div class="erp-home-actions">{assignment}
<nav class="erp-home-command-nav" aria-label="Điều hướng nhanh">
<a class="erp-home-tab erp-home-tab-start" href="/"{current('home')}>{home_icon("home")}<span>Trang chủ</span></a>
<a class="erp-home-tab" href="{queue_url}"{current('queue')}>{home_icon("briefcase")}<span>Bàn làm việc</span></a>
<a class="erp-home-tab erp-home-tab-notices" href="/notifications#notification-updates"{current('notifications')}>{home_icon("bell")}<span>Thông báo</span><span id="notification-badge" hidden></span></a>
<details class="erp-home-drawer">
<summary class="erp-home-tab">{home_icon("menu")}<span>Danh mục</span></summary>
<section class="erp-home-drawer-panel" aria-label="Danh mục phân hệ">
<h2>Danh mục</h2>{drawer_assignment}{area_links}</section>
</details></nav>{launcher}
<a class="erp-home-account" href="/account"{current('account')}>{home_icon("user")}<span>Tài khoản</span></a></div>
</header>'''
