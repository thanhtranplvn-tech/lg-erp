import json
from collections import Counter
from html import escape
from urllib.parse import urlencode
import unicodedata

from file_views import attachment_links, batch_upload
from document_submissions import URL as SIGNING_URL
from records import research_people
import delivery_requests
from operations import FOCUS, report_rows, report_scope, work_items
from daily_queue_views import QUEUE_URL
from home_chrome import AREA_GLYPHS, SLOGAN, deadline_label, home_header, home_icon
from products import stock, today
from auth import DEPARTMENTS, members, user_departments
from workplace import task_list, TASK_STATES
from records import EXTENSIONS, MODULE_FIELDS, PHASES, STATES, RA_PHASES, RA_STATES
from quality import TITLE as QUALITY_TITLE, URL as QUALITY_URL
from quality_incidents import TITLE as INCIDENT_TITLE, URL as INCIDENT_URL


GROUPS = {
    DEPARTMENTS['management']: ['reports'],
    DEPARTMENTS['sales']: ['crm', 'sales', 'orders'],
    DEPARTMENTS['production']: ['production'],
    DEPARTMENTS['planning']: ['purchasing', 'warehouse', 'delivery'],
    DEPARTMENTS['qa']: ['qa'],
    DEPARTMENTS['qc']: ['qc'],
    DEPARTMENTS['finance-hr']: ['hr', 'finance'],
    DEPARTMENTS['maintenance']: ['maintenance'],
    DEPARTMENTS['rnd']: ['rnd'],
    DEPARTMENTS['design']: ['design'],
    DEPARTMENTS['ra']: ['ra'],
    'Sản phẩm thương hiệu': ['products'],
}

# Sample records use the same project and lot references across modules.
MODULES = {
    'orders': ('Hồ sơ đơn gia công', 'GC', '', []),
    'products': ('Sản phẩm Life Gift', 'SP', '', []),
    'crm': ('Khách hàng & CRM', 'KH', '', []),
    'sales': ('Báo giá & hợp đồng', 'KD', 'Theo dõi báo giá, hợp đồng và các đợt cọc.', [('BG-018', 'Báo giá BB1 · DP Tâm Đan', 'Bản 02 · Đơn trong nước', 'Chờ duyệt'), ('HD-006', 'Đơn hàng Be Life', 'Đặt lại · 5.000 hộp', 'Đã xác nhận')]),
    'rnd': ('Nghiên cứu & phát triển', 'RD', 'Theo dõi tiếp nhận, vòng mẫu và phiên bản công thức.', [('RD-014', 'Mẫu siro thảo mộc', 'DP Tâm Đan · Vòng mẫu 2', 'Đang xử lý'), ('RD-015', 'Viên nang Be Life', 'Công thức CT-03', 'Đã xác nhận')]),
    'design': ('Thiết kế bao bì', 'TK', 'Theo dõi bản thiết kế, phiên bản chỉnh sửa và bàn giao cho RA.', [('TK-021', 'Thiết kế bao bì BB1', 'DP Tâm Đan · Bản 03 · Chờ góp ý RA', 'Chờ duyệt')]),
    'ra': ('Hồ sơ & nhãn RA', 'RA', 'Theo dõi hồ sơ công bố, phiên bản nhãn và phê duyệt in.', [('RA-021', 'Nhãn BB1 · DP Tâm Đan', 'Bản 03 · Chờ phản hồi khách', 'Chờ duyệt'), ('RA-022', 'Nhãn BB2 · Be Life', 'Bản 02 · Đã phát hành', 'Đã xác nhận')]),
    'purchasing': ('Kế hoạch & mua hàng', 'VT', 'Theo dõi yêu cầu mua, nhà cung cấp và tiến độ nhận hàng.', [('PO-032', 'Đặt in bao bì BB2', 'Be Life · 5.000 hộp · RA-022', 'Đang xử lý'), ('PO-033', 'Nguyên liệu thảo mộc', '25 kg · Đã nhận 15 kg', 'Đang xử lý')]),
    'warehouse': ('Kho & vật tư', 'KO', 'Theo dõi vị trí, lô vật tư và tồn dành cho khách.', [('NL-2408', 'Nguyên liệu lô NL-2408', 'Kho A · 15 kg dành cho Be Life', 'Đã xác nhận'), ('BB-0302', 'Bao bì BB2', 'Kho B · 5.000 hộp', 'Chờ duyệt')]),
    'production': ('Kế hoạch sản xuất', 'SX', 'Theo dõi lịch dây chuyền, lệnh và lô sản xuất.', [('LSX-026', 'Viên nang Be Life', 'Lô TP-026 · Chuyền 02 · 5.000 hộp', 'Đang xử lý'), ('LSX-027', 'Siro DP Tâm Đan', 'Chờ nhãn RA-021 · Chuyền 01', 'Chờ duyệt')]),
    'qa': ('QA – Đảm bảo chất lượng', 'QA', 'Rà soát hồ sơ lô, sai lệch và quyết định xuất xưởng.', [('QA-026', 'Rà soát hồ sơ lô TP-026', 'Đã nhận kết quả QC-048 · Chờ rà soát hồ sơ', 'Chờ duyệt')]),
    'qc': ('QC – Kiểm tra chất lượng', 'QC', 'Quản lý mẫu, chỉ tiêu và kết quả kiểm nghiệm.', [('QC-048', 'Kiểm nghiệm lô TP-026', 'Kết quả đạt · Đã chuyển QA', 'Đã xác nhận'), ('QC-049', 'Kiểm nghiệm bao bì BB-0302', 'Mẫu bao bì đầu vào', 'Đang xử lý')]),
    'maintenance': ('Cơ điện & bảo trì', 'CD', 'Theo dõi sự cố thiết bị, bảo trì và xác nhận vận hành.', [('BT-012', 'Bảo trì máy đóng nang', 'Chuyền 02 · Liên quan LSX-026', 'Đang xử lý'), ('BT-013', 'Kiểm tra máy dán nhãn', 'Chuyền 01 · Kiểm tra định kỳ', 'Đã xác nhận')]),
    'delivery': ('Giao hàng', 'GH', 'Theo dõi đợt giao, lô xuất và ngày đã cam kết.', [('GH-008', 'Giao Be Life đợt 1', 'Lô TP-026 · 2.500 hộp', 'Chờ duyệt'), ('GH-009', 'Giao nội địa DP Tâm Đan', 'Chờ xác nhận lịch từ Kinh doanh', 'Đang xử lý')]),
    'finance': ('Tài chính & công nợ', 'TC', 'Theo dõi khoản thu, cọc, công nợ và đối chiếu chứng từ.', [('PT-019', 'Cọc mẫu DP Tâm Đan', '5.000.000 ₫ · Chờ đối chiếu', 'Chờ duyệt'), ('PT-020', 'Cọc sản xuất Be Life', '30.000.000 ₫ · HD-006', 'Đã xác nhận')]),
    'hr': ('Nhân sự', 'NS', '', []),
    'tasks': ('Công việc & thông báo', 'CV', 'Theo dõi việc được giao, người cần xử lý và hạn phản hồi.', [('CV-024', 'Chốt bản in BB1', 'RA · Liên quan RA-021', 'Chờ duyệt'), ('CV-025', 'Đối chiếu cọc mẫu', 'Kế toán · Liên quan PT-019', 'Đang xử lý')]),
    'reports': ('Báo cáo điều hành', 'BC', 'Xem các báo cáo mẫu liên phòng.', [('BC-001', 'Bảng sản xuất tháng', 'Theo sản phẩm, lệnh và mốc giao', 'Đã xác nhận'), ('BC-002', 'Công nợ đến hạn', 'Theo khách hàng và hợp đồng', 'Đã xác nhận')]),
    'assistant': ('Trợ lý thông minh', 'AI', 'Hỏi đáp và tra cứu thông tin công khai.', []),
}

