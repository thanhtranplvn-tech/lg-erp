from html import escape
from urllib.parse import urlencode
import unicodedata

from auth import DEPARTMENTS, members


GROUPS = {
    DEPARTMENTS['management']: ['reports'],
    DEPARTMENTS['sales']: ['crm', 'sales'],
    DEPARTMENTS['production']: ['production'],
    DEPARTMENTS['planning']: ['purchasing', 'warehouse', 'delivery'],
    DEPARTMENTS['qa']: ['qa'],
    DEPARTMENTS['qc']: ['qc'],
    DEPARTMENTS['finance-hr']: ['hr', 'finance'],
    DEPARTMENTS['maintenance']: ['maintenance'],
    DEPARTMENTS['rnd']: ['rnd'],
    DEPARTMENTS['design']: ['design'],
    DEPARTMENTS['ra']: ['ra'],
    'Công cụ dùng chung': ['tasks', 'assistant'],
}

# Sample records use the same project and lot references across modules.
MODULES = {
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
    'assistant': ('Trợ lý AI', 'AI', 'Xem câu hỏi mẫu và hồ sơ ERP dùng làm căn cứ.', [('AI-001', 'Đơn nào có nguy cơ trễ vì BB1?', 'Đơn DP Tâm Đan · Chờ khách phản hồi nhãn', 'Chờ duyệt'), ('AI-002', 'Lô nào QC đã trả nhưng QA còn việc?', 'Lô TP-026 · QC-048 chờ rà soát QA', 'Chờ duyệt')]),
}


def department_cards(allowed):
    cards = []
    for group, keys in GROUPS.items():
        links = []
        for key in keys:
            if key not in allowed:
                continue
            label, icon, _, _ = MODULES[key]
            path = '/crm' if key == 'crm' else f'/module/{key}'
            links.append(f'<a class="shortcut" href="{path}"><span class="kpi-icon">{icon}</span>{label}<span>→</span></a>')
        if links:
            cards.append(f'<div class="department-card"><h3>{escape(group)}</h3>{"".join(links)}</div>')
    return f'<div class="shortcut-grid">{"".join(cards)}</div>' if cards else '<p>Quản trị viên chưa cấp quyền truy cập phân hệ.</p>'


def workspace(active, title, content, allowed=None):
    allowed = MODULES if allowed is None else allowed
    links = []
    for group, keys in GROUPS.items():
        keys = [key for key in keys if key in allowed]
        if not keys:
            continue
        links.append(f'<p class="nav-group">{escape(group)}</p>')
        for key in keys:
            label, icon, _, _ = MODULES[key]
            path = '/crm' if key == 'crm' else f'/module/{key}'
            current = ' aria-current="page"' if key == active else ''
            links.append(f'<a href="{path}"{current}><span>{icon}</span>{label}</a>')
    current = ' aria-current="page"' if active == 'home' else ''
    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · Life Gift ERP</title><link rel="stylesheet" href="/style.css"></head>
