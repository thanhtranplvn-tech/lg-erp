"""An in-app, read-only morning report. Source permissions also gate aggregate counts."""
from datetime import date, timedelta
from html import escape as e
from urllib.parse import urlencode

from auth import DEPARTMENTS, is_ceo
import ceo_cash
import ceo_orders
import ceo_ra
import ceo_tasks
import desk_revenue
import priority_alerts
from home_chrome import home_icon

URL = '/module/reports?section=morning'
TITLE = 'Bản tin sáng'
NAMES = {'overview': 'Tổng quan', 'tasks': 'KPI phòng ban', 'orders': 'Tiến độ giao', 'ra': 'Hồ sơ RA', 'cash': 'Thu chi'}
ICONS = {'tasks': 'clipboard', 'orders': 'truck', 'ra': 'file', 'cash': 'wallet'}
LABELS = {'all':'Tất cả', 'attention':'Cần xử lý', 'gaps':'Thiếu dữ liệu', 'open':'Đang mở',
          'undated':'Thiếu mốc cập nhật',
          'done':'Hoàn tất', 'assessed':'Đã đánh giá', 'on_time':'Đúng hạn', 'done_late':'Hoàn tất trễ',
          'late':'Quá hạn xử lý', 'response_late':'Quá hạn phản hồi', 'stale':'Chưa cập nhật',
          'cooperation':'Chờ phối hợp', 'response_known':'Có hạn phản hồi', 'missing':'Thiếu căn cứ',
          'response_hours':'Thời gian phản hồi', 'resolution_hours':'Thời gian giải quyết',
          'orders':'Đơn bán hàng', 'delivery':'Phiếu giao', 'received':'Đã thu tháng này',
          'unassigned':'Cần phân công', 'collection_due':'Dự thu trong 7 ngày',
          'collection_overdue':'Khách quá hạn', 'unscheduled':'Còn thu chưa có lịch',
          'balance':'Còn thu', 'paid':'Đã chi tháng này', 'due':'Dự chi NCC', 'overdue':'NCC quá hạn',
          'approved':'Đã duyệt chờ chi', 'risk':'Giao hàng cần đối chiếu'}
PAGE_SIZE = 12


def snapshot(db, user, allowed, current):
    if not is_ceo(user):
        raise PermissionError
    sections = {}
    for key, module in (('tasks',ceo_tasks), ('orders',ceo_orders), ('ra',ceo_ra), ('cash',ceo_cash)):
        try:
            data = module.snapshot(db, user, allowed, current)
        except PermissionError:
            continue
        if data is not None:
            sections[key] = data
    alerts = []
    for group in priority_alerts.groups_for(user, allowed):
        for item in group.source(db):
            alerts.append(dict(label=group.label, title=item['title'], detail=item['meta'], href=item['href'],
                               owner=DEPARTMENTS[group.lead], due='', updated='', severity=1,
                               qa_hold=group == priority_alerts.DELIVERY, action=group.action,
                               links=[('Xem cảnh báo', f'/?priority={group.code}#priority-list')]))
    return sections, alerts


def link(tab='overview', state='', team='', page=1, anchor=''):
    args = dict(tab=tab, filter=state, team=team, page=page if page>1 else '')
    return e(URL + '&' + urlencode({k:v for k,v in args.items() if v}) + anchor)


def day(value):
    return '/'.join(reversed(value.split('-'))) if value else 'Chưa ghi'


def age(value, current):
    if not value:
        return 'Chưa có mốc cập nhật'
    try:
        elapsed = (date.fromisoformat(current)-date.fromisoformat(value[:10])).days
    except ValueError:
        return 'Mốc chưa xác định'
    if elapsed < 0:
        return 'Cần kiểm tra ngày cập nhật'
    return 'Hôm nay' if not elapsed else f'{elapsed} ngày trước'


