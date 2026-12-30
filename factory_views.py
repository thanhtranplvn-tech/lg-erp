"""Role-specific pages for the factory registers."""
import json
from functools import partial
from datetime import date, timedelta
from html import escape

import factory_controls as fc
import quality
import quality_incidents
import so_tracking
from products import today
from factory_controls import TABS, URL, records

STATUS = {'approved':'Đã duyệt','superseded':'Đã thay thế','pending':'Chờ QA',
          'returned':'Trả bổ sung','suspended':'Tạm dừng'}


def e(value):
    return escape(str(value))


def link(url,title):
    return f'<a href="{e(url)}">{e(title)}</a>'


def text(k,label,kind='text',limit=100,required=True,*,values=None):
    value=e((values or {}).get(k,''))
    return (f'<label>{label}<input type="{kind}" name="{k}" maxlength="{limit}"'
            + (' required' if required else '') + f' value="{value}"></label>')


def select(k,label,options,required=True,*,values=None):
    selected=(values or {}).get(k,'')
    opts=''.join(f'<option value="{e(i)}"{" selected" if str(i)==selected else ""}>{e(t)}</option>' for i,t in options)
    return (f'<label>{label}<select name="{k}"' + (' required' if required else '')
            + f'><option value="">{"Chọn" if required else "Chưa liên kết"}</option>{opts}</select></label>')


def form(tab,csrf,body,buttons,rid=''):
    submit=''.join(f'<button name="action" value="{key}">{title}</button>' for key,title in buttons)
    return (f'<form method="post" action="{URL}"><input type="hidden" name="csrf" value="{e(csrf)}">'
            f'<input type="hidden" name="tab" value="{tab}"><input type="hidden" name="id" value="{e(rid)}">'
            f'<div class="profile-fields">{body}</div><div class="filters">{submit}</div></form>')


def block(title,body,opened=False):
    return f'<details class="panel"{" open" if opened else ""}><summary>{e(title)}</summary>{body}</details>'


def lot_label(r):
    return ' · '.join(filter(None,(r['code'],r['product'],r['order_code'])))


def create(db,access,tab,csrf,values):
    if not access['write'].get(tab):
        return ''
    values=values if values.get('action')=='submit' else {}
    entry=partial(text,values=values)
    choice=partial(select,values=values)
    title='Lập bản trình QA'
    if tab=='equipment':
        fields=(entry('code','Mã máy',limit=80)+entry('line','Dây chuyền như trên kế hoạch')+
                entry('expires','Hạn hiệu chuẩn','date')+entry('start','Bảo trì từ ngày (nếu có)','date',required=False)+
                entry('end','Đến hết ngày','date',required=False))
    elif tab=='suppliers':
        fields=(choice('supplier','Nhà cung cấp',db.execute('SELECT id,name FROM suppliers ORDER BY name'))+
                choice('material','Vật tư',db.execute("SELECT id,name||' · '||pack||' · '||unit FROM purchase_materials ORDER BY name"))+
                entry('site','Cơ sở cung ứng',limit=160)+entry('expires','Ngày đánh giá lại','date'))
    else:
        fields=choice('lot','Lô nguồn',((r['id'],lot_label(r)) for r in fc.lots(db,tab=='versions')))
        if tab=='versions':
            labels,filings=fc.versions(db,access)
            fields+=entry('code','Mã sản phẩm ổn định qua các phiên bản',limit=60)
            for key,name,source in (('primary','Mẫu in cấp 1',labels),('secondary','Mẫu in cấp 2',labels),
                                    ('filing','Hồ sơ sản phẩm',filings)):
                fields+=choice(key,name,((i,t[0]) for i,t in source.items()),False)
            fields+='<small>Dùng định mức lô đã được QA duyệt. Chỉ hiện tài liệu đủ quyền. Ghi rõ căn cứ với liên kết để trống.</small>'
        elif tab=='samples':
            title='Đăng ký mẫu lưu'
            fields+=entry('code','Mã mẫu')+entry('amount','Lượng mẫu và đơn vị')+entry('location','Vị trí lưu')+entry('due','Hạn kiểm tra','date')
        else:
            title='Gắn lô vào sự cố hoặc khiếu nại'
            fields+=choice('incident','Hồ sơ đang xử lý',((r['id'],quality_incidents.code(r['id'])+' · '+r['description'][:90])
                for r in quality_incidents.rows(db,access['user']) if r['state'] not in ('draft','complete')))
            fields+=entry('reference','Căn cứ liên kết',limit=240)
    if tab not in ('samples','trace'):
        fields+=entry('document','Số chứng từ hoặc mã tài liệu',limit=180)
        fields+=f'<label>Căn cứ và nội dung thay đổi<textarea required rows="2" name="reason" maxlength="600">{e(values.get("reason",""))}</textarea></label>'
    return block('+ '+title,form(tab,csrf,fields,[('submit',title)]),bool(values))