<body class="erp"><aside class="sidebar"><a class="identity" href="/">
<span class="brand-logo"><img src="/life-gift-logo.jpg" alt="Life Gift Pharmaceuticals Việt Nam"></span></a>
<nav aria-label="Phân hệ"><a href="/"{current}><span>TH</span>Tổng quan điều hành</a>{''.join(links)}</nav></aside>
<div class="erp-body"><div class="topbar"><a href="/">Life Gift ERP</a><a href="/account">Tài khoản</a></div>
<main class="erp-main">{content}</main></div></body></html>"""


def overview(db, allowed=None):
    allowed = MODULES if allowed is None else allowed
    departments = department_cards(allowed)
    if not (MODULES.keys() - {'design'}).issubset(allowed):
        return workspace('home', 'Tổng quan điều hành', f'<h1>Tổng quan điều hành</h1><section><h2>Phân hệ được cấp quyền</h2>{departments}</section>', allowed)
    customers = db.execute('SELECT COUNT(*) FROM customers').fetchone()[0]
    opportunities = db.execute('SELECT COUNT(*) FROM opportunities').fetchone()[0]
    cards = [
        ('KH', 'Khách hàng', customers, '/crm#customers', 'Dữ liệu CRM'),
        ('CH', 'Cơ hội sản phẩm', opportunities, '/crm#pipeline', 'Dữ liệu CRM'),
        ('SX', 'Lệnh đang theo dõi', len(MODULES['production'][3]), '/module/production', 'Dữ liệu mẫu'),
        ('QC', 'Hồ sơ kiểm nghiệm', len(MODULES['qc'][3]), '/module/qc', 'Dữ liệu mẫu'),
    ]
    kpis = ''.join(f'<a class="kpi" href="{path}"><span class="kpi-icon">{icon}</span><small>{label}</small><b>{value:02}</b><span class="subtle">{source} →</span></a>' for icon, label, value, path, source in cards)
    stages = [('Chốt mẫu', 100), ('Hồ sơ & nhãn', 75), ('Vật tư & bao bì', 50), ('Sản xuất', 25), ('Giao hàng', 0)]
    bars = ''.join(f'<div class="progress-row"><span>{name}</span><progress value="{value}" max="100" aria-label="{name}"></progress><b>{value}%</b></div>' for name, value in stages)
    priorities = ''.join(
        f'<a class="priority" href="/module/{module}"><span class="kpi-icon">{icon}</span><span><b>{title}</b><small>{detail}</small></span><span>→</span></a>'
        for module, icon, title, detail in [
            ('ra', 'RA', 'Chốt nhãn BB1', 'DP Tâm Đan · Đang chờ khách phản hồi'),
            ('qa', 'QA', 'Rà soát hồ sơ lô TP-026', 'Be Life · QC đã trả kết quả'),
            ('finance', 'TC', 'Đối chiếu cọc mẫu', 'DP Tâm Đan · Chờ Kế toán xác nhận'),
        ]
    )
    workflow = ''.join(
        f'<a href="{path}"><strong>{label}</strong><small>{detail}</small></a>'
        for path, label, detail in [
            ('/crm', 'Tiếp nhận', 'Yêu cầu gia công'),
            ('/module/rnd', 'Phát triển', 'Công thức và vòng mẫu'),
            ('/module/ra', 'Hồ sơ & nhãn', 'Phiên bản phê duyệt'),
            ('/module/production', 'Sản xuất', 'Vật tư, dây chuyền và lô'),
            ('/module/qc', 'Kiểm nghiệm QC', 'Mẫu và kết quả kiểm nghiệm'),
            ('/module/qa', 'Đảm bảo QA', 'Rà soát và duyệt xuất xưởng'),
            ('/module/delivery', 'Giao hàng', 'Theo dõi từng đợt'),
        ]
    )
    return workspace('home', 'Tổng quan điều hành', f"""
