"""R&D dashboard. Personal amounts are filtered before rendering."""
import json
from html import escape

import research_rewards as rd
from sales_reward_views import cash, hero, row
from desk_revenue import label


def desk(db,user,allowed,today):
    if not rd.eligible(user,allowed):
        return ''
    role = rd.role(user,allowed,rd.team(db))
    events = rd.latest(db)
    if role=='director':
        text = f"{sum(x['action']=='submit' for x in events.values())} đề xuất chờ duyệt"
    elif role=='coordinator':
        text = f'{len(sources_waiting(db,events))} sản phẩm chưa giao'
    else:
        text = f"""{sum(x['performer']==user[0] and x['action']=='assign' for x in events.values())} việc cần báo kết quả"""
    own = rd.totals(events,today[:7])[user[0]]
    return f'<section class="panel"><a href="{rd.URL}">KPI nghiên cứu · {text} · Đã duyệt tháng này <strong>{cash(own)}</strong></a></section>'


def links(db,user,allowed,prefix):
    """Backlinks for an intake (one per product) or a standalone plan."""
    if not rd.eligible(user,allowed):
        return ''
    role = rd.role(user,allowed,rd.team(db))
    events = rd.latest(db)
    links = []
    for key,src in rd.sources(db).items():
        if not (key.startswith(prefix) if prefix.endswith('-') else key==prefix):
            continue
        item = events.get(key,{})
        if not item and role!='coordinator':
            continue
        if role=='member' and item.get('performer')!=user[0]:
            continue
        period = '&amp;period='+item['period'] if item.get('action') in rd.FINAL else ''
        links.append(f'<p><a href="{rd.URL}?focus={key}{period}#rd-{key}">KPI nghiên cứu · {src["code"]} · '
                     f'{rd.STATES.get(item.get("action"),"Phân công")}</a></p>')
    return ''.join(links)


def sources_waiting(db,events):
    return rd.sources(db).keys()-events.keys()


def options(people,selected=''):
    return ''.join(f'<option value="{escape(u)}"{" selected" if u==selected else ""}>{escape(n)}</option>'
                   for u,n in people.items())


def form(ctx,action,button,body='',*,key='',version=0,confirm=''):
    fields = dict(csrf=ctx['csrf'],period=ctx['period'],source=key,team=ctx['team'][0],version=version,action=action)
    hidden = ''.join(f'<input type="hidden" name="{k}" value="{escape(str(v))}">' for k,v in fields.items())
    check = (f'<label class="rw-check"><input type="checkbox" name="confirm" value="yes" required>{confirm}</label>'
             if confirm else '<input type="hidden" name="confirm" value="yes">')
    return f'<form class="rw-form" method="post" action="{rd.URL}">{hidden}{body}{check}<button>{button}</button></form>'


def note(title,optional=False):
    return f'<label>{title}<input maxlength="500" name="note" {"" if optional else "required"}></label>'


def action_forms(ctx,key,src,item):
    role,actor = ctx['role'],ctx['actor']
    action,owner = item.get('action'),item.get('performer')
    def send(*args,**kw):
        return form(ctx,*args,key=key,version=item.get('id',0),**kw)
    if action=='approve' and role=='director':
        return '<details><summary>Ghi nhận đã chi thưởng cho nhóm</summary>'+send(
            'paid','Xác nhận đã chi',note('Số chứng từ chi'),confirm='Đã chi phần thưởng của nhóm theo bảng phân bổ.')+'</details>'
    if action in rd.FINAL:
        return ''
    if action=='submit':
        if role!='director':
            return ''
        approve = send('approve','Duyệt thưởng',confirm='Đã đối chiếu kết quả, người thực hiện và số tiền.')
        return approve+'<details><summary>Trả lại đề xuất</summary>'+send('return','Trả lại',note('Nội dung cần bổ sung'))+'</details>'
    if not src:
        return ''
    result = ''
    if actor==owner:
        result += send('report','Gửi kết quả',note('Kết quả nghiên cứu hoặc mã tài liệu'))
    if role=='coordinator':
        pick = '<option value="">Chọn người thực hiện</option>'+options(ctx['performers'],actor if not owner else '')
        assign = send('assign','Đổi người thực hiện' if owner else 'Giao thực hiện',
            f'<label>Người thực hiện<select name="performer" required>{pick}</select></label>'+
            note('Lý do đổi người' if owner else 'Hướng dẫn thực hiện (nếu có)',not owner))
        if not owner:
            return assign
        result += '<details><summary>Đổi người thực hiện</summary>'+assign+'</details>'
        amounts = ''.join(f'<option value="{n}">{cash(n)} · nhóm {cash(rd.team_amount(n))}</option>'
                          for n in rd.AMOUNTS)
        result += send('submit','Trình Giám đốc duyệt',f"""
            <label>Tổng thưởng sản phẩm · tháng {label(ctx['period'])}
            <select name="amount" required><option value="">Chọn mức thưởng</option>
            {amounts}</select></label>"""+
            note('Kết quả đã đối chiếu và căn cứ đề xuất'),confirm='Đã kiểm tra sản phẩm hoàn thành và chưa trình ở hồ sơ khác.')
    return result