NAV_GROUP_LABELS = {
    DEPARTMENTS['management']: 'Ban Tổng giám đốc',
    DEPARTMENTS['planning']: 'Phòng Kế hoạch vật tư và Kho',
    DEPARTMENTS['qa']: 'Phòng Đảm bảo chất lượng',
    DEPARTMENTS['qc']: 'Phòng Kiểm tra chất lượng',
    DEPARTMENTS['rnd']: 'Nghiên cứu và Phát triển',
    DEPARTMENTS['ra']: 'Hồ sơ pháp lý và nhãn',
}
NAV_MODULE_LABELS = {
    'crm': 'Quản lý khách hàng',
    'delivery': 'Lịch sử giao hàng',
    'ra': 'Hồ sơ pháp lý và nhãn',
    'qa': 'Đảm bảo chất lượng',
    'qc': 'Kiểm tra chất lượng',
    'assistant': 'Trợ lý thông minh',
    'tasks': 'Bàn làm việc',
}

NAV_AREAS = {
    'Kinh doanh': ('crm', 'web-leads', 'sales', 'quote-register', 'sales-followup', 'customer-pos', 'orders', 'sales-rewards'),
    'Sản xuất và cung ứng': ('plan-tracker', 'new-plan', 'manufacturing-orders', 'production',
                            'purchasing', 'warehouse', 'delivery-approval', 'delivery', 'maintenance'),
    'Chất lượng': ('quality-lots', 'quality-incidents', 'qa', 'qc'),
    'Phát triển sản phẩm': ('rnd', 'research-rewards', 'design', 'ra', 'products'),
    'Tài chính và nhân sự': ('finance', 'hr'),
    'Hồ sơ và đào tạo': ('submissions', 'legal-library', 'training'),
    'Điều hành': ('executive-reports',),
}
NAV_SHORTCUTS = {
    'research-rewards': ('/research/rewards', 'KPI nghiên cứu'),
    'sales-rewards': ('/sales/rewards', 'KPI và thu nhập'),
    'web-leads': ('/crm/web-leads', 'Khách từ website'),
    'sales-followup': ('/sales/follow-up', 'Theo dõi sau báo giá'),
    'quote-register': ('/quotations', 'Yêu cầu báo giá'),
    'legal-library': ('/records/legal-documents', 'Thư viện hồ sơ doanh nghiệp'),
    'training': ('/records/training', 'Lịch đào tạo'),
    'submissions': (SIGNING_URL, 'Trình hồ sơ'),
    'delivery-approval': ('/deliveries', 'Điều phối và duyệt giao hàng'),
    'executive-reports': ('/module/reports', 'Báo cáo điều hành'),
    'quality-lots': (QUALITY_URL, QUALITY_TITLE),
    'quality-incidents': (INCIDENT_URL, INCIDENT_TITLE),
    'customer-pos': ('/records/customer-pos', 'Đơn bán hàng'),
    'manufacturing-orders': ('/records/manufacturing-orders', 'Lệnh sản xuất'),
    'plan-tracker': ('/production-plans', 'Kế hoạch sản xuất liên phòng'),
    'new-plan': ('/production-plans/new', 'Lập kế hoạch sản xuất'),
}


def module_link(key, active='', css=''):
    if key in NAV_SHORTCUTS:
        path, label = NAV_SHORTCUTS[key]
    else:
        label = NAV_MODULE_LABELS.get(key, MODULES[key][0]).replace(' & ', ' và ')
        path = {'crm': '/crm', 'tasks': '/workplace', 'orders': '/orders'}.get(key, f'/module/{key}')
    current = ' aria-current="page"' if key == active else ''
    class_name = f' class="{css}"' if css else ''
    icon = home_icon('chat') if css == 'nav-assistant' else ''
    return f'<a{class_name} href="{path}"{current}>{icon}{escape(label)}</a>'


def department_cards(allowed):
    cards = []
    for group, keys in GROUPS.items():
        links = [module_link(key, css='shortcut') for key in keys if key in allowed]
        if links:
            label = escape(NAV_GROUP_LABELS.get(group, group))
            cards.append(f'<section class="department-card" id="department-{keys[0]}"><h2>{label}</h2>{"".join(links)}</section>')
    return f'<div class="shortcut-grid">{"".join(cards)}</div>' if cards else '<p>Quản trị viên chưa cấp quyền truy cập phân hệ.</p>'


def department_directory(allowed):
    return workspace('departments', 'Phân hệ theo phòng ban', f"""
<header class="page-intro"><h1>Phân hệ theo phòng ban</h1>
<p>Chọn phân hệ để mở hồ sơ và xử lý công việc.</p></header>
{department_cards(allowed)}""", allowed)