def schedule(db):
    items=[]
    index=fc.schedule_index(db,today())
    for plan in sorted((p for group in index[0].values() for p in group),key=lambda p:p['start']):
        risks=fc.plan_risks(db,plan,index)
        if risks:
            items.append('<li>'+link(f'/production-plans/{plan["id"]}',plan['line']+' · '+plan['product'])+
                         f'<p>{e(" · ".join(risks))}</p></li>')
    return block(f'Lịch sản xuất cần rà · {len(items)}', '<ul>'+''.join(items)+'</ul>'+
                 '<small>Đối chiếu lịch máy và hạn vật tư khách đã giữ theo lệnh liên kết kế hoạch. Kiểm tra lại ca và ngày cấp thực tế.</small>',bool(items))


def supply_table(db):
    rows=[]
    for name,material,lots,late,fail,price,unit in db.execute("""SELECT s.name,m.name,count(*),
            sum(CASE WHEN b.expected_arrival<>'' AND date(l.logged_at,'+7 hours')>b.expected_arrival THEN 1 ELSE 0 END),
            sum(CASE WHEN q.status IN ('qa_fail','held','rejected') THEN 1 ELSE 0 END),
            (SELECT j.unit_price FROM purchase_budget_items j JOIN purchase_budget_suppliers z ON z.id=j.supplier_id
             JOIN purchase_budget_receipts a ON a.item_id=j.id JOIN material_lots x ON x.id=a.material_lot_id
             WHERE z.supplier_ref=s.id AND j.material_ref=m.id ORDER BY x.logged_at DESC,x.id DESC LIMIT 1),m.unit
            FROM purchase_budget_receipts b JOIN purchase_budget_items i ON i.id=b.item_id
            JOIN purchase_budget_suppliers ps ON ps.id=i.supplier_id JOIN suppliers s ON s.id=ps.supplier_ref
            JOIN material_lots l ON l.id=b.material_lot_id JOIN purchase_materials m ON m.id=l.material_id
            LEFT JOIN quality_lots q ON q.material_lot_id=l.id GROUP BY s.id,m.id ORDER BY s.name,m.name"""):
        rows.append(f'<li><b>{e(name)} · {e(material)}</b><p>{lots} lô nhập · {late} ghi nhận trễ · {fail} lô đang không đạt, giữ hoặc loại'
                    + (f' · Giá dự chi gần nhất {e(price)} đ/{e(unit)}' if price else '')+'</p></li>')
    return block(f'Lịch sử nhận theo dự chi · {len(rows)} cặp nguồn và vật tư',
                 '<p>So ngày ghi nhập với ngày hẹn trên dòng dự chi. Cần đối chiếu ngày giao thực tế khi nhập muộn.</p><ul>'+''.join(rows)+'</ul>')


