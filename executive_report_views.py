from html import escape

import executive_reports as reports
from daily_queue_views import QUEUE_URL, decision_entries
from dashboard_actions import action_rows


PAGE_SIZE = 25


def money(amount):
    return f'{amount:,}'.replace(',', '.') + ' đ'


def display_day(value):
    return '/'.join(reversed(value.split('-'))) if value else 'Chưa ghi ngày'


def row_list(rows, empty='Không có hồ sơ theo bộ lọc này.'):
    if not rows:
        return f'<p class="operations-empty">{empty}</p>'
    items = []
    for row in rows:
        tone = 'alert' if set(row.groups) & {'risk', 'hold', 'due'} else 'settled' if set(row.groups) & {
            'release', 'paid', 'dispatch'
        } else 'open'
        detail = f'<small>{escape(row.detail)}</small>' if row.detail else ''
        amount = f'<strong>{money(row.amount)}</strong>' if row.amount else ''
        items.append(f"""<li><a class="exec-row" href="{escape(row.href)}">
<span class="exec-row-title"><small>{escape(row.origin)}</small><strong>{escape(row.title)}</strong>{detail}</span>
<span class="exec-row-data"><span class="exec-status exec-status-{tone}">{escape(row.status)}</span>
{amount}<small>{escape(row.day_label)} · {escape(display_day(row.day))}</small></span></a></li>""")
    return f'<ul class="exec-list">{"".join(items)}</ul>'


def section_links(sections, selected):
    tabs = []
    short = {'production': 'Sản xuất', 'quality': 'Chất lượng', 'sales': 'Kinh doanh', 'finance': 'Tài chính'}
    for key in sections:
        current = ' aria-current="page"' if key == selected else ''
        tabs.append(f'<a{current} href="{escape(reports.link(key))}"><span class="exec-tab-full">{reports.SECTIONS[key]}</span>'
                    f'<span class="exec-tab-short">{short[key]}</span></a>')
    return f'<nav class="exec-tabs" aria-label="Nhóm báo cáo">{"".join(tabs)}</nav>'


def choices(options, selected):
    return ''.join(f'<option value="{key}"{" selected" if key == selected else ""}>{label}</option>'
                   for key, label in options.items())


def report_filters(section, filters):
    kinds = choices({'': 'Tất cả', **reports.KINDS}, filters['kind'])
    states = choices(reports.FILTERS[section], filters['state'])
    kind_control = (f'<label>Nhóm dữ liệu<select name="kind">{kinds}</select></label>'
                    if section in ('production', 'quality') else '')
    return f"""<form class="exec-filters" action="{reports.URL}" method="get">
<input type="hidden" name="section" value="{section}">
<label>Tìm hồ sơ<input type="search" name="q" maxlength="120" value="{escape(filters['q'])}"
placeholder="Tên, mã hồ sơ hoặc khách hàng"></label>
<label>Trạng thái<select name="state">{states}</select></label>
{kind_control}
<label>Từ ngày<input type="date" name="from" value="{filters['from']}"></label>
<label>Đến ngày<input type="date" name="to" value="{filters['to']}"></label>
<div class="exec-filter-buttons"><button>Lọc</button><a href="{escape(reports.link(section))}">Xóa lọc</a></div>
</form>"""


def report_summary(base, section, filters):
    keys = {
        'production': ('plans', 'risk', 'output', 'dispatch'),
        'quality': ('hold', 'inspection', 'release', 'stock'),
        'sales': ('sales-order', 'own-order', 'quote'),
        'finance': ('review', 'due', 'approved', 'paid'),
    }[section]
    label = {'plans': 'Kế hoạch đã phát hành', 'dispatch': 'Dòng giao theo lô', 'output': 'Lô có sản lượng thực tế',
             'due': 'Chi đến hạn', 'hold': 'Lô không đạt hoặc tạm giữ'}
    cards = []
    for key in keys:
        entries = [item for item in base if key in item.groups]
        value = money(sum(item.amount for item in entries)) if section == 'finance' else str(len(entries))
        meta = f'{len(entries)} phiếu' if section == 'finance' else ''
        selected = ' aria-current="true"' if filters['state'] == key else ''
        url = reports.link(section, **dict(filters, state=key))
        cards.append(f'<a class="exec-kpi"{selected} href="{escape(url)}">'
                     f'<span>{label.get(key, reports.FILTERS[section][key])}</span><strong>{value}</strong>'
                     f'{f"<small>{meta}</small>" if meta else ""}</a>')
    return f'<div class="exec-kpis" aria-label="Tóm tắt báo cáo">{"".join(cards)}</div>'