def workspace(active, title, content, allowed=None, *, planning_navigation=False, executive_planning=False,
              assignment_navigation=True):
    allowed = MODULES if allowed is None else allowed
    is_home = active == 'home'
    assignment_allowed = assignment_navigation and 'tasks' in allowed
    links = []
    group_location = ''
    menu = set(allowed)
    menu.update(('training', 'submissions'))
    if planning_navigation or executive_planning:
        menu.add('plan-tracker')
    if planning_navigation:
        menu.add('new-plan')
    for group, keys in NAV_AREAS.items():
        keys = [key for key in keys if key in menu]
        if not keys:
            continue
        title_label = escape(group)
        children = ''.join(module_link(key, active) for key in keys)
        opened = ' open' if active in keys or (active == 'home' and 'new-plan' in keys) else ''
        if active in keys:
            section = next((modules[0] for modules in GROUPS.values() if active in modules), '')
            group_location = (f'<a href="/departments#department-{section}">{title_label}</a>' if section else
                              f'<span>{title_label}</span>')
        nav_label = f'{home_icon(AREA_GLYPHS[group])}<span>{title_label}</span>'
        links.append(f'<details class="nav-section"{opened}><summary>{nav_label}</summary><div>{children}</div></details>')
    current = ' aria-current="page"' if is_home else ''
    directory_current = ' aria-current="page"' if active == 'departments' else ''
    directory_open = ' open' if active == 'departments' else ''
    directory_label = f'{home_icon("more")}<span>Xem thêm</span>'
    directory = (f'<details class="nav-section nav-directory"{directory_open}><summary>{directory_label}</summary>'
                 f'<div><a href="/departments"{directory_current}>Phân hệ theo phòng ban</a></div></details>')
    assistant_link = module_link('assistant', active, 'nav-assistant') if 'assistant' in allowed else ''
    show_assistant = assistant_link and active != 'assistant'
    launcher = (f"""<button type="button" hidden id="assistant-launcher" title="Mở trợ lý thông minh"
aria-label="Mở trợ lý thông minh" aria-controls="assistant-dock" aria-haspopup="dialog" aria-expanded="false">{home_icon("chat")}</button>""" if show_assistant else '')
    assistant_dock = ("""<dialog id="assistant-dock" aria-label="Trợ lý thông minh"></dialog>
<script defer src="/assistant.js"></script>""" if show_assistant else '')
    area_links = ''.join(links) + assistant_link + directory
    home_label = f'{home_icon("home")}<span>Trang chủ</span>'
    navigation = (f'<nav aria-label="Điều hướng phân hệ"><a class="nav-home" href="/"{current}>{home_label}</a>'
                  f'{area_links}</nav>')
    location = group_location or '<a href="/">Tổng quan điều hành</a>'
    breadcrumb = (f'<nav class="erp-breadcrumb" aria-label="Vị trí hiện tại">{location}'
                  f'<span aria-hidden="true">/</span><span aria-current="page">{escape(title)}</span></nav>') if active != 'home' else ''
    current_tab = 'queue' if active == 'tasks' and not assignment_navigation else active
    header = home_header(QUEUE_URL, area_links, assignment_allowed, current_tab, title, launcher, breadcrumb)
    desk_styles = '<link rel="stylesheet" href="/desk-polish.css">' if is_home or current_tab == 'queue' else ''
    sheet = 'home' if is_home else 'workspace'
    main_styles = f'<link rel="stylesheet" href="/{sheet}.css"><link rel="stylesheet" href="/home-chrome.css">'
    if active == 'factory-controls':
        main_styles += '<link rel="stylesheet" href="/factory.css">'
    if active == 'web-leads':
        main_styles += '<link rel="stylesheet" href="/web-leads.css">'
    if active == 'sales-followup':
        main_styles += '<link rel="stylesheet" href="/sales-followup.css">'
    if active in ('tasks', 'customer-pos', 'plan-tracker'):
        main_styles += '<link rel="stylesheet" href="/work-updates.css">'
    if active == 'executive-reports' and 'class="br-page"' in content:
        main_styles += '<link rel="stylesheet" href="/ceo-brief.css">'
    if active in ('sales-rewards','research-rewards'):
        main_styles += '<link rel="stylesheet" href="/sales-rewards.css">'
    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{escape(title)} · Life Gift ERP</title>
<link rel="icon" type="image/svg+xml" sizes="any" href="/life-gift-icon.svg">
<link rel="stylesheet" href="/style.css">{main_styles}
<link rel="stylesheet" href="/ui.css"><link rel="stylesheet" href="/workflow.css">{desk_styles}
{'<link rel="stylesheet" href="/daily-brief.css">' if is_home or current_tab == 'queue' else ''}
<script defer src="/ui.js"></script>
<script defer src="/notifications.js"></script><script defer src="/catalog-search.js"></script><script defer src="/attachment-picker.js"></script><script defer src="/erp-dates.js"></script></head>
<body class="erp{' erp-home' if is_home else ''}"><a class="skip-link" href="#main-content">Đến nội dung chính</a>
<aside class="sidebar erp-home-sidebar"><a class="identity" href="/" aria-label="Life Gift ERP · Về tổng quan">
<img class="identity-mark" src="/life-gift-icon.svg" alt="" width="44" height="44">
<span class="identity-wordmark"><strong>LIFE GIFT <span>ERP</span></strong><small>{SLOGAN}</small></span></a>
<div class="desktop-navigation">{navigation}</div></aside>
<div class="erp-body">{header}
<main class="erp-main" id="main-content" tabindex="-1">{breadcrumb}{content}</main></div>{assistant_dock}</body></html>"""


def operations_table(rows, current):
    if not rows:
        return '<p class="operations-empty">Không có hồ sơ phù hợp với bộ lọc.</p>'
    entries = []
    for item in rows:
        label = NAV_MODULE_LABELS.get(item.module, MODULES[item.module][0])
        owner = item.owner or 'Chưa phân công'
        due = item.due or 'Chưa có hạn'
        overdue = bool(not item.closed and item.due and item.due < current)
        entries.append(f"""<tr><th scope="row"><a href="{item.path}">{escape(item.title)}</a>
<small>{escape(label)} · {escape(item.stage or 'Chưa có giai đoạn')}</small></th>
<td>{escape(owner)}</td><td><span class="{'deadline-late' if overdue else ''}">{escape(due)}</span></td>
<td><span class="tag">{escape(item.status)}</span></td>
<td><progress value="{item.progress or 0}" max="100" aria-label="Tiến độ"></progress> {item.progress or 0}%</td></tr>""")
    return f"""<div class="directory-scroll"><table class="directory-table operations-table">
