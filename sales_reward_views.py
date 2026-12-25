"""Role-scoped reward dashboard, including a local, non-posting calculator."""
from html import escape
import json

from desk_revenue import label, money, months
import sales_rewards as rewards
from sales_rewards import M, URL, calculate


def cash(n):
    return money(n) + ' đ'


def pct(bp):
    return f'{bp//100},{bp%100:02d}%'


def short(n):
    if n and n % (1000*M) == 0:
        return money(n//(1000*M)) + ' tỷ'
    if n and n % M == 0:
        return money(n//M) + ' triệu'
    return cash(n)


def row(text, value):
    return f'<div class="rw-line"><span>{text}</span><strong>{value}</strong></div>'


def split(config):
    personal = config['personal']
    return f'{personal}%', f'{100-personal}%'


def hero(title, value, status, metrics):
    cells = ''.join(f'<div><span>{name}</span><b>{number}</b></div>' for name,number in metrics)
    return f"""<div class="rw-hero"><div>{title}</div><strong>{value}</strong>
    <span class="rw-status">{status}</span><div class="rw-metrics">{cells}</div></div>"""


def goal(title, tag, value, target, caption, main, note):
    ratio = round(100*value/target,1) if target else 0
    return f"""<div class="rw-box rw-goal"><div class="rw-head"><h2>{title}</h2><b>{tag}</b></div>
    <div class="rw-track"><div class="rw-ring"><svg viewBox="0 0 100 100" aria-hidden="true">
    <circle cx="50" cy="50" r="42"/><circle cx="50" cy="50" r="42" pathLength="100"
    stroke-dasharray="{ratio} 100" transform="rotate(-90 50 50)"/></svg>
    <strong>{str(ratio).removesuffix('.0').replace('.',',')}%</strong></div>
    <div><small>{caption}</small><b>{main}</b><small>{short(value)} / {short(target)}</small></div></div>
    <div class="rw-note">{note}</div></div>"""


def chart(state, actor, period):
    periods = [p for p in months(rewards.following(period)+'-01') if p >= '2026-01']
    values = []
    for key in periods:
        result = state['totals'].get(key,{}).get(actor,(0,{'own':0}))[1]
        values.append(result['own'] if result else None)
    peak = max([1]+[v for v in values if v])
    bars = ''
    for key, v in zip(periods,values):
        active = ' aria-current="date"' if key == period else ''
        shown = '—' if v is None else f'{v/M:.2f}'.rstrip('0').rstrip('.').replace('.',',')
        if v and shown == '0':
            shown = '&lt;0,01'
        height = (v or 0)*100/peak
        title = cash(v) if v is not None else 'Chờ tỷ lệ'
        bars += f"""<a href="{URL}?period={key}"{active} title="{label(key)} · {title}">
        <b>{shown}</b><svg viewBox="0 0 40 100" preserveAspectRatio="none" aria-hidden="true">
        <rect x="0" y="{100-height}" width="40" height="{height}" rx="3"/></svg>T{int(key[5:])}</a>"""
    return f"""<section class="rw-box"><div class="rw-head"><h2>Thưởng cá nhân</h2><small>Triệu đồng</small></div>
    <small>Chọn cột để xem kỳ · Trước phân bổ quỹ</small><div class="rw-chart">{bars}</div></section>"""


def simulator(config, value, result):
    personal, fund = split(config)
    limit = config['levels'][-1][0]
    target = min(50*M,limit) if not value else next((t for t,_ in config['levels'] if t>value),limit)
    choices = ''.join(f'<button type="button" data-sales="{n}">{short(n*M)}</button>'
                      for n in (50,100,300,450,500,1000,5000,10000) if n*M<=limit)
    return f"""<section class="rw-box rw-sim" data-policy="{escape(json.dumps(config))}"
    data-base="{result['own'] if result else ''}">
    <div class="rw-head"><h2>Thử doanh số tháng</h2><label>Triệu đồng
    <input type="number" inputmode="decimal" min="0" step="any" value="{target//M}" aria-label="Doanh số giả định, triệu đồng"></label></div>
    <div class="rw-quick">{choices}</div><small data-rate></small><div aria-live="polite">
    {row('Thưởng NVKD · '+personal,'<output data-own>—</output>')}
    {row('Góp quỹ phòng · '+fund,'<output data-fund>—</output>')}
    <div data-change></div></div></section>"""


def personal_view(state, actor, period, today):
    config,closed = state['config'],state['closed']
    personal,fund = split(config)
    value, result = state['people'].get(actor,(0,calculate(0,config)))
    status = ('Đã xác nhận chi' if closed and closed[3] else 'Đã chốt · Chờ chi' if closed
              else 'Đủ điều kiện · Chờ chốt' if value else 'Chưa có đơn thanh toán đủ')
    heading = hero('Thưởng cá nhân · '+personal, cash(result['own']) if result else 'Chờ tỷ lệ', status,
                   [('Doanh số đủ điều kiện',short(value)),('Tổng thưởng',cash(result['total']) if result else '—'),
                    ('Góp quỹ · '+fund,cash(result['fund']) if result else '—')])
    target = next((v for v,_ in config['levels'] if v>value),None)
    if target:
        heading += goal('Mốc thưởng tiếp theo',short(target),value,target,'Doanh số còn thiếu',
                        short(target-value),'Đạt mốc này, thưởng tăng <b>'+cash(calculate(target,config)['own']-result['own'])+'</b>')
    else:
        heading += '<div class="rw-box">Đã đến mốc cuối của bảng. Phần vượt cần Giám đốc bổ sung tỷ lệ.</div>'
    details = ''.join(row(escape(number)+' · '+day,cash(v)) for _,_,number,v,day in state['entries'])
    pending = ''
    if period == today[:7] and state['pending']:
        projected = calculate(value + sum(r[3] for r in state['pending']),config)
        pending = '<section class="rw-box"><h2>Chờ thanh toán đủ</h2>'
        pending += row('Thưởng cá nhân dự kiến nếu thu đủ tất cả trong tháng',
                       cash(projected['own']) if projected else 'Chờ tỷ lệ')
        for _,_,number,v,paid in state['pending']:
            pending += row(escape(number)+' · Đã thu '+cash(paid)+' / '+cash(v),'Còn '+cash(v-paid))
        pending += '</section>'
    extra = ''
    if state['spent']:
        extra = '<section class="rw-box">'+row('Thưởng bổ sung từ quỹ phòng',cash(state['spent']))
        extra += row('Tổng thưởng của tôi',cash(result['own']+state['spent']))+'</section>'
    return f"""<div class="rw-grid">{heading}</div>{extra}
    <div class="rw-grid">{chart(state,actor,period)}{simulator(config,value,result)}</div>
    {pending}<details class="rw-box"><summary>Đối chiếu doanh số · {len(state['entries'])} đơn đã thu đủ</summary>
    {details}<small>Đơn mới và tái đơn được tính một lần vào ngày thu đủ. Đã loại phiếu thu bị hủy trước khi chốt.</small></details>"""


def form(state, csrf, period, action, caption, controls='', confirm='Tôi đã kiểm tra'):
    return f"""<form method="post" action="{URL}" class="rw-form">
    <input type="hidden" name="csrf" value="{escape(csrf)}"><input type="hidden" name="period" value="{period}">
    <input type="hidden" name="version" value="{state['version']}"><input type="hidden" name="action" value="{action}">
    {controls}<label class="rw-check"><input type="checkbox" name="confirm" value="yes" required>{confirm}</label>
    <button type="submit">{caption}</button></form>"""


def manager_view(db, state, period, today, csrf, role):
    pool,spent,closed = state['pool'],state['spent'],state['closed']
    personal,fund = split(state['config'])
    names = state['staff']
    def name(u):
        return escape(names.get(u,u))
    paid = bool(closed and closed[3])
    status = 'Đã xác nhận chi' if paid else 'Đã chốt' if closed else 'Tạm tính · Chưa chốt'
    intro = hero('Số dư quỹ',cash(pool-spent),status,[('Quỹ phòng · '+fund,cash(pool)),('Đã phân bổ',cash(spent)),
                                                 ('NVKD có doanh số',len(state['people']))])
    intro += goal('Tỷ lệ phân bổ','Quỹ phòng',spent,pool,'Đã phân bổ',cash(spent),
                  'Số dư sau phân bổ <b>'+cash(pool-spent)+'</b>')
    table = ''
    for u,(value,result) in state['people'].items():
        extra = sum(a[2] for a in state['allocations'] if a[1]==u and not a[6])
        table += row(name(u)+' · '+short(value),
                     f"NVKD {cash(result['own'])} · Quỹ {cash(result['fund'])}" if result else 'Chờ bổ sung tỷ lệ')
        if extra and result:
            table += row('Tổng gồm phân bổ cho '+name(u), cash(extra+result['own']))
    orders = ''.join(row(escape(n)+' · '+name(u)+' · '+day,cash(v)) for _,u,n,v,day in state['entries'])
    if not closed and today[:7]==period:
        orders += ''.join(row(escape(n)+' · '+name(u)+' · Chờ thu đủ',cash(v-paid_so))
                          for _,u,n,v,paid_so in state['pending'])
    choices = ''.join(f'<option value="{escape(u)}">{name(u)} · {escape(u)}</option>' for u in names)
    person = '<label>NVKD<select name="recipient" required><option value="">Chọn nhân viên</option>'+choices+'</select></label>'
    reason = '<label>Lý do<input name="reason" maxlength="240" required></label>'
    actions = history = ''
    if closed:
        actions += row('Chốt kỳ · '+escape(closed[1]),closed[2])
        if paid:
            actions += row('Đã chi · '+escape(closed[3])+' · '+escape(closed[5]),closed[4])
        elif not state['blocked']:
            if pool > spent:
                actions += form(state,csrf,period,'allocate','Phân bổ thưởng',person+
                                '<label>Số tiền (đồng)<input name="amount" inputmode="numeric" placeholder="Ví dụ 500.000" required></label>'+reason)
            if role == 'director':
                actions += '<details><summary>Xác nhận đã chi thưởng</summary>'+form(
                    state,csrf,period,'paid','Ghi nhận đã chi',
                    '<label>Chứng từ chi<input name="reason" required maxlength="240"></label>',
                    'Đã chi đủ cho cả kỳ. Khóa phân bổ và giữ nguyên số dư.')+'</details>'
    elif not state['blocked'] and period<today[:7] and state['entries']:
        actions += form(state,csrf,period,'close','Chốt kỳ thưởng',confirm='Đã đối chiếu từng đơn và người nhận. Chốt cố định số liệu kỳ này.')
    else:
        actions += '<p>Chốt sau khi hết tháng và đã đối chiếu doanh số. Quỹ được phân bổ sau khi chốt.</p>'
    for identity,u,value,why,actor,stamp,void_by,void_reason,void_at in state['allocations']:
        history += row(name(u)+' · '+escape(why),cash(value))+f'<small>{escape(actor)} · {stamp}</small>'
        if void_by:
            history += f'<small>Đã hủy · {escape(void_by)} · {void_at} · {escape(void_reason)}</small>'
        elif not paid and not state['blocked']:
            history += '<details><summary>Hủy phân bổ</summary>'+form(
                state,csrf,period,'void','Xác nhận hủy',f'<input type="hidden" name="entry" value="{identity}">'+reason)+'</details>'
    available = db.execute("""SELECT id,number FROM customer_pos WHERE id NOT IN (
                             SELECT po_id FROM sales_reward_orders) ORDER BY id DESC""")
    options = ''.join(f'<option value="{i}">{escape(n)}</option>' for i,n in available)
    assign = ''
    if options:
        assign = form(state,csrf,period,'assign','Ghi nhận NVKD',
                      '<label>Đơn chưa chốt<select name="po" required><option value="">Chọn đơn</option>'+options+'</select></label>'+person+reason)
    for n,u,a,r,stamp in db.execute("""SELECT p.number,x.owner,x.actor,x.reason,datetime(x.recorded,'+7 hours')
                        FROM sales_reward_assignments x JOIN customer_pos p ON p.id=x.po_id ORDER BY x.id DESC"""):
        assign += row(escape(n)+' · '+name(u)+' · '+escape(r),escape(a)+' · '+stamp)
    return f"""<div class="rw-grid">{intro}</div><section class="rw-box"><h2>Nguồn hình thành quỹ · NVKD {personal} / Quỹ {fund}</h2>
    {table or '<p>Chưa có đơn thu đủ trong kỳ.</p>'}<details><summary>Đối chiếu đơn bán hàng</summary>{orders}</details>
    <details><summary>Chỉ định NVKD và lịch sử thay đổi</summary>
    <small>Mặc định dùng người phụ trách CRM, sau đó đến người lập đơn nếu CRM để trống. Chỉ định riêng được ưu tiên.</small>{assign}</details></section>
    <div class="rw-grid"><section class="rw-box"><h2>Xử lý kỳ thưởng</h2>{actions}</section>
    <section class="rw-box"><h2>Lịch sử phân bổ</h2>{history or '<p>Chưa phân bổ.</p>'}</section></div>
    <details class="rw-box"><summary>Tính thử thưởng cho một NVKD</summary>{simulator(state['config'],0,None)}</details>"""


def settings(db,state,period,today,csrf,role):
    config = state['config']
    lines = ''.join(row('Từ '+short(n),pct(b)) for n,b in config['levels'])
    edit = ''
    if role=='director':
        revision = db.execute('SELECT coalesce(max(id),0) FROM sales_reward_policy').fetchone()[0]
        first = rewards.following(today[:7])
        future = rewards.policy(db,first)
        text = chr(10).join(f'{n//M} {pct(b)[:-1]}' for n,b in future['levels'])
        edit = '<details class="rw-box"><summary>Thiết lập chính sách từ kỳ sau</summary>'+form(
            state,csrf,period,'policy','Lưu chính sách',f"""
            <input type="hidden" name="revision" value="{revision}">
            <label>Hiệu lực từ tháng<input type="month" name="effective" min="{first}" value="{first}" required></label>
            <label>NVKD hưởng (%)<input type="number" name="personal" min="1" max="99" value="{future['personal']}" required></label>
            <label>Mốc triệu đồng và tỷ lệ thưởng (%)<textarea rows="10" name="rates" required>{text}</textarea></label>
            <small>Mỗi dòng một mốc, cách nhau bằng dấu cách. Dòng đầu bắt đầu từ 0. Dòng cuối là giới hạn đã duyệt.</small>""")
        for key,cfg,actor,stamp in db.execute("""SELECT period,config,actor,datetime(recorded,'+7 hours')
                                            FROM sales_reward_policy ORDER BY id DESC"""):
            c = json.loads(cfg)
            edit += '<details><summary>'+label(key)+' · '+escape(actor)+' · '+stamp+'</summary>'
            edit += row('NVKD / Quỹ',' / '.join(split(c)))+''.join(row(short(n),pct(b)) for n,b in c['levels'])+'</details>'
        edit += '</details>'
    return f"""<details class="rw-box"><summary>Bảng tỷ lệ · {label(period)}</summary>
    <p>Tính trên toàn bộ doanh số cá nhân đủ điều kiện trong tháng. Trên {short(config['levels'][-1][0])} chờ duyệt thêm mốc.</p>{lines}</details>{edit}"""


def desk(db,user,allowed,current):
    role = rewards.access(user,allowed)
    if not role:
        return ''
    if role=='director':
        return f'<section class="panel"><a href="{URL}">Quỹ thưởng chưa phân bổ →</a></section>'
    state = rewards.ledger(db,current[:7],current,user[0])
    result = state['people'].get(user[0],(0,calculate(0,state['config'])))[1]
    shown = cash(result['own']) if result else 'Chờ tỷ lệ'
    return f'<section class="panel"><a href="{URL}">Thưởng cá nhân tạm tính · <strong>{shown}</strong> →</a></section>'


def page(db,user,allowed,today,csrf,period,*,fund=False,error='',saved=False):
    role = rewards.access(user,allowed)
    if not role or (fund and role=='own'):
        raise PermissionError
    if not rewards.valid(period,today):
        raise ValueError
    manager = role=='director' or fund
    state = rewards.ledger(db,period,today,None if manager else user[0])
    tabs = ''
    if role=='manager':
        tabs = f'<a href="{URL}?period={period}&amp;view={"own" if manager else "fund"}">{"Thưởng của tôi" if manager else "Quỹ thưởng chưa phân bổ"}</a>'
    title = 'Quỹ thưởng chưa phân bổ' if manager else 'Thưởng của tôi'
    body = (manager_view(db,state,period,today,csrf,role) if manager else personal_view(state,user[0],period,today))
    warnings = ''.join(row(escape(n),msg+' '+key) for n,key,msg in state['review'] if not key or key==period)
    if state['blocked']:
        warnings += '<p>Chưa thể xử lý kỳ này. Kiểm tra mốc tối đa và các đơn có thay đổi.</p>'
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ('<p role="status">Đã lưu thay đổi.</p>' if saved else '')
    if warnings:
        warnings += '<small>Đơn cần có giá chốt hoặc giá trị hợp đồng do kế toán xác nhận tại Đơn bán hàng → Thanh toán.</small>'
    return f"""<div class="rw-dashboard"><div class="rw-head"><h1>{title}</h1>{tabs}
    <form method="get" action="{URL}"><input type="hidden" name="view" value="{'fund' if manager else 'own'}">
    <input aria-label="Tháng thưởng" type="month" name="period" value="{period}" min="2026-01" max="{today[:7]}" required>
    <button>Xem</button></form></div>{notice}
    {'<section class="rw-box"><h2>Cần đối chiếu</h2>'+warnings+'</section>' if warnings else ''}
    {body}{settings(db,state,period,today,csrf,role)}</div><script defer src="/sales-rewards.js"></script>"""