def coverage(data, current):
    total, covered = data['total'], data['covered']
    if not total:
        return 'Chưa có dữ liệu trong phạm vi xem'
    stamp = age(data['latest'],current)
    if stamp == 'Hôm nay' or stamp.endswith('trước'):
        stamp = 'Gần nhất ' + stamp.lower()
    return f'{covered}/{total} đủ thông tin · {stamp}'


def sources(sections, current):
    blocks = []
    for key, data in sections.items():
        stamped = [r['updated'] for r in data['rows'] if r['updated']]
        dates = ''
        if data['total']:
            dates = (f'<p>Cập nhật gần nhất {e(day(data["latest"]))} · Cũ nhất {e(day(min(stamped,default="")))}'
                     f' · {data["total"]-len(stamped)} thiếu mốc</p>')
        blocks.append(f"""<div><h3>{NAMES[key]}</h3><b>{coverage(data,current)}</b>{dates}
<p>{e(data['source'])}</p><p>{e(data['definition'])}</p></div>""")
    return (f'<details class="br-sources"><summary>Nguồn dữ liệu và cách tính</summary>{"".join(blocks)}</details>')


def sort_key(row):
    return row['severity'], not row.get('qa_hold'), row['due'] or '9999', row['updated'] or '9999', row['href']


def exception_list(sections, alerts):
    # Preserve at least one critical item from each affected source before filling the remaining slots.
    by_source = [sorted(alerts, key=sort_key)]
    for group in sections.values():
        by_source.append(sorted((r for r in group['rows'] if r['severity']<=2),key=sort_key))
    result, seen = [], set()
    for level in (1,2):
        groups = [[r for r in rows if r['severity']==level] for rows in by_source]
        for candidates in ([rows[0] for rows in groups if rows], [r for rows in groups for r in rows[1:]]):
            for r in sorted(candidates, key=sort_key):
                key = r['href'].split('#')[0]
                if key not in seen:
                    result.append(r)
                    seen.add(key)
                if len(result) == 5:
                    return result
    return result


def next_step(row):
    if row.get('action'):
        return row['action']
    if row.get('qa_hold'):
        return 'Đối chiếu tình trạng tạm giữ với QA trước khi xác nhận lịch giao.'
    flags = row.get('flags', ())
    if 'unassigned' in flags:
        return 'Chốt người nhận việc và hạn phản hồi với trưởng phòng.'
    if 'response_late' in flags:
        return 'Xác nhận người tiếp nhận và thời điểm phản hồi.'
    if 'cooperation' in flags:
        return 'Xác định phần việc đang chờ và hẹn mốc phản hồi.'
    if 'open' in flags:
        return 'Yêu cầu cập nhật kết quả, điểm vướng và ngày hoàn tất dự kiến.'
    if 'delivery' in flags:
        return 'Đối chiếu công nợ và điều kiện giao với Kế toán.'
    if 'orders' in flags:
        return 'Đối chiếu lịch thu với các khoản đã nhận của đơn.'
    if 'approved' in flags:
        return 'Kiểm tra căn cứ chi và hạn thanh toán với Kế toán.'
    if row['href'].startswith(('/records/ra/', '/records/legal-documents/')):
        return 'Cùng RA kiểm tra phiên bản hồ sơ và mốc xử lý tiếp theo.'
    if 'qa_hold' in row:
        return 'Đối chiếu tiến độ với KHVT và xác nhận lại ngày giao dự kiến.'
    return 'Kiểm tra hồ sơ và thống nhất mốc cập nhật với người phụ trách.'