def detail(ctx,key,src,item):
    state = item.get('action')
    name = ctx['name']
    director = ctx['role']=='director'
    own = item.get('performer')==ctx['actor']
    title = item.get('title') or src['title']
    code = src.get('code',key)
    link = f'<a href="{src["href"]}">{code} · Mở hồ sơ</a>' if src else escape(key)
    status = rd.STATES.get(state,'Chưa giao')
    owner = name(item['performer']) if state else 'Chưa giao'
    text = f'{link} · Người thực hiện <b>{owner}</b>'
    if src.get('owner') and not state:
        text += f' · Phụ trách hồ sơ {name(src["owner"])}'
    if state=='submit' or state in rd.FINAL:
        shares = json.loads(item['distribution'])
        text += row('Thưởng của tôi · '+label(item['period']),cash(shares.get(ctx['actor'],0)))
        if director or ctx['role']=='coordinator':
            text += row('Tổng đề xuất',cash(item['amount']))+row('Quỹ 30%',cash(item['amount']-sum(shares.values())))
            text += row('Nhóm R&D 70%',cash(sum(shares.values())))
        if director:
            text += ''.join(row(name(u),cash(n)) for u,n in shares.items())
    if item and (own or ctx['role']!='member'):
        if item['note'] and state!='paid':
            text += f"<p>{escape(item['note'])}</p>"
        if ctx['role']!='member':
            text += '<details><summary>Lịch sử xử lý</summary>'+''.join(
                row(name(u)+' · '+rd.STATES[a]+' · '+escape(n)+(f' · {cash(v)}' if a=='submit' else '')+
                    (' · '+name(w) if a=='assign' else ''),t)
                for u,a,n,t,w,v in ctx['db'].execute("""SELECT actor,action,note,datetime(created,'+7 hours'),performer,amount
                    FROM rd_events WHERE source=? ORDER BY id DESC""",(key,)))+'</details>'
    return f"""<details id="rd-{key}"{" open" if ctx['focus']==key else ""}><summary>{code} · {escape(title)} · {status}</summary>
        <div class="rd-item">{text}{action_forms(ctx,key,src,item)}</div></details>"""


def settings(ctx):
    current = ctx['team']
    inputs = ''.join(f'<label>{caption}<select name="u{i}" required><option value="">Chọn tài khoản</option>'+
                    options(ctx['people'],current[i+1] if current[0] else '')+'</select></label>'
                    for i,caption in enumerate(rd.ROLES))
    return f"""<details class="rw-box"{"" if current[0] else " open"}><summary>Nhóm R&amp;D và quyền phân công</summary>
        <small>Phó nhóm công thức được chọn người thực hiện và trình thưởng. Thay đổi nhóm sẽ yêu cầu trình lại đề xuất đang chờ.</small>
        {form(ctx,'team','Lưu nhóm R&D','<div class="rd-team">'+inputs+'</div>',confirm='Xác nhận 6 thành viên và người được giao quyền.')}</details>"""


def treasury(ctx,people):
    db,period = ctx['db'],ctx['period']
    start,moves,balance = rd.fund(db,period)
    end = start+sum(n for n,_ in moves)
    action = ''
    if period==ctx['today'][:7]:
        last = db.execute('SELECT coalesce(max(id),0) FROM rd_fund_expenses').fetchone()[0]
        action = '<details><summary>Ghi khoản chi quỹ</summary>'+form(ctx,'spend','Ghi chi quỹ',
            '<label>Số tiền (đ)<input name="amount" type="number" min="1" required></label>'+note('Diễn giải và chứng từ'),
            version=last,confirm='Đã chi thực tế, chỉ ghi sổ trên ERP.')+'</details>'
    return f"""<div class="rw-grid"><section class="rw-box"><h2>Thưởng nhóm đã duyệt · {label(period)}</h2>
        {''.join(row(ctx['name'](u),cash(n)) for u,n in people.items()) or '<p>Chưa phát sinh thưởng.</p>'}
        {row('Tổng cộng',cash(sum(people.values())))}</section>
        <section class="rw-box"><h2>Quỹ khen thưởng, phúc lợi</h2>{row('Số dư đầu kỳ',cash(start))}
        {''.join(row(escape(t),cash(n)) for n,t in moves)}{row('Số dư cuối kỳ',cash(end))}{action}</section></div>"""