<div class="hero"><div class="hero-copy"><p>LIFE GIFT PHARMACEUTICALS VIỆT NAM</p><h1>Tổng quan điều hành</h1>
<p>Theo dõi hoạt động nghiên cứu, sản xuất và kiểm soát chất lượng theo từng đơn gia công.</p>
<div class="hero-actions"><a href="/module/production">Kế hoạch sản xuất <span aria-hidden="true">→</span></a>
<a href="/crm">Khách hàng & CRM</a></div></div>
<nav class="hero-stations" aria-label="Nghiên cứu, sản xuất và kiểm nghiệm">
<a href="/module/rnd"><span class="station-icon">R&amp;D</span><span><strong>Phát triển công thức</strong><small>Phiên bản và vòng mẫu</small></span><span aria-hidden="true">↗</span></a>
<a href="/module/production"><span class="station-icon">SX</span><span><strong>Vận hành nhà máy</strong><small>Dây chuyền và hồ sơ lô</small></span><span aria-hidden="true">↗</span></a>
<a href="/module/qc"><span class="station-icon">QC</span><span><strong>Kiểm nghiệm</strong><small>Mẫu và kết quả kiểm nghiệm</small></span><span aria-hidden="true">↗</span></a>
<a href="/module/qa"><span class="station-icon">QA</span><span><strong>Đảm bảo chất lượng</strong><small>Rà soát và duyệt xuất xưởng</small></span><span aria-hidden="true">↗</span></a>
</nav></div>
<div class="kpi-grid">{kpis}</div>
<section class="panel workflow"><h2>Quy trình đơn gia công</h2><nav aria-label="Các bước đơn gia công">{workflow}</nav></section>
<div class="dashboard-grid">
<section class="panel"><div class="panel-heading"><div><h2>Tiến độ lô sản xuất</h2><p>Be Life · <code>TP-026</code></p></div><span class="tag">Dữ liệu mẫu</span></div>{bars}
<a class="panel-link" href="/module/production">Xem kế hoạch sản xuất →</a></section>
<section class="panel"><div class="panel-heading"><div><h2>Việc cần xử lý</h2><p>Chờ phản hồi hoặc phê duyệt</p></div><span class="tag">Dữ liệu mẫu</span></div>{priorities}</section></div>
<section class="panel modules"><h2>Phân hệ theo phòng ban</h2>{departments}</section>""", allowed)


def employee_directory(db, query, department, allowed):
    def search_key(value):
        normalized = unicodedata.normalize('NFD', value.casefold().replace('đ', 'd'))
        return ''.join(char for char in normalized if not unicodedata.combining(char))

    query = query.strip()[:120]
    departments = {'': 'Tất cả phòng ban', **DEPARTMENTS, 'unassigned': 'Chưa phân phòng'}
    department = department if department in departments else ''
    rows = [
        (username, name, division, position)
        for username, name, division, position, _, active in members(db)
        if active
    ]
    term = search_key(query)
    matches = [
        (username, name, division, position)
        for username, name, division, position in rows
        if (not department or department == (division or 'unassigned'))
        and term in search_key(f'{name} {username}')
    ]
    choices = ''.join(
        f'<option value="{key}"{" selected" if key == department else ""}>{escape(label)}</option>'
        for key, label in departments.items()
    )
    records = ''.join(
        f'<tr><th scope="row">{escape(name or username)}</th><td>{escape(username)}</td>'
        f'<td>{escape(DEPARTMENTS.get(division, "Chưa phân phòng"))}</td><td>{escape(position or "Chưa cập nhật")}</td></tr>'
        for username, name, division, position in matches
    )
    empty = 'Không tìm thấy nhân viên phù hợp.' if rows else 'Chưa có tài khoản nhân viên đã kích hoạt.'
    listing = f"""<div class="directory-scroll"><table class="directory-table">
<thead><tr><th scope="col">Họ và tên</th><th scope="col">Tên đăng nhập / mã NV</th>
<th scope="col">Phòng ban</th><th scope="col">Chức danh</th></tr></thead>
<tbody>{records}</tbody></table></div>""" if matches else f'<p>{empty}</p>'
    return workspace('hr', 'Nhân sự', f"""
<a class="back-link" href="/">← Tổng quan</a><h1>Nhân sự</h1>
<section class="panel"><div class="panel-heading"><h2>Danh sách nhân viên</h2>
<span class="tag">{len(matches)} / {len(rows)} nhân viên</span></div>
<form class="directory-filter" method="get" action="/module/hr">
<label>Họ tên hoặc mã nhân viên<input name="q" value="{escape(query)}" maxlength="120"></label>
<label>Phòng ban<select name="department">{choices}</select></label>
<button>Lọc danh sách</button><a href="/module/hr">Xóa bộ lọc</a></form>
{listing}</section>""", allowed)


def module_page(key, selected, allowed=None):
    title, _, description, rows = MODULES[key]
    states = ['Tất cả', 'Chờ duyệt', 'Đang xử lý', 'Đã xác nhận']
    if selected not in states:
        selected = states[0]
    current = ' aria-current="true"'
    filters = ''.join(
        f'<a class="tag" href="?{urlencode({"status": state})}"{current if selected == state else ""}>{state}</a>'
        for state in states
    )
    records = ''.join(
        f'<details class="record"><summary><span>{code}</span><strong>{name}</strong><span class="tag">{status}</span></summary><p>{detail}</p></details>'
        for code, name, detail, status in rows if selected == states[0] or selected == status
    )
    return workspace(key, title, f"""
<a class="back-link" href="/">← Tổng quan</a><h1>{title}</h1><p class="subtle">{description}</p>
<section class="panel"><div class="panel-heading"><h2>Hồ sơ minh họa</h2><span class="tag">Dữ liệu mẫu</span></div>
<div class="filters" aria-label="Lọc theo trạng thái">{filters}</div>
{records or '<p>Không có hồ sơ mẫu ở trạng thái này.</p>'}</section>""", allowed)