def entry(r, current, *, priority=False):
    facts = []
    if r.get('team') in DEPARTMENTS:
        facts.append(DEPARTMENTS[r['team']])
    if r['owner']:
        facts.append(r['owner'])
    if r.get('response_due'):
        facts.append('Phản hồi ' + day(r['response_due']))
    if r['due']:
        facts.append('Hạn ' + day(r['due']))
    if r['updated']:
        facts.append('Cập nhật ' + day(r['updated']) + ' · ' + age(r['updated'],current).lower())
    else:
        facts.append('Chưa có mốc cập nhật')
    links = ''.join(f'<a href="{e(href)}">{e(text)} →</a>' for text,href in r.get('links',[]))
    meta = f'<small>{e(" · ".join(facts))}</small>' if facts else ''
    other = f'<div class="br-more">{links}</div>' if links else ''
    action = f'<span class="br-action">{home_icon("arrow-right")}{e(next_step(r))}</span>' if priority else ''
    rank = ('Khẩn · ' if r['severity']==1 else 'Cần xem · ') if priority else ''
    return f"""<li class="br-line level-{r['severity']}"><a class="br-open" href="{e(r['href'])}">
<span><b>{rank}{e(r['label'])}</b><strong>{e(r['title'])}</strong><span>{e(r['detail'])}</span>{meta}{action}</span>
{home_icon('arrow-up-right')}</a>{other}</li>"""


def source_status(sections, current):
    tiles = []
    for key, data in sections.items():
        total = data['total']
        count = sum(r['severity'] <= 2 for r in data['rows'])
        gaps = total - data['covered']
        undated = sum(not row['updated'] for row in data['rows'])
        links = []
        for state, value, text in (('attention',count,'cần xử lý'), ('gaps',gaps,'thiếu dữ liệu'),
                                   ('undated',undated,'thiếu mốc cập nhật')):
            if value:
                links.append(f'<a href="{link(key,state,anchor="#brief-rows")}" '
                             f'aria-label="{NAMES[key]} · {value} {text}">{value} {text} →</a>')
        status = (coverage(data,current) if total else 'Chưa có số liệu')
        tiles.append(f"""<li><a class="br-source" href="{link(key)}">{home_icon(ICONS[key])}{NAMES[key]}{home_icon("arrow-up-right")}</a>
<small>{status}</small><div class="br-signals">{''.join(links)}</div></li>""")
    if not tiles:
        return '<p class="br-warning">Chưa có nguồn báo cáo trong phạm vi xem.</p>'
    return f"""<section class="br-box br-health" id="brief-health" tabindex="-1"><h2>Dữ liệu theo nguồn</h2>
<p>Trong quyền xem của bạn. Một hồ sơ có thể vừa cần xử lý vừa thiếu dữ liệu.</p>
<ul>{''.join(tiles)}</ul></section>"""


def overview(sections, alerts, current):
    top = exception_list(sections,alerts)
    html = ''.join(entry(r,current,priority=True) for r in top)
    empty = '<p>Chưa thấy cảnh báo trong dữ liệu hiện có. Kiểm tra độ đầy đủ của từng nguồn.</p>'
    incomplete = any(not d['total'] or d['covered']<d['total'] or any(not r['updated'] for r in d['rows'])
                     for d in sections.values())
    hints = ('<a class="br-warning" href="#brief-health">Có nguồn thiếu dữ liệu hoặc mốc cập nhật. Xem chi tiết →</a>'
             if incomplete else '')
    alert_link = '<a href="/#priority-list">Cảnh báo ưu tiên →</a>' if alerts else ''
    review = ('<div class="br-more"><a href="/workplace?review=standup">Giao ban 15 phút · Đối chiếu việc trễ →</a></div>'
              if 'tasks' in sections else '')
    return f"""<div class="br-overview"><section class="br-box"><div class="br-heading"><h2>Ưu tiên xử lý</h2>
{alert_link}</div>
<p>Tối đa 5 hồ sơ theo mức khẩn và hạn của từng nguồn. Chọn hồ sơ để kiểm tra.</p>
{review}{hints}{('<ul>' + html + '</ul>') if top else empty}</section>{source_status(sections,current)}</div>"""