def page(db,user,allowed,today,csrf,period,*,error='',saved=False,focus=''):
    current = rd.team(db)
    role = rd.role(user,allowed,current)
    if not rd.valid(period,today):
        raise ValueError
    actor = user[0]
    names = dict(db.execute("SELECT username,coalesce(nullif(full_name,''),username) FROM users"))
    people = rd.candidates(db) if role!='member' else {}
    directors = rd.directors(db)
    performers = {u:n for u,n in people.items() if u not in directors}
    ctx = dict(actor=actor,role=role,db=db,today=today,csrf=csrf,period=period,team=current,focus=focus,
               people=people,performers=performers,name=lambda u:escape(names.get(u,u)))
    events = rd.latest(db)
    sources = rd.sources(db)
    approved,pending = rd.totals(events,period),rd.totals(events,period,True)
    work,waiting,done = [],[],[]
    for key in dict.fromkeys([*events,*sources]):
        item,src = events.get(key,{}),sources.get(key,{})
        state = item.get('action')
        if state in rd.FINAL:
            if item['period']!=period or (role=='member' and actor not in json.loads(item['distribution'])):
                continue
            target = done
        elif not state:
            if role!='coordinator':
                continue
            target = waiting
        else:
            if role=='member' and actor!=item['performer']:
                continue
            target = work
        target.append(detail(ctx,key,src,item))
    card = hero('Thưởng của tôi đã duyệt',cash(approved[actor]),'Tháng '+label(period),
                [('Chờ duyệt',cash(pending[actor])),('Đã chi',cash(sum(json.loads(e['distribution']).get(actor,0)
                  for e in events.values() if e['action']=='paid' and e['period']==period)))])
    if role=='director':
        heading = 'Duyệt thưởng R&D'
        info = 'Duyệt từng sản phẩm sau khi đối chiếu người thực hiện, kết quả và phân bổ. Chỉ ghi nhận chi khi có chứng từ.'
    elif role=='coordinator':
        heading = 'Phân công và đề xuất'
        info = 'Mở sản phẩm để tự nhận hoặc chọn người khác. Phân công KPI giữ nguyên người phụ trách hồ sơ. Sau khi có kết quả, chọn tháng và mức thưởng để trình duyệt.'
    else:
        heading = 'Việc nghiên cứu của tôi'
        info = 'Mở sản phẩm được giao để xem hồ sơ và gửi kết quả cho phó nhóm công thức.'
    notice = f'<p role="alert" class="alert">{escape(error)}</p>' if error else ('<p role="status">Đã lưu thay đổi.</p>' if saved else '')
    def section(title,items,empty):
        return f'<section class="rw-box"><h2>{title} · {len(items)}</h2>'+(''.join(items) or f'<p>{empty}</p>')+'</section>'
    return f"""<div class="rw-dashboard rd-dashboard"><div class="rw-head"><h1>KPI nghiên cứu</h1>
        <form method="get"><input type="month" aria-label="Tháng thưởng" min="2026-01" max="{today[:7]}" name="period" value="{period}" required><button>Xem</button></form></div>
        {notice}<div class="rw-grid">{card}<section class="rw-box"><h2>{escape(heading)}</h2><p>{info}</p>
        <small>Mỗi sản phẩm dành 30% cho quỹ và 70% cho nhóm. Người thực hiện nhận thêm 40% phần nhóm ngoài phần theo vai trò.</small>
        <details><summary>Cách tính thưởng</summary><p>Trong phần nhóm, trưởng nhóm hưởng 21,67%, mỗi phó nhóm 16,67%, mỗi thành viên 1,67%. Tỷ lệ hiển thị làm tròn.</p>
        <p>Ví dụ với 8 triệu đồng, quỹ nhận 2.400.000 đ và nhóm nhận 5.600.000 đ. Người thực hiện được cộng 2.240.000 đ. Nếu là phó nhóm, tổng nhận là 3.173.333 đ.</p>
        <small>Phần chênh do làm tròn đến đồng được bù vào phần trưởng nhóm.</small></details></section></div>
        {section('Chưa phân công',waiting,'Đã giao hết sản phẩm.') if role=='coordinator' else ''}
        {section('Đang xử lý · tất cả các tháng',work,'Chưa có việc cần xử lý.')}
        {section('Đã duyệt · '+label(period),done,'Chưa có sản phẩm được duyệt trong tháng.')}
        {treasury(ctx,approved)+settings(ctx) if role=='director' else ''}</div>"""