<thead><tr><th scope="col">Hồ sơ</th><th scope="col">Phụ trách</th><th scope="col">Hạn xử lý</th>
<th scope="col">Trạng thái</th><th scope="col">Tiến độ</th></tr></thead>
<tbody>{''.join(entries)}</tbody></table></div>"""


def product_alerts(db, keys):
    if 'products' not in keys:
        return ''
    rows = [item for item in stock(db) if item[7] or item[9]]
    items = ''.join(
        f'<li><a href="/module/products?sku={row[0]}">{escape(row[1])} · {escape(row[2])}</a>'
        f'<small>{escape(" · ".join(text for value, text in ((row[7], f"Thiếu {row[7]:,}"), (row[9], f"Gần hết hạn {row[9]:,}")) if value))}</small></li>'
        for row in rows[:4]
    )
    listing = f'<ul class="dashboard-alerts">{items}</ul>' if items else '<p class="operations-empty">Chưa có cảnh báo thiếu tồn hoặc gần hết hạn.</p>'
    return f'<section class="panel dashboard-business"><div class="panel-heading"><h2>Cảnh báo tồn sản phẩm Life Gift</h2><a href="/module/products">Xem tồn kho →</a></div>{listing}</section>'


def department_chart(groups, scope, items, current):
    summary = []
    for name, modules in groups.items():
        if scope and scope != name:
            continue
        stats, _ = report_rows([item for item in items if item.module in modules], current, 'all')
        if stats['overdue'] or stats['approval']:
            summary.append((name, stats['overdue'], stats['approval']))
    summary.sort(key=lambda row: (-row[1], -row[2], row[0]))
    maximum = max((max(overdue, pending) for _, overdue, pending in summary), default=1)
    rows = ''.join(
        f'<li><a href="?{urlencode({"scope": name, "focus": "active"})}#operations-list">{escape(NAV_GROUP_LABELS.get(name, name))}</a>'
        f'<div class="chart-pair"><progress class="chart-overdue" value="{overdue}" max="{maximum}" aria-label="Quá hạn"></progress><span>{overdue}</span>'
        f'<progress class="chart-approval" value="{pending}" max="{maximum}" aria-label="Chờ duyệt"></progress><span>{pending}</span></div></li>'
        for name, overdue, pending in summary[:6]
    )
    chart = f'<div class="chart-legend"><span>Quá hạn</span><span>Chờ duyệt</span></div><ul class="department-chart">{rows}</ul>' if rows else '<p class="operations-empty">Chưa có hồ sơ quá hạn hoặc chờ duyệt.</p>'
    return f'<section class="panel dashboard-chart"><h2>Áp lực theo phòng ban</h2>{chart}</section>'


def priority_items(rows, current):
    if not rows:
        return '<p class="operations-empty">Không có hồ sơ phù hợp với bộ lọc.</p>'
    cards = []
    for item in rows:
        overdue = not item.closed and item.due and item.due < current
        state = 'Quá hạn' if overdue else item.status
        tone = ' overdue-pill' if overdue else ' approval-pill' if item.status == 'Chờ duyệt' else ''
        label = NAV_MODULE_LABELS.get(item.module, MODULES[item.module][0])
        cards.append(f"""<li><a class="priority-item" href="{item.path}">
<span><strong>{escape(item.title)}</strong><small>{escape(label)} · {escape(item.owner or 'Chưa phân công')}</small></span>
<span class="priority-deadline"><span class="tag{tone}">{escape(state)}</span><small>{escape(item.due or 'Chưa có hạn')}</small></span>
</a></li>""")
    return f'<ul class="dashboard-priority">{"".join(cards)}</ul>'


def manufacturing_summary(items, keys):
    stages = (
        ('Phát triển mẫu', 'rnd'), ('Hồ sơ và nhãn', 'ra'), ('Chuẩn bị vật tư', 'purchasing'),
        ('Sản xuất', 'production'), ('Kiểm nghiệm', 'qc'), ('Giao hàng', 'delivery'),
    )
    rows = []
    for stage, module in stages:
        if module not in keys:
            continue
        count = sum(item.module == module and (item.stage == stage or module == 'ra') and not item.closed for item in items)
        rows.append(f'<a href="/module/{module}"><strong>{count}</strong><span>{stage}</span></a>')
    if not rows and 'orders' not in keys:
        return ''
    link = '<a href="/orders">Mở hồ sơ đơn →</a>' if 'orders' in keys else ''
    detail = f'<p class="subtle">Hồ sơ đang theo dõi theo giai đoạn</p><div class="dashboard-stages">{"".join(rows)}</div>' if rows else ''
    return f'<section class="panel dashboard-business"><div class="panel-heading"><h2>Gia công theo đơn</h2>{link}</div>{detail}</section>'


def overview(db, allowed=None, scope='', focus='active', *, decision_panels='', pipeline_panel='', daily_cards='',
             training_panel='', planning_navigation=False, executive_planning=False):
    allowed = MODULES if allowed is None else allowed
    groups, scope, keys = report_scope(GROUPS, allowed, scope)
    focus = focus if focus in FOCUS else 'active'
    current = today()
    items = work_items(db, keys)
    counts, rows = report_rows(items, current, focus)
    scope_options = ''.join(
        f'<option value="{escape(name)}"{" selected" if name == scope else ""}>{escape(NAV_GROUP_LABELS.get(name, name) or "Tất cả phòng ban")}</option>'
        for name in ('', *groups)
    )
    focus_options = ''.join(
        f'<option value="{key}"{" selected" if key == focus else ""}>{label}</option>'
        for key, label in FOCUS.items()
    )
    cards = ''.join(
        f'<a class="decision-card decision-{key}" href="?{urlencode({"scope": scope, "focus": key})}#operations-list"'
        f'{" aria-current=true" if key == focus else ""}><span>{FOCUS[key]}</span><strong>{counts[key]:,}</strong></a>'
        for key in ('overdue', 'approval', 'soon', 'active')
    )
    visible = rows[:6]
    shown = f'{FOCUS[focus]} · {len(rows):,} hồ sơ'
    expanded = f'<details class="panel dashboard-report"><summary>Xem báo cáo chi tiết ({len(rows):,})</summary>{operations_table(rows, current)}</details>' if rows else ''
    monitoring = department_chart(groups, scope, items, current) + manufacturing_summary(items, keys) + product_alerts(db, keys)
    return workspace('home', 'Tổng quan điều hành', f"""