def report_page(entries, sections, section, filters, query, error='', *, saved=False):
    base = [row for row in entries if reports.within(row, filters)]
    rows = [item for item in base if filters['state'] == 'all' or filters['state'] in item.groups]
    requested = query.get('page', ['1'])[0]
    page = max(1, int(requested)) if requested.isascii() and requested.isdigit() and len(requested) <= 6 else 1
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    paging = []
    for target, label in ((page - 1, 'Trang trước'), (page + 1, 'Trang sau')):
        if 1 <= target <= pages:
            href = reports.link(section, page=target, **filters)
            paging.append(f'<a href="{escape(href)}">{label}</a>')
    nav = (f'<nav class="exec-pagination" aria-label="Phân trang"><span>Trang {page}/{pages}</span>'
           f'{"".join(paging)}</nav>') if paging else ''
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    hint = {
        'production': 'Ngày báo cáo theo hạn giao kế hoạch, ngày sản xuất hoặc ngày ghi giao trên từng hồ sơ.',
        'quality': 'Ngày báo cáo theo lần cập nhật trạng thái lô. Cảnh báo tồn lấy từ số liệu hiện tại.',
        'sales': 'Ngày báo cáo theo hạn giao, ngày giao hoặc hạn phản hồi báo giá.',
        'finance': 'Ngày báo cáo theo hạn chi hoặc ngày xác nhận chi trên đề nghị thanh toán nhà cung cấp.',
    }[section]
    expanded = ' open' if error or any(filters[key] for key in ('q', 'kind', 'from', 'to')) else ''
    saved_link = f'<a href="{reports.URL}?view=saved">Hồ sơ báo cáo đã lưu</a>' if saved else ''
    return f"""<div class="executive-layout">
<header class="exec-heading"><div><h1>{reports.TITLE}</h1></div>
<div class="exec-header-links"><a href="/">Tổng quan</a>{saved_link}</div></header>
{section_links(sections, section)}
{report_summary(base, section, filters)}
<section class="panel exec-panel">
<div class="panel-heading"><h2>{reports.SECTIONS[section]}</h2>
<strong class="exec-list-count">{len(rows):,} hồ sơ</strong></div>
{notice}<details class="exec-filter-menu"{expanded}><summary>Bộ lọc và tìm kiếm</summary>
<p class="subtle">{hint}</p>{report_filters(section, filters)}</details>
{row_list(rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE])}{nav}
</section></div>"""


def home_page(db, allowed, sections, action_entries, current, shortcuts, calendar):
    decisions = decision_entries(action_entries)
    plans = list(reports.plan_entries(db, current)) if 'production' in sections else []
    risks = sorted((item for item in plans if 'risk' in item.groups), key=lambda item: (item.day or '9999-12-31', item.title))
    quality_rows = list(reports.quality_entries(db, allowed, current)) if 'quality' in sections else []
    holds = [item for item in quality_rows if 'hold' in item.groups]
    cash = [item for item in reports.finance_entries(db, current) if 'due' in item.groups] if 'finance' in sections else []
    metrics = [(QUEUE_URL + '?work=decisions', 'Chờ tôi quyết định', str(len(decisions)), 'Hồ sơ cần duyệt', 'decision')]
    if 'production' in sections:
        metrics.append((reports.link('production', state='risk'), 'Kế hoạch giao có rủi ro',
                        str(len(risks)), 'Tính theo từng kế hoạch', 'risk'))
    if 'quality' in sections:
        metrics.append((reports.link('quality', state='hold'), 'Lô cần xử lý chất lượng',
                        str(len(holds)), 'Không đạt, kiểm lại hoặc tạm giữ', 'risk'))
    if 'finance' in sections:
        metrics.append((reports.link('finance', state='due'), 'Thanh toán NCC đến hạn', money(sum(row.amount for row in cash)),
                        f'{len(cash)} phiếu quá hạn hoặc đến hạn 7 ngày tới', 'cash'))
    cards = ''.join(f'<a class="exec-kpi exec-kpi-{tone}" href="{escape(href)}"><span>{label}</span>'
                    f'<strong>{value}</strong><small>{meta}</small></a>' for href, label, value, meta, tone in metrics)
    count = min(len(risks), 3) + min(len(holds), 2)
    attention = row_list([*risks[:3], *holds[:2]], 'Chưa có kế hoạch giao hoặc lô cần can thiệp.')
    attention_links = ''.join(
        f'<a href="{escape(reports.link(section, state=key))}">{label} ({quantity})</a>'
        for section, key, label, quantity in (('production', 'risk', 'Kế hoạch giao', len(risks)),
                                              ('quality', 'hold', 'Lô cần xử lý', len(holds))) if section in sections
    )
    stock_links = ''
    if 'quality' in sections and any('stock' in row.groups for row in quality_rows):
        stock_links = (f'<a class="dashboard-plan-link" href="{escape(reports.link("quality", state="stock"))}">'
                       '<strong>Cảnh báo tồn sản phẩm Life Gift</strong></a>')
    report = reports.link(sections[0])
    return f"""<div class="executive-layout">
<header class="exec-heading exec-home-heading"><div><small>{display_day(current)}</small>
<h1>Tổng quan điều hành</h1></div><a class="button" href="{escape(report)}">{reports.TITLE}</a></header>
<div class="exec-kpis" aria-label="Chỉ số điều hành">{cards}</div>
<div class="exec-dashboard-grid">
<section class="panel exec-panel"><div class="panel-heading"><h2>Chờ tôi quyết định</h2>
<a href="{QUEUE_URL}?work=decisions">Xem {len(decisions)} hồ sơ</a></div>
{action_rows(decisions[:5], 'Không có hồ sơ chờ duyệt.')}</section>
<section class="panel exec-panel"><div class="panel-heading"><h2>Vướng mắc cần xử lý</h2>
<span class="exec-list-count">{count} mục ưu tiên</span></div>
{attention}<div class="exec-panel-links">{attention_links}</div></section>
</div>
<section class="panel exec-panel"><div class="panel-heading"><h2>Hôm nay</h2>
<a href="{QUEUE_URL}">Bàn làm việc</a></div><div class="exec-shortcuts">{shortcuts}{stock_links}</div>
<details class="exec-calendar"><summary>Lịch đào tạo</summary>{calendar}</details></section>
<a class="back-link" href="/?view=phong-ban#operations-list">Xem hồ sơ vận hành theo phòng</a>
</div>"""