def register(db,tab,access,csrf,values):
    body=[]
    if tab=='suppliers':
        body.append('<p class="panel">Tạm dừng nguồn cung sẽ chặn cấp vật tư và bắt đầu sản xuất với đúng cặp '
                    'nhà cung cấp và vật tư. QA có thể duyệt lại nguồn ở phiên bản mới hoặc duyệt ngoại lệ '
                    'từng lô trong hồ sơ chất lượng.</p>')
        if quality.can_view(quality.scope_for(access['user'], access['allowed'])):
            blocked = [link(f'{quality.URL}/{key}', f'{title} · V{version} · Lô {code}')
                for key, title, version, code in db.execute("""SELECT b.lot_id,f.title,b.version,r.lot
                    FROM quality_source_blocks b JOIN factory_reviews f ON f.id=b.review_id
                    JOIN quality_lots q ON q.id=b.lot_id JOIN material_lots r ON r.id=q.material_lot_id
                    WHERE r.expiry>=? ORDER BY f.title,r.lot""",(today(),))]
            if blocked:
                body.append(block(f'Lô chờ QA rà soát nguồn cung · {len(blocked)}',
                                  ''.join(f'<p>{item}</p>' for item in blocked),True))
    if tab=='equipment':
        body.append(schedule(db))
    if tab=='suppliers' and ('purchasing' in access['allowed'] or 'overview' in access['tabs']):
        body.append(supply_table(db))
    body.append(create(db,access,tab,csrf,values))
    entries=list(records(db,"SELECT * FROM factory_reviews WHERE kind=? ORDER BY status='pending' DESC,id DESC",(tab,)))
    if not entries:
        body.append('<p class="panel">Chưa có bản trình. Chỉ dùng hồ sơ đã được phê duyệt theo quy trình nhà máy.</p>')
    materials=dict(db.execute('SELECT id,name FROM purchase_materials')) if tab=='versions' else {}
    for row in entries:
        info=json.loads(row['details'])
        pending=row['status']=='pending'
        text_status=STATUS[row['status']]
        if row['expires'] and row['expires']<today():
            text_status+=' · Quá hạn'
        detail=f'<p>Người trình {e(row["author"])} · {e(row["created"])} UTC · {e(row["document"])}</p><p>{e(info["reason"])}</p>'
        if row['expires']:
            detail+=f'<p>Hạn {e(row["expires"])}</p>'
        if tab=='versions':
            detail+=link(f'/records/quality-lots/{info["lot"]}',f'Lô #{info["lot"]} · Định mức V{info["spec"]} · {info["basis"]}')
            names={'primary':'Bao bì 1','secondary':'Bao bì 2','filing':'Hồ sơ RA'}
            detail+='<p>'+' · '.join(f'{names[key]} · {e(info["links"].get(key,"Chưa liên kết"))}' for key in names)+'</p>'
            previous=next((r for r in entries if r['subject']==row['subject'] and r['version']<row['version']
                           and r['status'] in ('approved','superseded','suspended')),None)
            before=json.loads(previous['details']) if previous else {}
            if before:
                delta=[label for key,label in names.items() if before['links'].get(key)!=info['links'].get(key)]
                old={m:(q,a) for m,q,a in before['lines']}
                new={m:(q,a) for m,q,a in info['lines']}
                delta.extend(materials.get(k,str(k)) for k in sorted(set(old)|set(new)) if old.get(k)!=new.get(k))
                detail+=f'<p>Khác V{previous["version"]} theo lượng cả lô · {e(", ".join(delta) or "Không đổi dòng hoặc liên kết")}</p>'
                impact=fc.impact(db,before)
                if impact:
                    detail+=block('Lô và lệnh cần đối chiếu với mẫu cũ', '<ul>'+''.join(f'<li>{e(i)}</li>' for i in impact)+'</ul>')
            if row['status'] in ('pending','approved'):
                try:
                    fc.validate_source(db,info)
                except ValueError as error:
                    detail+=f'<p class="alert">{e(error)}</p>'
        elif tab=='equipment':
            detail+=f'<p>{e(info["line"])} · Bảo trì {e(info["start"] or "chưa hẹn")} {e(info["end"])}</p>'
        else:
            detail+=f'<p>Cơ sở {e(info["site"])}</p>'
        if row['reviewer']:
            detail+=f'<p>QA · {e(row["reviewer"])} · {e(row["decided"])} UTC · {e(row["decision"])}</p>'
        if access['approve'] and (pending and row['author']!=access['actor'] or row['status']=='approved'):
            buttons=[('approve','QA duyệt'),('return','Trả bổ sung')] if pending else [('suspend','Tạm dừng áp dụng')]
            detail+=form(tab,csrf,text('decision','Căn cứ quyết định',limit=600),buttons,row['id'])
        title=info.get('code','')+' '+row['title']
        body.append(block(f'{text_status} · {title.strip()} · V{row["version"]}',detail,pending))
    return ''.join(body)