<div class="dashboard-home">
<header class="operations-heading dashboard-heading"><h1>Tổng quan điều hành</h1>
<a href="/workplace/queue">Chờ tôi xử lý <span aria-hidden="true">→</span></a></header>
{daily_cards}
{training_panel}
<div class="dashboard-split dashboard-decisions">{decision_panels}</div>
{pipeline_panel}
<section class="panel dashboard-filters" id="operations-list"><div class="panel-heading"><div><h2>Hồ sơ vận hành theo phòng</h2>
<p>{shown}</p></div><form class="operations-filter" method="get" action="/#operations-list">
<select name="scope" aria-label="Phòng ban">{scope_options}</select>
<select name="focus" aria-label="Nhóm hồ sơ">{focus_options}</select><button>Lọc</button></form></div>
<div class="decision-grid dashboard-kpis" aria-label="Chỉ số hồ sơ vận hành">{cards}</div>
{priority_items(visible, current)}</section>
<div class="dashboard-monitoring" aria-label="Theo dõi vận hành">{monitoring}</div>
{expanded}
</div>
""", allowed, planning_navigation=planning_navigation, executive_planning=executive_planning)


def employee_directory(db, query, department, allowed, *, leave_visible=False):
    def search_key(value):
        normalized = unicodedata.normalize('NFD', value.casefold().replace('đ', 'd'))
        return ''.join(char for char in normalized if not unicodedata.combining(char))

    query = query.strip()[:120]
    departments = {'': 'Tất cả phòng ban', **DEPARTMENTS, 'unassigned': 'Chưa phân phòng'}
    show_all = department == 'all'
    department = department if department in departments else ''
    show_results = bool(query or department or show_all)
    rows = [
        (username, name, division, position)
        for username, name, division, position, _, active in members(db)
        if active
    ]
    counts = Counter(division or 'unassigned' for _, _, division, _ in rows)
    term = search_key(query)
    matches = [
        (username, name, division, position)
        for username, name, division, position in rows
        if (not department or department == (division or 'unassigned'))
        and term in search_key(f'{name} {username}')
    ] if show_results else []
    choices = ''.join(
        f'<option value="{key or "all"}"{" selected" if key == department else ""}>{escape(label)}</option>'
        for key, label in departments.items()
    )
    records, mobile_cards = [], []
    for username, name, division, position in matches:
        display_name = name or username
        initials = ''.join(part[0] for part in display_name.split()[-2:]).upper()
        person = (f'<div class="hr-person"><span class="hr-avatar" aria-hidden="true">{escape(initials)}</span>'
                  f'<span><strong>{escape(display_name)}</strong><small>{escape(username)}</small></span></div>')
        team = escape(DEPARTMENTS.get(division, 'Chưa phân phòng'))
        job = escape(position or 'Chưa cập nhật')
        records.append(f'<tr><th scope="row">{person}</th><td><span class="hr-team">{team}</span></td><td>{job}</td></tr>')
        mobile_cards.append(f'<li>{person}<div class="hr-employee-meta"><span class="hr-team">{team}</span>'
                            f'<span>{job}</span></div></li>')
    empty = 'Không tìm thấy nhân viên phù hợp.' if rows else 'Chưa có tài khoản nhân viên đã kích hoạt.'
    listing = f"""<div class="directory-scroll hr-table" tabindex="0" role="region" aria-label="Bảng danh sách nhân viên">
<table class="directory-table"><thead><tr><th scope="col">Nhân viên / Tên đăng nhập</th>
<th scope="col">Phòng ban</th><th scope="col">Chức danh</th></tr></thead>
<tbody>{''.join(records)}</tbody></table></div>
<ul class="hr-cards" aria-label="Danh sách nhân viên">{''.join(mobile_cards)}</ul>""" if matches else (
        f'<p class="hr-empty">{empty}</p>'
    )
    if show_results:
        link = '<a href="/module/hr#hr-directory">← Về danh sách phòng ban</a>'
        subtitle = f'{escape(departments[department])} · {len(matches)} nhân viên'
        listing = f'<h3>{subtitle}</h3>{listing}'
    else:
        link = '<a href="/module/hr?department=all#hr-directory">Xem tất cả nhân viên →</a>'
        teams = ''.join(
            f'<a href="/module/hr?department={key}#hr-directory"><span>{escape(label)}</span>'
            f'<span class="hr-team" aria-label="{counts[key]} nhân viên">{counts[key]}</span>'
            f'{home_icon("arrow-right")}</a>'
            for key, label in departments.items() if counts[key]
        )
        if teams:
            listing = f'<h3>Tra cứu theo phòng ban</h3><nav class="hr-teams" aria-label="Chọn phòng ban">{teams}</nav>'
    leave_link = (f'<a class="hr-action" href="/leave/schedule">{home_icon("calendar")}'
                  '<span><strong>Lịch nghỉ phép</strong><small>Xem ai đang nghỉ theo ngày</small></span>'
                  f'{home_icon("arrow-right")}</a>') if leave_visible else ''
    return workspace('hr', 'Nhân sự', f"""
<div class="hr-page">
<header class="operations-heading hr-heading"><div><h1>Nhân sự</h1>
<p>Danh bạ và nghỉ phép</p></div><span class="hr-total">{home_icon("users")}{len(rows)} nhân viên đang hoạt động</span></header>
<div class="hr-actions">{leave_link}<a class="hr-action" href="/leave">{home_icon("clipboard")}
<span><strong>Đơn nghỉ phép</strong><small>Nộp đơn và theo dõi phê duyệt</small></span>{home_icon("arrow-right")}</a></div>
<section class="panel hr-directory" id="hr-directory"><div class="panel-heading"><h2>Danh bạ nhân viên</h2>{link}</div>
<form class="directory-filter hr-filters" method="get" action="/module/hr#hr-directory">
<label>Họ tên hoặc tên đăng nhập<input type="search" name="q" value="{escape(query)}" maxlength="120" placeholder="Có thể nhập không dấu"></label>
<label>Phòng ban<select name="department">{choices}</select></label>
<button aria-label="Tìm nhân viên">{home_icon("search")}<span>Tìm nhân viên</span></button></form>
{listing}</section></div>""", allowed)


def research_fields(db, customer='', owner=''):
    people = research_people(db)
    if owner and owner not in people:
        people[owner] = owner + ' · Đang phụ trách'
    owners = ''.join(f'<option value="{escape(username)}"{" selected" if username == owner else ""}>{escape(name)}</option>'
                     for username,name in people.items())
    customers = ''.join(f'<option value="{identity}"{" selected" if str(identity) == str(customer) else ""}>'
                        f'KH-{identity:06d} · {escape(name)}</option>'
                        for identity,name in db.execute('SELECT id,name FROM customers ORDER BY name,id'))
    return (f'<label>Mã khách hàng từ CRM<select name="customer_id"><option value="">Không gắn khách hàng</option>{customers}</select></label>',
            f'<label>Người phụ trách<select name="owner"><option value="">Chưa phân công</option>{owners}</select></label>')


def ra_owner(db, owner='', *, legacy=False):
    people = research_people(db, 'ra')
    if legacy and owner and owner not in people:
        people[owner] = owner + ' · Tên cũ, cần kiểm tra'
    options = ''.join(f'<option value="{escape(name)}"{" selected" if owner == name else ""}>{escape(label)}</option>'
                      for name, label in people.items())
    hint = ('Chọn tài khoản RA để báo cho người được giao.' if people else
            'Chưa có tài khoản RA đủ quyền. Liên hệ quản trị viên để bổ sung.')
    return (f'<label>Người phụ trách<select name="owner"><option value="">Chưa phân công</option>{options}</select>'
            f'<small class="subtle">{hint}</small></label>')


def work_fields(stage=None, status=None, progress=None, owner=None, due=None, *, owner_control='', ra=False):
    def choices(values, selected):
        if ra and selected and selected not in values:
            values = (*values, selected)
        return ''.join(f'<option{" selected" if value == selected else ""}>{escape(value)}</option>' for value in values)

    owner_control = owner_control or f'<label>Người phụ trách<input name="owner" maxlength="120" value="{escape(owner or "")}"></label>'
    return f"""<div class="profile-fields">