def team_panel(data, chosen):
    panels = []
    teams = data['teams']
    for team in sorted(teams,key=lambda t:(-t['late'],-t['response_late'],t['name'])):
        code = team['team']
        if chosen and chosen!=code:
            continue

        def cell(flag, value, title=''):
            return (f'<a href="{link("tasks",flag,code,anchor="#brief-rows")}">'
                    f'<span>{title or LABELS[flag]}</span><b>{value}</b></a>')

        def duration(key, label):
            n = team[key+'_count']
            amount = str(team[key+'_hours']).replace('.',',') + f' giờ · {n} việc' if n else 'Chưa đủ mốc'
            return cell(key+'_hours',amount,label)

        ratio = (f'{team["on_time"]}/{team["assessed"]}' if team['assessed'] else 'Chưa đủ mốc')
        panels.append(f"""<section class="br-team"><div class="br-heading"><h3>{e(team['name'])}</h3>
<a href="{link('tasks','all',code,anchor='#brief-rows')}">{team['total']} việc →</a></div>
<div class="br-cells">{cell('open',team['open'])}{cell('on_time',ratio,'Xong đúng hạn')}
{cell('late',team['late'])}{cell('response_late',team['response_late'] if team['response_known'] else 'Chưa đặt hạn')}
{cell('cooperation',team['cooperation'])}{cell('stale',team['stale'])}
{duration('response','Phản hồi TB')}{duration('resolution','Giải quyết TB')}</div>
<div class="br-foot"><a href="{link('tasks','assessed',code,anchor='#brief-rows')}">{team['assessed']} việc có thể đánh giá</a>
<a href="{link('tasks','unassigned',code,anchor='#brief-rows')}">{team['unassigned']} cần phân công</a>
<a href="{link('tasks','response_known',code,anchor='#brief-rows')}">{team['response_known']}/{team['total']} có hạn phản hồi</a></div></section>""")
    missing = ', '.join(name for code,name in DEPARTMENTS.items() if code not in {t['team'] for t in teams})
    caption = f'<p>Chưa có việc trong phạm vi xem · {e(missing)}</p>' if missing and not chosen else ''
    reset = f'<a href="{link("tasks")}">Tất cả phòng ban →</a>' if chosen else ''
    return f"""<section class="br-box"><div class="br-heading"><h2>Kết quả theo phòng</h2>{reset}</div>
<p>Việc đang mở và hoàn tất 30 ngày qua. Tỷ lệ đúng hạn chỉ tính việc hoàn tất có đủ mốc.
Giờ trung bình tính từ lúc giao. Chọn chỉ số để xem hồ sơ.</p>
<div class="br-teams">{''.join(panels)}</div>{caption}</section>"""


def cash_week(rows, current):
    """Only dated, unpaid installments. Keep inflows and outflows separate."""
    start = date.fromisoformat(current)
    days = {(start + timedelta(days=offset)).isoformat(): [0,0] for offset in range(7)}
    for row in rows:
        for column, field in enumerate(('collection_days','payment_days')):
            for stamp, amount in row.get(field, {}).items():
                if stamp in days and amount > 0:
                    days[stamp][column] += amount
    return {stamp:values for stamp,values in days.items() if any(values)}