def samples(db,access,csrf,values):
    result=[create(db,access,'samples',csrf,values)]
    rows=records(db,"""SELECT s.*,coalesce(l.lot,q.lot_code) lot_code,coalesce(m.name,o.product) product
         FROM factory_samples s JOIN quality_lots q ON q.id=s.lot
         LEFT JOIN material_lots l ON l.id=q.material_lot_id LEFT JOIN purchase_materials m ON m.id=l.material_id
         LEFT JOIN manufacturing_orders o ON o.id=q.order_id ORDER BY s.closed IS NOT NULL,s.due,s.id""")
    for r in rows:
        detail=link(f'/records/quality-lots/{r["lot"]}',r['lot_code']) +f' · {e(r["amount"])} · {e(r["location"])} · {e(r["author"])}'
        if r['closed']:
            detail+=f'<p>QA · {e(r["closed_by"])} · {e(r["closed"])} UTC · {e(r["evidence"])}</p>'
        elif access['approve']:
            detail+=form('samples',csrf,text('evidence','Biên bản và kết quả xử lý',limit=300),[('close','Xác nhận đã xử lý')],r['id'])
        state='Đã xử lý' if r['closed'] else 'Đến hạn' if r['due']<=today() else 'Đang lưu'
        result.append(block(f'{state} · {r["code"]} · {r["product"]} · {r["due"]}',detail))
    if len(result)==1:
        result.append('<p class="panel">Chưa đăng ký mẫu lưu.</p>')
    return ''.join(result)


def trace(db, access, csrf, query, values):
    body=create(db,access,'trace',csrf,values)
    lot=query.get('lot',[''])[0]
    picker=select('lot','Tra lô vật tư hoặc thành phẩm',((r['id'],lot_label(r)) for r in fc.lots(db)),values={'lot':lot})
    body+=f'<form class="panel filters" method="get"><input type="hidden" name="tab" value="trace">{picker}<button>Truy xuất</button></form>'
    if not lot.isdecimal() or len(lot)>17:
        if access['write']['trace'] or access['user'][4]=='management':
            recent = [link(f'{URL}?tab=trace&lot={key}',quality_incidents.code(i)+' · '+code)
                      for i,key,code in db.execute("""SELECT x.incident,x.lot,coalesce(m.lot,q.lot_code)
                        FROM incident_lots x JOIN quality_lots q ON q.id=x.lot
                        LEFT JOIN material_lots m ON m.id=q.material_lot_id ORDER BY x.rowid DESC LIMIT 20""")]
            if recent:
                body+=block('Liên kết sự cố gần đây',''.join(f'<p>{a}</p>' for a in recent),True)
        return body
    origin=quality.record_rows(db,int(lot)).fetchone()
    if not origin:
        return body+'<p class="alert">Không tìm thấy lô.</p>'
    body+=f'<section class="panel"><h2>{e(origin["title"])} · {e(origin["code"])}</h2>'
    body+=link(f'{quality.URL}/{lot}','Mở hồ sơ chất lượng')+'<p>Chỉ đối chiếu dữ liệu. Việc tra cứu không thay đổi trạng thái lô.</p>'
    if access['write']['trace'] or access['user'][4]=='management':
        for i,ref,actor in db.execute("SELECT incident,reference,actor FROM incident_lots WHERE lot=?",(lot,)):
            body+=f'<p>{link(f"{quality_incidents.URL}/{i}",quality_incidents.code(i))} · {e(ref)} · {e(actor)}</p>'
    body+='</section>'
    outputs=[int(lot)]
    if origin['material_lot_id']:
        outputs=[v[0] for v in db.execute('SELECT lot_id FROM quality_material_use WHERE material_id=?',(lot,))]
        if not outputs:
            body+='<p class="panel">Chưa ghi nhận lô sản xuất dùng vật tư này.</p>'
    for identity in outputs:
        r=quality.record_rows(db,identity).fetchone()
        if not r:
            continue
        body+='<section class="panel"><h3>'+link(f'{quality.URL}/{identity}',r['code']+' · '+r['title'])+'</h3>'
        body+=f'<p>{e(r["customer"] or r["own_sku"] or "")} · {e(quality.state_label(r))}</p>'
        raw=quality.material_links(db,identity,for_material=False)
        body+='<p>Vật tư · '+(' · '.join(link(f'{URL}?tab=trace&lot={k}',code) for k,_,code,*_ in raw) or 'Chưa cấp')+'</p>'
        if r['own_sku_id']:
            body+='<p>Hàng Life Gift · theo dõi xuất theo đơn giữ hàng.</p>'
            for ref,client,qty,actor,stamp in quality.shipments(db,r):
                body+=f'<p>{e(ref)} · {e(client)} · Xuất {qty} {e(r["unit"])}</p>'
        else:
            received=intercepted=recalled=0
            detail=''
            for d in fc.dispatch_detail(db,identity):
                received+=d['received']
                intercepted+=d['intercepted']
                recalled+=d['recalled']
                detail+=(f'<li>{e(d["reference"])} · Xuất {d["quantity"]} · Nhận {d["received"]} · '
                         f'Chặn trước giao {d["intercepted"]} · Thu hồi từ khách {d["recalled"]} · '
                         f'Lần nhận cuối {e(d["received_on"] or "Chưa xác nhận")}</li>')
            body+=(f'<p><b>{e(r["unit"])}</b> · Chưa xuất {r["output"]-r["dispatched"]} · '
                   f'Xuất chờ nhận {r["dispatched"]-received-intercepted} · Khách nhận {received} · '
                   f'Kho nhận lại {intercepted+recalled} · Khách còn giữ {received-recalled}</p><ul>{detail}</ul>')
        body+='</section>'
    return body


