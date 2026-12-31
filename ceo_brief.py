"""An in-app, read-only morning report. Source permissions also gate aggregate counts."""
from datetime import date, timedelta
from html import escape as e
from urllib.parse import urlencode

from auth import DEPARTMENTS, is_ceo
import ceo_cash
import ceo_orders
import ceo_ra
import ceo_tasks
import priority_alerts
from home_chrome import home_icon

URL = '/module/reports?section=morning'
TITLE = 'Bản tin sáng'
NAMES = {'overview': 'Tổng quan', 'tasks': 'KPI phòng ban', 'orders': 'Tiến độ giao', 'ra': 'Hồ sơ RA', 'cash': 'Thu chi'}
ICONS = {'tasks': 'clipboard', 'orders': 'truck', 'ra': 'file', 'cash': 'wallet'}
LABELS = {'all':'Tất cả', 'attention':'Cần xử lý', 'gaps':'Thiếu dữ liệu', 'open':'Đang mở',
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
                               qa_hold=group == priority_alerts.DELIVERY,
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
        stamp = 'Cập nhật ' + stamp.lower()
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


def entry(r, current):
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
    links = ''.join(f'<a href="{e(href)}">{e(text)} →</a>' for text,href in r.get('links',[]))
    meta = f'<small>{e(" · ".join(facts))}</small>' if facts else ''
    other = f'<div class="br-more">{links}</div>' if links else ''
    return f"""<li class="br-line level-{r['severity']}"><a class="br-open" href="{e(r['href'])}">
<span><b>{e(r['label'])}</b><strong>{e(r['title'])}</strong><span>{e(r['detail'])}</span>{meta}</span>
{home_icon('arrow-up-right')}</a>{other}</li>"""


def overview(sections, alerts, current):
    tiles = []
    for key, data in sections.items():
        total = data['total']
        count = sum(r['severity'] <= 2 for r in data['rows'])
        number = f'{count} cảnh báo' if total else 'Chưa có số liệu'
        if total and not count and data['covered'] < total:
            number = 'Thiếu dữ liệu'
        state = 'attention' if count else 'all'
        tiles.append(f"""<a href="{link(key,state)}"><span>{home_icon(ICONS[key])}{NAMES[key]}</span>
<strong>{number}</strong><small>{coverage(data,current)}</small></a>""")
    top = exception_list(sections,alerts)
    html = ''.join(entry(r,current) for r in top)
    empty = '<p>Chưa thấy ngoại lệ trong dữ liệu hiện có.</p>'
    hints = ('<p class="br-warning">Có nguồn chưa đủ dữ liệu. Số cảnh báo chỉ phản ánh hồ sơ đã ghi nhận.</p>'
             if any(d['covered']<d['total'] or not d['total'] for d in sections.values()) else '')
    return f"""<div class="br-tiles">{''.join(tiles)}</div>{hints}
<section class="br-box"><div class="br-heading"><h2>Ưu tiên xử lý</h2>
<a href="/#priority-list">Cảnh báo ưu tiên →</a></div>
<p>Tối đa 5 hồ sơ theo mức khẩn và hạn của từng nguồn.</p>
{('<ul>' + html + '</ul>') if top else empty}</section>"""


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


def cash_panel(data, week):
    m = data['metrics']
    def metric(flag, title, text):
        return f'<a href="{link("cash",flag,anchor="#brief-rows")}"><span>{title}</span><b>{text}</b></a>'
    money = ceo_cash.money
    def amount(key):
        return money(m[key]) if m['scheduled_orders'] else 'Chưa có lịch'
    calendar = ''
    if week:
        lines = ''.join(f'<a href="{link("cash",stamp,anchor="#brief-rows")}"><b>{day(stamp)[:5]}</b>'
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
    return f"""<section class="br-box"><h2>Dòng tiền theo chứng từ</h2>
<div class="br-cells">
{metric('received','Thực thu SO tháng này',money(m['received'] if m['receipts'] else None))}
{metric('paid','Thực chi tháng này',money(m['paid'] if m['paid_count'] else None))}
{metric('balance','Tổng còn thu',money(m['balance'] if m['priced'] else None))}
{metric('unscheduled','Còn thu chưa có lịch',money(m['unscheduled'] if m['priced'] else None))}
{metric('collection_overdue','Khách hàng quá hạn',amount('collection_overdue'))}
{metric('collection_due','Dự thu trong 7 ngày',amount('collection_due'))}
{metric('due','Dự chi NCC trong 7 ngày và quá hạn',money(m['due']) if m['due_count'] else 'Chưa có phiếu')}
{metric('overdue','Trong đó đã quá hạn',money(m['overdue']) if m['due_count'] else 'Chưa có phiếu')}
{metric('risk','Giao hàng có nợ cũ hoặc ngoại lệ',str(m['at_risk'])+' phiếu' if m['deliveries'] else 'Chưa có phiếu')}
</div><p>{basis} {timing}
Phiếu giao chỉ để đối chiếu. Khoản thu chưa có lịch được theo dõi riêng.</p>{calendar}</section>"""


def listing(key, data, query, current):
    team = query.get('team',[''])[0] if key=='tasks' else ''
    if team not in DEPARTMENTS:
        team = ''
    options = ['all','attention','gaps']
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
        return state=='all' or state in r.get('flags',())
    rows = sorted(filter(match,base),key=sort_key)
    raw = query.get('page',[''])[0]
    pages = max(1, (len(rows)+PAGE_SIZE-1)//PAGE_SIZE)
    page = max(1,min(pages,int(raw))) if raw.isascii() and raw.isdigit() and len(raw)<7 else 1
    pager = ''.join(f'<a href="{link(key,state,team,n,"#brief-rows")}">{name}</a>'
                    for name,n in [('Trang trước',page-1),('Trang sau',page+1)] if 1<=n<=pages)
    nav = f'<nav class="br-foot" aria-label="Trang kết quả">Trang {page}/{pages} {pager}</nav>' if pager else ''
    labels = LABELS | {stamp: day(stamp) for stamp in week}
    links = ''.join(f'<a href="{link(key,s,team,anchor="#brief-rows")}"{" aria-current=page" if s==state else ""}>{labels[s]}</a>'
                    for s in options if s in ('all','attention','gaps',state,'done_late','approved','delivery'))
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
    summary = team_panel(data,team) if key=='tasks' else cash_panel(data,week) if key=='cash' else ''
    hint = '' if key not in ('orders','ra') else f'<p>{e(data["definition"])}</p>'
    if data.get('sources'):
        actions = ''.join(f'<a href="{e(path)}">{e(label)} →</a>' for label,path in data['sources'])
        hint += f'<div class="br-more">{actions}</div>'
    return f"""{summary}<section class="br-box" id="brief-rows" tabindex="-1">
<div class="br-heading"><h2>{e(title)} · {len(rows)}/{len(base)}</h2></div>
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