<label>Giai đoạn<select name="stage">{choices(RA_PHASES if ra else PHASES, stage)}</select></label>
<label>Trạng thái<select name="status">{choices(RA_STATES if ra else STATES, status)}</select></label>
<label>Tiến độ (%)<input type="number" name="progress" min="0" max="100" required value="{progress or 0}"></label>
{owner_control}
<label>Hạn xử lý<input type="date" name="due_date" value="{escape(due or '')}"></label>
</div>"""


def department_fields(module, attributes=None):
    attributes = attributes or {}
    if module == 'ra':
        labels = MODULE_FIELDS[module]
        return f"""<div class="ra-details">
<label>Hồ sơ<input name="extra_0" value="{escape(attributes.get(labels[0], ''))}" maxlength="200"
placeholder="Công bố sản phẩm, công văn thay đổi…"></label>
<label>Phiên bản nhãn BB1 / BB2<input name="extra_1" value="{escape(attributes.get(labels[1], ''))}" maxlength="200"></label>
<label>Mốc nộp / phê duyệt<input name="extra_2" value="{escape(attributes.get(labels[2], ''))}" maxlength="200"></label>
</div><p class="subtle">Chọn trạng thái Hoàn thành để kết thúc hồ sơ và ghi nhận 100% tiến độ.</p>"""
    return ''.join(
        f'<label>{escape(label)}<input name="extra_{index}" value="{escape(attributes.get(label, ""))}" maxlength="200"></label>'
        for index, label in enumerate(MODULE_FIELDS.get(module, ()))
    )


def module_page(db, key, selected, allowed, csrf, error='', *, quotation_role='', production_plan_role='',
                research=(), request_created=False, values=None, crm_research=False, show_examples=True):
    values = values or {}
    title, _, description, _ = MODULES[key]
    states = ['Tất cả', *(RA_STATES if key == 'ra' else STATES)]
    if selected not in states:
        selected = states[0]
    current = ' aria-current="true"'
    browsing = {'view': 'saved'} if key == 'reports' and not show_examples else {}
    filters = ''.join(
        f'<a class="tag" href="?{urlencode(dict(browsing, status=state))}"{current if selected == state else ""}>{state}</a>'
        for state in states
    )
    people = research_people(db, key) if key in ('rnd', 'ra') else {}
    rows = db.execute("""
        SELECT id, code, title, status, progress, kind, stage, owner, due_date FROM work_records
        WHERE module = ? AND (? = 'Tất cả' OR status = ?) AND (? OR kind<>'demo')
        ORDER BY CASE kind WHEN 'live' THEN 0 WHEN 'historical' THEN 1 ELSE 2 END, id
    """, (key, selected, selected, show_examples))
    records = ''.join(
        f'<a class="work-row" href="/records/{key}/{identity}"><span>{escape(code or f"HS-{identity:04d}")}</span>'
        f'<span><strong>{escape(name)}</strong><small>{escape(stage or "Chưa có giai đoạn")} · '
        f'{escape(people.get(owner, owner) or "Chưa phân công")} · {deadline_label(due)}</small></span>'
        f'<span class="tag" data-state="{escape(status)}">{escape(status)}'
        + (f' · {progress}%' if progress is not None else '')
        + (' · Mẫu' if kind == 'demo' else ' · Lịch sử' if kind == 'historical' else '') + '</span></a>'
        for identity, code, name, status, progress, kind, stage, owner, due in rows
    )
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    primary = ''
    shortcuts = []
    if quotation_role and key in ('sales', 'purchasing', 'warehouse', 'reports', 'finance'):
        shortcuts.append(('/quotations', 'Theo dõi yêu cầu báo giá'))
        if key == 'sales' and quotation_role in ('sales', 'admin'):
            primary = f'<a class="module-primary" href="/quotations/new">{home_icon("plus")}Tạo yêu cầu báo giá</a>'
    if production_plan_role and key in ('production', 'reports', 'purchasing', 'warehouse', 'delivery', 'rnd', 'ra',
                                        'design', 'qc', 'qa', 'sales', 'maintenance', 'finance'):
        shortcuts.append(('/production-plans', 'Kế hoạch sản xuất liên phòng'))
        if ((key == 'production' and production_plan_role in ('production', 'admin'))
                or (key in ('purchasing', 'warehouse') and production_plan_role in ('planning_lead', 'admin'))):
            shortcuts.append(('/production-plans/new', 'Lập kế hoạch sản xuất'))
    request_form = ''
    if 'delivery-approval' in allowed and key in ('sales','delivery','qa','finance','warehouse','purchasing'):
        shortcuts.append(('/deliveries', 'Điều phối và duyệt giao hàng'))
    if crm_research and key in ('rnd', 'sales', 'finance', 'reports'):
        shortcuts.append(('/records/research-requests', 'Yêu cầu nghiên cứu từ CRM'))
    if key == 'rnd' and 'research-rewards' in allowed:
        shortcuts.append(('/research/rewards', 'KPI nghiên cứu'))
    upload = batch_upload('Tài liệu đính kèm', removable=key == 'sales') if key in ('rnd', 'sales') else ''
    if key == 'ra':
        upload = batch_upload('Đính kèm hồ sơ', removable=True)
    if key == 'rnd' and 'request' in research:
        request_form = f"""<details class="action-panel"{' open' if error else ''}><summary>Tạo yêu cầu nghiên cứu</summary>
<form method="post" action="/records/rnd" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="research_request">
<label>Tên yêu cầu<input name="title" maxlength="180" required></label>
{upload}
<label>Mục tiêu và kết quả cần bàn giao (có thể ghi trong tệp)<textarea name="description" maxlength="4000"></textarea></label>
<label>Hạn phản hồi<input name="due" type="date" required></label>
<button>Gửi yêu cầu cho R&amp;D</button></form></details>"""
    form_label = {'rnd': 'Tạo kế hoạch nghiên cứu', 'sales': 'Tạo hồ sơ hợp đồng hoặc đặt cọc'}.get(key, 'Tạo hồ sơ')
    encoding = ' enctype="multipart/form-data"' if upload else ''
    customer, owner_control = research_fields(db, values.get('customer_id', ''), '') if key == 'rnd' and 'plan' in research else ('', '')
    extra_values = None
    if key == 'ra':
        owner_control = ra_owner(db, values.get('owner'))
        extra_values = {name: values.get(f'extra_{index}', '') for index, name in enumerate(MODULE_FIELDS[key])}
    project_label = 'Mã dự án' if key == 'rnd' else 'Mã dự án / khách hàng liên quan'
    create_form = f"""<details class="action-panel"{' open' if error else ''}><summary>{form_label}</summary><form method="post" action="/records/{key}"{encoding}>