def margin_overview(db, deliveries):
    """Use the latest review per SO. Missing/stale reviews must never count as zero cost."""
    def dong(amount):
        return f'{amount:,} đ'.replace(',', '.')

    def rate(profit, revenue):
        return f'{profit * 100 / revenue:.1f}%'.replace('.', ',') if revenue else '—'

    missing, alerts, clients = [], [], {}
    for po, number, customer, name, basis, net, planned, actual, materials, production, other in db.execute("""
            SELECT p.id,p.number,c.id,c.name,s.basis,s.revenue,s.planned,s.materials+s.production+s.other,
                   s.materials,s.production,s.other
            FROM customer_pos p JOIN customers c ON c.id=p.customer_id
            LEFT JOIN so_margin_reviews s ON s.id=(SELECT max(r.id) FROM so_margin_reviews r WHERE r.po_id=p.id)
            ORDER BY p.id DESC"""):
        order = link(f'/records/customer-pos/{po}#so-finance', number)
        if basis is None:
            counts = deliveries.get(po)
            if counts and counts[0] and counts[0] == counts[1]:
                missing.append(f'{order} · {e(name)} · Đã nhận đủ, chưa chốt vốn')
            continue
        if so_tracking.pricing_basis(db, po)[0] != basis:
            missing.append(f'{order} · {e(name)} · Đơn đã đổi, cần đối chiếu lại')
            continue
        profit = net - actual
        approved = fc.plan_costs(db, po)
        base_net, base_cost = approved or (net, planned)
        lower = base_net and profit * base_net < (base_net - base_cost) * net
        delta = profit - (base_net - base_cost)
        rows = (('Doanh thu thuần', dong(base_net), dong(net)), ('Giá vốn', dong(base_cost), dong(actual)),
                ('Lãi gộp', dong(base_net-base_cost), dong(profit)),
                ('Biên lãi', rate(base_net-base_cost, base_net), rate(profit, net)))
        table = ''.join(f'<tr><th scope="row">{k}</th><td>{v}</td><td>{v2}</td></tr>' for k,v,v2 in rows)
        warning = lower or profit < 0 or actual > planned or actual > base_cost
        detail = (f'<section class="margin-order"><strong>{order} · {e(name)}</strong>'
                  f'<table><thead><tr><th>Chỉ tiêu</th><th>{"Báo giá" if approved else "Dự toán KT"}</th>'
                  f'<th>Thực tế</th></tr></thead><tbody>{table}</tbody></table>'
                  f'<b class="{"margin-warn" if warning else "margin-ok"}">Chênh lãi {dong(delta)} · Chênh vốn {dong(actual-base_cost)}</b>'
                  f'<small>Vật tư {dong(materials)} · Sản xuất {dong(production)} · Khác {dong(other)}</small></section>')
        if warning:
            alerts.append(detail)
        client = clients.setdefault(customer, dict(name=name, revenue=0, profit=0, orders=[]))
        client['revenue'] += net
        client['profit'] += profit
        client['orders'].append(detail)
    groups = []
    for item in sorted(clients.values(), key=lambda c: c['profit']):
        title = (f"{item['name']} · {len(item['orders'])} đơn · Lãi {dong(item['profit'])}"
                 f" · {rate(item['profit'], item['revenue'])}")
        groups.append(block(title, ''.join(item['orders'])))
    return (block(f'Chờ đối chiếu giá vốn · {len(missing)}',
                  ''.join(f'<p>{s}</p>' for s in missing) or 'Chưa có đơn cần xử lý.', bool(missing))
            + block(f'Đơn lỗ, vượt vốn hoặc giảm biên lãi · {len(alerts)}',
                    ''.join(alerts) or 'Chưa có ngoại lệ đã đối chiếu.', bool(alerts))
            + block(f'Lãi gộp theo khách hàng · {len(groups)}',
                    '<p>Tất cả kỳ · Chỉ gồm đơn đã đối chiếu còn hiệu lực. Biên lãi = tổng lãi gộp / tổng doanh thu thuần.</p>'
                    + ''.join(groups)))