def cash_panel(data, week, current):
    m = data['metrics']
    def metric(flag, title, text):
        return f'<a href="{link("cash",flag,anchor="#brief-rows")}"><span>{title}</span><b>{text}</b></a>'
    money = ceo_cash.money
    def amount(key):
        if not m['scheduled_orders']:
            return 'Chưa có lịch'
        return money(m[key]) if m[key] else 'Chưa ghi nhận'
    calendar = ''
    if week:
        lines = ''.join(f'<a href="{link("cash",stamp,anchor="#brief-rows")}" '
                        f'aria-label="{day(stamp)} · Dự thu {money(income) if income else "chưa có"} · '
                        f'Dự chi NCC {money(expense) if expense else "chưa có"}"><b>{day(stamp)[:5]}</b>'
                        f'<span>{money(income) if income else "—"}</span>'
                        f'<span>{money(expense) if expense else "—"}</span></a>'
                        for stamp,(income,expense) in week.items())
        calendar = f"""<div class="br-calendar"><h3>Lịch 7 ngày tới</h3>
<div><span>Ngày</span><span>Dự thu</span><span>Dự chi NCC</span></div>{lines}</div>
<p>Chỉ hiện ngày có khoản đến hạn, từ hôm nay. Chọn ngày để xem chứng từ.</p>"""
    basis = (f"{m['priced']}/{m['orders']} đơn đã xác định giá trị." if m['orders']
             else 'Chưa có đơn bán hàng trong phạm vi xem.')
    timing = (f"{m['fully_scheduled']}/{m['open_orders']} đơn còn phải thu đã có đủ lịch."
              if m['open_orders'] else '')
    if m['orders'] > m['priced']:
        timing += ' Kế toán cần xác nhận giá trị các đơn còn thiếu để lập lịch thu.'
    risk = f"{m['at_risk']} phiếu"
    if not m['deliveries']:
        risk = 'Chưa có phiếu'
    elif not m['at_risk'] and m['reviewed_deliveries'] < m['deliveries']:
        risk = 'Chưa đối chiếu đủ'
    reviewed = (f"{m['reviewed_deliveries']}/{m['deliveries']} phiếu giao đã đối chiếu."
                if m['deliveries'] else '')
    return f"""<section class="br-box br-cash"><div class="br-heading"><h2>Dòng tiền theo chứng từ</h2>
<a href="{desk_revenue.URL}">{home_icon("chart")}Doanh thu công bố →</a></div>
<p>{basis} {timing}</p>
<h3>Thực thu và thực chi · Tháng {current[5:7]}/{current[:4]}</h3>
<div class="br-cells br-actual">
{metric('received','Thực thu đơn bán hàng',money(m['received'] if m['receipts'] else None))}
{metric('paid','Thực chi đã ghi nhận',money(m['paid'] if m['paid_count'] else None))}
</div><p>Thực thu gồm cả tiền cọc. Doanh thu công bố được theo dõi riêng.</p>
<h3>Dự kiến theo hạn thanh toán</h3>
<div class="br-cells br-planned">
{metric('collection_overdue','Khách hàng quá hạn',amount('collection_overdue'))}
{metric('collection_due','Dự thu trong 7 ngày',amount('collection_due'))}
{metric('due','Dự chi NCC trong 7 ngày và quá hạn',money(m['due']) if m['due_count'] else 'Chưa có phiếu đến hạn')}
{metric('overdue','Trong đó NCC quá hạn',money(m['overdue']) if m['overdue'] else 'Chưa ghi nhận')}
</div>{calendar}
<h3>Công nợ và giao hàng</h3>
<div class="br-cells">
{metric('balance','Còn thu trên đơn đã xác định giá trị',money(m['balance'] if m['priced'] else None))}
{metric('unscheduled','Còn thu chưa có lịch hợp lệ',money(m['unscheduled'] if m['priced'] else None))}
{metric('risk' if m['at_risk'] else 'delivery','Giao hàng có nợ cũ hoặc ngoại lệ',risk)}
</div><p>{reviewed} Số trên phiếu giao chỉ để đối chiếu.</p></section>"""