<input type="hidden" name="csrf" value="{csrf}">
<label>Tên hồ sơ<input name="title" maxlength="180" required value="{escape(values.get('title', ''))}"></label>
{customer}<label>{project_label}<input name="project" maxlength="120" value="{escape(values.get('project', ''))}"></label>
{upload}
<label>Mô tả<textarea name="description" maxlength="2000" rows="3">{escape(values.get('description', ''))}</textarea></label>
{work_fields(values.get('stage'), values.get('status'), escape(values.get('progress', '')), due=escape(values.get('due_date', '')), owner_control=owner_control, ra=key == 'ra')}{department_fields(key, extra_values)}<button>{form_label}</button></form></details>""" if key != 'rnd' or 'plan' in research else ''
    if key == 'delivery':
        if 'tasks' in allowed:
            create_form = (f'<a class="crm-list-link" href="{delivery_requests.URL}">+ Tạo yêu cầu giao nhận</a>'
                           '<p>Chọn phòng hoặc người phụ trách để gửi thông báo. Theo dõi tại '
                           '<a href="/workplace/sent">Việc tôi đã giao</a>. Các hồ sơ cũ vẫn lưu bên dưới.</p>')
        else:
            create_form = ('<p>Tài khoản cần quyền Bàn làm việc để gửi thông báo. Hồ sơ ghi chép dưới đây '
                           'chỉ lưu thông tin.</p>' + create_form)
    sent = '<p role="status">Đã gửi yêu cầu nghiên cứu cho R&amp;D.</p>' if request_created else ''
    budget_links = ''
    if key == 'purchasing':
        budget_links = """<section class="panel purchase-hub"><div class="panel-heading"><h2>Thu mua và dự chi</h2>
<a class="crm-list-link" href="/purchase-budgets/new">Tạo hồ sơ dự chi</a></div>
<p><a href="/procurement-requests?queue=review">Đề xuất mua/sửa chờ tôi xử lý</a></p>
<div class="shortcut-grid">
<a class="shortcut" href="/purchase-budgets"><strong>Hồ sơ dự chi mua hàng</strong><span>Chi phí sau VAT và lịch hàng về theo nhà cung cấp.</span></a>
<div class="shortcut"><a href="/suppliers"><strong>Danh mục nhà cung cấp</strong></a><span>Tra mã và xem lịch sử dự chi.</span>
<a class="panel-link" href="/suppliers/new">+ Thêm nhà cung cấp</a></div>
<div class="shortcut"><a href="/purchase-materials"><strong>Danh mục vật tư</strong></a><span>Tra mã nguyên liệu, bao bì và đơn vị tính chuẩn.</span>
<a class="panel-link" href="/purchase-materials/new">+ Thêm vật tư</a>
<a class="panel-link" href="/purchase-materials/customer-stock">Vật tư khách lưu kho</a></div>
</div></section>"""
    elif key == 'finance':
        shortcuts.extend([
            ('/supplier-payments', 'Đề nghị thanh toán NCC'),
            ('/procurement-requests?queue=review', 'Đề xuất mua/sửa chờ tôi xử lý'),
            ('/purchase-budgets', 'Hồ sơ dự chi mua hàng'),
            ('/suppliers', 'Danh mục nhà cung cấp'),
            ('/purchase-materials', 'Danh mục vật tư'),
        ])
    elif key == 'warehouse':
        shortcuts.extend([
            ('/purchase-budgets', 'Nhận hàng theo dự chi'),
            ('/purchase-materials/customer-stock', 'Vật tư khách lưu kho'),
            ('/purchase-materials', 'Danh mục vật tư'),
        ])
    elif key == 'qa':
        shortcuts.append((INCIDENT_URL, INCIDENT_TITLE))
    links = ''.join(f'<a href="{escape(url)}">{escape(label)}</a>' for url, label in shortcuts)
    tools = f'<nav class="module-tools" aria-label="Nghiệp vụ liên quan">{links}</nav>' if links else ''
    signing = ''
    if key == 'sales' and 'sales' in allowed:
        signing = (f'<section class="panel"><div class="panel-heading"><h2>Hồ sơ trình ký</h2>'
                   f'<a class="crm-list-link" href="{SIGNING_URL}/new?kind=contract&amp;origin=sales">Trình ký hợp đồng</a></div>'
                   f'<p><a href="{SIGNING_URL}?box=mine">Hồ sơ tôi trình</a></p></section>')
    intro = 'Tài liệu và hồ sơ đã lưu.' if browsing else description
    back = '<a class="back-link" href="/module/reports">← Báo cáo điều hành</a>' if browsing else ''
    active = 'executive-reports' if browsing else key
    return workspace(active, title, f"""
<header class="page-intro module-heading"><div>{back}<h1>{title}</h1><p>{intro}</p></div>{primary}</header>
{tools}{budget_links}{signing}
<section class="panel module-register"><div class="panel-heading"><h2>Hồ sơ</h2>
<a href="/procurement-requests/new">+ Đề xuất mua/sửa</a></div>{notice}{sent}{request_form}{create_form}
<div class="filters" aria-label="Lọc theo trạng thái">{filters}</div>
<div class="record-results">{records or '<p>Không có hồ sơ ở trạng thái này.</p>'}</div></section>""", allowed,
                     planning_navigation=production_plan_role in ('planning_lead', 'admin'),
                     executive_planning=production_plan_role == 'management')


def record_page(db, key, record, csrf, allowed, error='', *, controls='', user=None):
    identity, code, title, description, stage, status, progress, owner, due, kind, project, source_url, raw_attributes = record
    attributes = json.loads(raw_attributes)
    detail_fields = ''.join(
        f'<div><dt>{"Hồ sơ" if key == "ra" and label == "Loại hồ sơ" else escape(label)}</dt><dd>{escape(attributes.get(label) or "Chưa cập nhật")}</dd></div>'
        for label in MODULE_FIELDS.get(key, ()) if attributes.get(label)
    )
    updates = db.execute("""
        SELECT id, author, created_at, note, stage, status, progress, owner, due_date, file_name
        FROM work_updates WHERE record_id = ? ORDER BY id DESC
    """, (identity,))
    extras = {}
    if key in ('rnd', 'sales', 'ra'):
        for update_id, file_id, name in db.execute("""
            SELECT f.update_id,f.id,f.name FROM work_update_files f JOIN work_updates u ON u.id=f.update_id
            WHERE u.record_id=? ORDER BY f.id
        """, (identity,)):
            extras.setdefault(update_id, []).append(attachment_links(f'/records/{key}/{identity}/attachments/{file_id}', name))
    history = []
    people = research_people(db, key) if key in ('rnd', 'ra') else {}
    for update, author, timestamp, note, phase, state, percent, assigned, deadline, filename in updates:
        download = attachment_links(f'/records/{key}/{identity}/files/{update}', filename) if filename else ''
        download += ''.join(extras.get(update, ()))
        history.append(f"""<li><strong>{escape(author)} · {escape(timestamp.replace('T', ' ').replace('+00:00', ' UTC'))}</strong>