def overview(db):
    now=today()
    alerts=[]
    summary=so_tracking.delivery_summary(db)
    due=complete=0
    for i,number,customer,deadline in db.execute("""SELECT p.id,p.number,c.name,p.delivery FROM customer_pos p
            JOIN customers c ON c.id=p.customer_id WHERE p.delivery<>'' AND p.delivery<=? ORDER BY p.delivery""",(now,)):
        status,label=so_tracking.delivery_status(summary.get(i),deadline,now)
        if deadline.startswith(now[:7]):
            due+=1
            complete+=status=='ontime'
        if status not in ('ontime','late'):
            alerts.append((f'/records/customer-pos/{i}',number+' · '+customer,label+' · '+deadline))
    out=block('Giao hàng đến hạn còn thiếu xác nhận · '+str(len(alerts)),
               ''.join(f'<p>{link(url,title)} · {e(message)}</p>' for url,title,message in alerts) or 'Chưa có ngoại lệ.',bool(alerts))
    out += margin_overview(db, summary)
    hold=list(db.execute("""SELECT q.id,coalesce(m.lot,q.lot_code),q.status FROM quality_lots q
              LEFT JOIN material_lots m ON q.material_lot_id=m.id WHERE q.status IN ('held','qa_fail','retest') ORDER BY q.id DESC"""))
    out+=block('Chất lượng cần xử lý · '+str(len(hold)),''.join('<p>'+link(f'{quality.URL}/{i}',code)+' · '+e(quality.STATES[state][0])+'</p>'
               for i,code,state in hold) or 'Không có lô cần xử lý.')
    cutoff=(date.fromisoformat(now)+timedelta(days=30)).isoformat()
    issues=list(db.execute("""SELECT kind,title,expires FROM factory_reviews WHERE status='approved'
            AND expires<>'' AND expires<=? ORDER BY expires""",(cutoff,)))
    out+=block('Hiệu chuẩn và nguồn cung đến hạn trong 30 ngày hoặc đã quá hạn · '+str(len(issues)),
               ''.join(f'<p>{link(URL+"?tab="+kind,title)} · {e(day)}</p>' for kind,title,day in issues) or 'Không có hạn cần xử lý.')
    pending=dict(db.execute("SELECT kind,count(*) FROM factory_reviews WHERE status='pending' GROUP BY kind"))
    waiting=sum(pending.values())
    if waiting:
        out='<section class="panel" id="waiting"><h2>Chờ QA duyệt</h2>'+''.join(
            '<p>'+link(URL+'?tab='+kind,f'{TABS[kind]} · {count}')+'</p>'
            for kind,count in pending.items())+'</section>'+out
    unchecked=db.execute("""SELECT count(*) FROM customer_material_balances b
        LEFT JOIN material_lots m ON m.material_id=b.material AND m.lot=b.batch
        LEFT JOIN quality_stock_tags t ON t.material_lot_id=m.id
        LEFT JOIN quality_lots q ON q.material_lot_id=m.id
        WHERE b.remaining>0 AND (m.id IS NULL OR t.owner_id IS NOT b.customer OR q.status IS NOT 'released'
        OR b.held OR m.expiry<? OR (b.expires<>'' AND b.expires<?))""",(now,now)).fetchone()[0]
    if unchecked:
        out+=block(f'Vật tư khách cần đối chiếu · {unchecked}',link('/purchase-materials/customer-stock',
                   'Xem sổ kho khách · Kiểm tra mã lô, chủ hàng, hạn dùng và trạng thái QA'),True)
    samples_due=db.execute('SELECT count(*) FROM factory_samples WHERE due<=? AND closed IS NULL',(now,)).fetchone()[0]
    boxes=[('Nhận đủ đúng hẹn',f'{complete}/{due}' if due else '—','Đơn đến hạn tháng này tới hôm nay','/records/customer-pos'),
           ('Chờ QA duyệt',waiting,'Phiên bản, nguồn cung và máy','#waiting' if waiting else URL+'?tab=versions'),
           ('Mẫu cần xử lý',samples_due,'Đến hạn và quá hạn',URL+'?tab=samples')]
    return '<div class="fc-metrics">'+''.join(f'<a href="{e(url)}">{label}<b>{count}</b><small>{note}</small></a>'
                                            for label,count,note,url in boxes)+'</div>'+out+schedule(db)