def listing(key, data, query, current):
    team = query.get('team',[''])[0] if key=='tasks' else ''
    if team not in DEPARTMENTS:
        team = ''
    options = ['all','attention','gaps','undated']
    week = cash_week(data['rows'],current) if key=='cash' else {}
    if key == 'tasks':
        options += ['open','late','response_late','cooperation','stale','done','on_time','done_late','assessed',
                    'response_known','response_hours','resolution_hours','unassigned']
    if key == 'cash':
        options += ['orders','received','balance','paid','approved','due','overdue','delivery','risk',
                    'collection_due','collection_overdue','unscheduled',*week]
    state = query.get('filter',['all'])[0]
    if state not in options:
        state = 'all'
    base = [r for r in data['rows'] if not team or r.get('team')==team]
    def match(r):
        if state in week:
            return any(r.get(k,{}).get(state,0)>0 for k in ('collection_days','payment_days'))
        if state=='attention':
            return r['severity']<=2
        if state=='gaps':
            return not r.get('complete', r['severity']!=3 and 'missing' not in r.get('flags',()))
        if state=='undated':
            return not r['updated']
        return state=='all' or state in r.get('flags',())
    rows = sorted(filter(match,base),key=sort_key)
    raw = query.get('page',[''])[0]
    pages = max(1, (len(rows)+PAGE_SIZE-1)//PAGE_SIZE)
    page = max(1,min(pages,int(raw))) if raw.isascii() and raw.isdigit() and len(raw)<7 else 1
    pager = ''.join(f'<a href="{link(key,state,team,n,"#brief-rows")}">{name}</a>'
                    for name,n in [('Trang trước',page-1),('Trang sau',page+1)] if 1<=n<=pages)
    nav = f'<nav class="br-foot" aria-label="Trang kết quả">Trang {page}/{pages} {pager}</nav>' if pager else ''
    labels = LABELS | {stamp: day(stamp) for stamp in week}
    filters = {'all','attention','gaps',state,'done_late','approved','delivery'}
    if any(not row['updated'] for row in base):
        filters.add('undated')
    links = ''.join(f'<a href="{link(key,s,team,anchor="#brief-rows")}"{" aria-current=page" if s==state else ""}>{labels[s]}</a>'
                    for s in options if s in filters)
    title = NAMES[key] if not team else DEPARTMENTS[team]
    visible = rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE]
    if state in week:
        def installment(row):
            income = row.get('collection_days',{}).get(state)
            value = income or row['payment_days'][state]
            caption = 'Dự thu' if income else 'Dự chi'
            return dict(row, due=state, detail=f'{caption} {day(state)} · {ceo_cash.money(value)} · {row["detail"]}')
        visible = map(installment,visible)
    cards = ''.join(entry(r,current) for r in visible)
    summary = team_panel(data,team) if key=='tasks' else cash_panel(data,week,current) if key=='cash' else ''
    hint = '' if key not in ('orders','ra') else f'<p>{e(data["definition"])}</p>'
    if data.get('sources'):
        actions = ''.join(f'<a href="{e(path)}">{e(label)} →</a>' for label,path in data['sources'])
        hint += f'<div class="br-more">{actions}</div>'
    count = f'{len(rows)}/{len(base)}' if base else 'Chưa có số liệu'
    return f"""{summary}<section class="br-box" id="brief-rows" tabindex="-1">
<div class="br-heading"><h2>{e(title)} · {count}</h2></div>
<p>{('Toàn bộ nguồn · ' if team else '')}{coverage(data,current)}</p>{hint}<nav class="br-filters" aria-label="Lọc danh sách">{links}</nav>
{('<ul>'+cards+'</ul>') if cards else '<p>Chưa có hồ sơ phù hợp trong phạm vi xem.</p>'}{nav}</section>"""


def page(db, user, allowed, now, query):
    current = now[:10]
    sections, alerts = snapshot(db, user, allowed, current)
    tab = query.get('tab',['overview'])[0]
    if tab != 'overview' and tab not in sections:
        raise PermissionError
    tabs = ''.join(f'<a href="{link(k)}"{" aria-current=page" if tab==k else ""}>{NAMES[k]}</a>'
                   for k in ('overview', *sections))
    body = overview(sections,alerts,current) if tab=='overview' else listing(tab,sections[tab],query,current)
    return f"""<div class="br-page"><header class="br-title"><div><p>{day(current)} · {now[11:16]} (GMT+7)</p>
<h1>{TITLE}</h1></div><a href="/module/reports">Tất cả báo cáo →</a></header>
<nav class="br-tabs" aria-label="Bản tin điều hành">{tabs}</nav>{body}
{sources(sections if tab=='overview' else {tab:sections[tab]},current)}</div>"""