<span>{escape(phase)} · {escape(state)} · {percent}%</span>
<span>{escape(people.get(assigned, assigned) or 'Chưa phân công')} · {deadline_label(deadline)}</span>
<p class="record-text">{escape(note)}</p>{download}</li>""")
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    badges = {'demo': 'Dữ liệu mẫu', 'historical': 'Dữ liệu lịch sử'}
    marker = f'<span class="tag">{badges[kind]}</span>' if kind in badges else ''
    source = f'<p><a href="{escape(source_url)}">Mở bảng nguồn</a></p>' if source_url else ''
    related = ''
    if project:
        related = ''.join(
            f'<li><a href="/records/{module}/{number}">{escape(label)}</a>'
            f'<span>{escape(phase or "Chưa phân giai đoạn")} · {escape(state)}</span></li>'
            for number, module, label, phase, state in db.execute("""
                SELECT id, module, title, stage, status FROM work_records
                WHERE project = ? AND kind = ? AND id != ? ORDER BY id
            """, (project, kind, identity))
            if module in allowed
        )
    related_section = f'<details class="panel"><summary>Hồ sơ cùng dự án</summary><ul>{related}</ul></details>' if related else ''
    customer_control = owner_control = customer_fact = ''
    owner_label = 'Người phụ trách'
    if key == 'ra':
        owner_control = ra_owner(db, owner, legacy=True)
        if kind == 'live' and user:
            import ceo_ra
            controls += ceo_ra.record_links(db, identity, user, allowed)
    if key == 'delivery' and kind == 'live' and 'tasks' in allowed and user:
        task = delivery_requests.linked_task(db, identity)
        owner_label = 'Tên ghi trong hồ sơ cũ'
        owner_control = '<span>Phân công và tiếp nhận trên Bàn làm việc.</span>'
        if task:
            teams = None if user[1] == 'admin' else user_departments(user)
            visible = task_list(db, teams, task, actor=user[0])
            if visible:
                _, _, _, _, team, deadline, state, _, assignee, _ = visible[0]
                controls += (f'<p class="delivery-note">{TASK_STATES[state]} · '
                             f'{escape(assignee or DEPARTMENTS[team])} · Hạn {escape(deadline)}</p>'
                             f'<a class="crm-list-link" href="/workplace/{task}">Xem tiến độ giao nhận</a>')
            else:
                controls += '<p>Hồ sơ đã được phân công. Chỉ các bên có quyền mới xem được công việc.</p>'
        else:
            controls += (f'<p>Hồ sơ chưa được gửi đến người nhận trên Bàn làm việc.</p><a class="crm-list-link" '
                         f'href="{delivery_requests.URL}?record={identity}">Phân công và thông báo</a>')
    if key == 'rnd':
        link = db.execute("""SELECT c.id,c.name FROM research_customers r JOIN customers c ON c.id=r.customer_id
                             WHERE r.record_id=?""", (identity,)).fetchone()
        customer_control, owner_control = research_fields(db, link[0] if link else '', owner)
        if link:
            customer_fact = f'<div><dt>Khách hàng CRM</dt><dd>KH-{link[0]:06d} · {escape(link[1])}</dd></div>'
    upload = batch_upload(removable=key == 'sales') if key in ('rnd', 'sales') else (
        f'<label>Tệp đính kèm (tối đa 10 MB)<input type="file" name="attachment" accept="{",".join(sorted(EXTENSIONS))}"></label>'
    )
    if key == 'ra':
        upload = batch_upload('Đính kèm hồ sơ', removable=True)
    signing = (f'<p><a class="button secondary" href="{SIGNING_URL}/new?kind=contract&amp;origin=sales&amp;sales_record={identity}">'
               'Trình ký từ hồ sơ này</a></p>') if key == 'sales' and kind == 'live' else ''
    return workspace(key, title, f"""
<header class="page-intro record-heading-banner"><a class="back-link" href="/module/{key}">← {escape(MODULES[key][0])}</a>
<div class="section-lead"><h1>{escape(title)}</h1>{marker}</div></header>
<section class="panel"><div class="panel-heading record-heading"><h2>Thông tin hồ sơ</h2>
<nav aria-label="Thao tác hồ sơ"><a href="#record-history">Lịch sử và tệp</a>
<a class="button" href="#record-update">Cập nhật tiến độ</a></nav></div>
<dl class="profile-fields record-facts"><div><dt>Mã hồ sơ</dt><dd>{escape(code or f'HS-{identity:04d}')}</dd></div>
<div><dt>Dự án / khách hàng</dt><dd>{escape(project or 'Chưa cập nhật')}</dd></div>{customer_fact}
<div><dt>Giai đoạn</dt><dd>{escape(stage or 'Chưa cập nhật')}</dd></div>
<div><dt>Trạng thái / tiến độ</dt><dd>{escape(status)} · {str(progress) + '%' if progress is not None else 'Chưa cập nhật'}</dd></div>
<div><dt>{owner_label}</dt><dd>{escape(people.get(owner, owner) or 'Chưa phân công')}</dd></div>
<div><dt>Hạn xử lý</dt><dd>{deadline_label(due)}</dd></div>{detail_fields}</dl>
<p class="record-text">{escape(description or 'Chưa có mô tả.')}</p>{source}{signing}{controls}</section>
<details class="panel record-editor" id="record-update"{' open' if error else ''}><summary>Ghi báo cáo và cập nhật tiến độ</summary>{notice}
<form method="post" action="/records/{key}/{identity}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}">
{customer_control}{work_fields(stage, status, progress, owner, due, owner_control=owner_control, ra=key == 'ra')}{department_fields(key, attributes)}
<label>Nội dung báo cáo<textarea name="note" rows="4" required maxlength="4000" placeholder="Kết quả thực hiện, vướng mắc hoặc bước tiếp theo"></textarea></label>
{upload}
<button>Lưu cập nhật</button></form></details>
<section class="panel" id="record-history" tabindex="-1"><h2>Lịch sử diễn biến</h2><ul>{''.join(history) or '<li>Chưa có cập nhật.</li>'}</ul></section>
{related_section}
""", allowed)