def page(db,access,csrf,query,error='',values=None):
    tabs=access['tabs']
    if not tabs:
        raise PermissionError
    tab=query.get('tab',[tabs[0]])[0]
    if tab not in tabs:
        raise PermissionError
    links=''.join(f'<a href="{URL}?tab={k}" aria-current="{str(k==tab).lower()}">{TABS[k]}</a>' for k in tabs)
    if tab=='overview':
        body=overview(db)
    elif tab=='samples':
        body=samples(db,access,csrf,values or {})
    elif tab=='trace':
        body=trace(db,access,csrf,query,values or {})
    else:
        body=register(db,tab,access,csrf,values or {})
    copy={'overview':'Mở từng ngoại lệ để giao đúng người đối chiếu. Đơn thiếu chứng từ nhận chưa được tính giao đủ.',
          'equipment':'Dùng đúng tên dây chuyền trên kế hoạch. Lịch trùng ngày là cảnh báo để đối chiếu ca máy.',
          'suppliers':'Theo dõi phê duyệt theo nhà cung cấp và vật tư. Thay đổi cơ sở cần trình bản mới.',
          'versions':'Đối chiếu định mức lô với mẫu in và hồ sơ RA. Phiên bản đã duyệt không tự thay đổi các lệnh đã phát hành.',
          'trace':'Tra từ vật tư đến lô thành phẩm và đợt giao, hoặc từ thành phẩm về nguồn.',
          'samples':'Theo dõi vị trí và hạn kiểm tra. Thao tác đóng chỉ ghi nhận kết quả xử lý theo biên bản.'}
    feedback=f'<p role="alert" class="alert">{e(error)}</p>' if error else ''
    if not error and query.get('saved')==['1']:
        feedback='<p role="status" class="fc-success">Đã ghi nhận và cập nhật danh sách.</p>'
    return f"""<div class="factory"><header><h1>Kiểm soát vận hành</h1>
    <p>{copy[tab]}</p></header><nav aria-label="Kiểm soát vận hành">{links}</nav>{feedback}{body}</div>"""
