"""15-minute review based on the records each lead may already open in Workplace."""
from datetime import date, timedelta
from html import escape as e
import json
import sqlite3

from auth import DEPARTMENTS, is_ceo, user_departments
from ceo_tasks import TASKS, task_row
from home_chrome import home_icon
import production_plans
import sales_followup
import task_checkpoints
from workplace import team_scope

URL = '/workplace?review=standup'
PLANS = '/production-plans?state=schedule_risk#planning-table'


def initialize(db):
    # Never copy titles, names, comments or customer information to the comparison list.
    db.execute("""CREATE TABLE IF NOT EXISTS workplace_review_weeks (
        username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        scope TEXT NOT NULL, started TEXT NOT NULL, ends TEXT NOT NULL, baseline TEXT NOT NULL,
        PRIMARY KEY (username,scope,started)
    )""")


def scope_for(user, allowed, assignment):
    if 'tasks' not in allowed:
        return ''
    if is_ceo(user):
        return 'executive'
    if user[4] in DEPARTMENTS and assignment in (user[4], '*'):
        return user[4]
    return ''


def review_end(db, today):
    day = date.fromisoformat(today)
    holidays = {r[0] for r in db.execute('SELECT day FROM manufacturing_holidays WHERE day>=?', (today,))}
    count = 0
    while True:
        if day.weekday()<5 and day.isoformat() not in holidays:
            count += 1
            if count == 7:
                return day.isoformat()
        day += timedelta(days=1)


def _week(db, actor, scope):
    return db.execute("""SELECT started,ends,baseline FROM workplace_review_weeks
        WHERE username=? AND scope=? ORDER BY started DESC LIMIT 1""", (actor,scope)).fetchone()


def _tasks(db, user, scope, today, baseline=()):
    # Scope is always derived on the server. A prior inclusion never grants read access.
    if not scope:
        raise PermissionError
    args = dict(actor=user[0],admin=user[1]=='admin',teams=team_scope(user_departments(user)),room=scope)
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    sql = TASKS + " AND (:room='executive' OR tasks.department=:room)"
    if not baseline:
        sql += " AND tasks.status<>'complete'"
    rows = {}
    day = date.fromisoformat(today)
    for r in cursor.execute(sql, args):
        if r['department'] not in DEPARTMENTS:
            continue
        uid = str(r['id'])
        if r['status']=='complete' and uid not in baseline:
            continue
        row = task_row(r, day, include_history=uid in baseline)
        if row:
            rows[uid] = dict(row, created=r['created'], state=r['status'], received=r['received'])
    return rows


def _baseline(rows):
    return {key:[r['created'],r['due']] for key,r in rows.items() if 'late' in r['flags']}


def start(db, user, allowed, today, assignment, fields):
    scope = scope_for(user, allowed, assignment)
    if not scope:
        raise PermissionError
    with db:
        db.execute('BEGIN IMMEDIATE')
        viewer = db.execute("""SELECT username,role,modules,full_name,department,position FROM users
            WHERE username=? AND active=1 AND locked=0""", (user[0],)).fetchone()
        if not viewer or tuple(viewer) != tuple(user):
            raise PermissionError
        if fields.get('review_day') != today:
            raise ValueError('Đã sang ngày mới. Mở lại Giao ban để kiểm tra danh sách.')
        existing = _week(db, user[0], scope)
        if existing and existing[1]>=today:
            return
        baseline = _baseline(_tasks(db,user,scope,today))
        if not baseline:
            raise ValueError('Không còn việc quá hạn xử lý để bắt đầu theo dõi.')
        db.execute('INSERT INTO workplace_review_weeks VALUES(?,?,?,?,?)',
                   (viewer[0],scope,today,review_end(db,today),json.dumps(baseline)))


def desk(db, user, allowed, today, assignment):
    scope = scope_for(user,allowed,assignment)
    if not scope:
        return ''
    week = _week(db,user[0],scope)
    label = 'Giao ban 15 phút'
    extra = 'Việc trễ và vướng mắc' if not week else 'Đối chiếu đợt ' + task_checkpoints.day(week[0])
    room = 'Liên phòng' if scope=='executive' else DEPARTMENTS[scope]
    return (f'<a class="ops-launch" href="{URL}">{home_icon("users")}<span><strong>{label}</strong>'
            f'<small>{e(room)} · {extra}</small></span>{home_icon("arrow-right")}</a>')


def _signals(db,user,allowed,today):
    cards = []
    def card(href, heading, detail):
        cards.append(f'<a href="{e(href)}"><b>{e(heading)} →</b><span>{e(detail)}</span></a>')

    role = production_plans.plan_read_role(user,allowed)
    if role in production_plans.PLAN_LEADS:
        plans = production_plans.schedule_index(db,role,today)
        if plans:
            card(PLANS,f'{len(plans)} kế hoạch cần rà lịch','Kiểm tra mốc giao, phản hồi của phòng và ngày có vật tư.')
    groups = sales_followup.pending_groups(db,user,allowed,today)
    if groups:
        total = sum(g['count'] for g in groups)
        approved = sum(r['state']=='final_approved' for g in groups for r in g['rows'])
        card(sales_followup.PENDING_URL,f'{total} báo giá quá hẹn · {len(groups)} khách',
             f'{approved} đã duyệt cuối. Đối chiếu việc gửi trước khi liên hệ.' if approved
             else 'Chốt thông tin còn thiếu và người trả lời khách.')
    return '<nav class="ops-signals" aria-label="Hồ sơ cần đối chiếu">' + ''.join(cards) + '</nav>' if cards else ''


def _item(row, point=None, original=''):
    due = row['due']
    flags = row['flags']
    facts = [DEPARTMENTS[row['team']], row['owner'] or 'Chưa có người phụ trách']
    if original:
        facts.append('Hạn đầu đợt ' + task_checkpoints.day(original))
    if due and due!=original:
        facts.append(('Hạn đã đổi ' if original else 'Hạn xử lý ') + task_checkpoints.day(due))
    if 'done' in flags:
        label = 'Đã hoàn tất'
        action = 'Đối chiếu kết quả và thời điểm hoàn tất.'
    elif 'unassigned' in flags:
        label = 'Cần phân công'
        action = 'Xác nhận một người phụ trách và ngày nhận việc.'
    elif row['state']=='waiting':
        label = 'Chờ nhận việc'
        action = 'Xác nhận lại người nhận sau bàn giao.'
        if row['response_due'] and not row['received']:
            action = 'Hạn phản hồi lần đầu ' + task_checkpoints.day(row['response_due'])
    elif point:
        label = 'Đang vướng' if point['blocker'] else 'Đã hẹn'
        action = ('Chờ ' + point['blocker'] + ' · ' if point['blocker'] else '') + point['step']
        facts.append('Báo lại ' + task_checkpoints.day(point['revisit']))
        if due and point['revisit']>due:
            label += ' · Hẹn sau hạn'
    elif 'cooperation' in flags:
        label = 'Chờ phối hợp'
        action = 'Xác minh phần còn thiếu và hẹn ngày báo lại.'
    else:
        label = 'Đang xử lý'
        action = 'Ghi bước tiếp theo và ngày báo lại trong Cập nhật tiến độ.'
    return (f'<li><a href="{e(row["href"])}"><b>{e(row["title"])}</b><strong>{e(label)}</strong>'
            f'<small>{e(" · ".join(facts))}</small><span>{e(action)} →</span></a></li>')



def page(db, user, allowed, today, assignment, csrf):
    scope = scope_for(user,allowed,assignment)
    if not scope:
        raise PermissionError
    week = _week(db, user[0], scope)
    original = json.loads(week[2]) if week else {}
    rows = _tasks(db,user,scope,today,original)
    points = task_checkpoints.active(db,(int(k) for k in rows))
    same = {k for k, (created,_) in original.items() if k in rows and rows[k]['created']==created}
    late = set(_baseline(rows))
    blocked = {str(k) for k,p in points.items() if p['blocker']}
    due = {str(k) for k,p in points.items() if p['revisit']<=today or
           (rows[str(k)]['due'] and p['revisit']>rows[str(k)]['due'])}
    need_owner = {k for k,r in rows.items() if 'unassigned' in r['flags']}
    response = {k for k,r in rows.items() if 'response_late' in r['flags']}
    waiting = {k for k,r in rows.items() if 'cooperation' in r['flags']}
    room = 'Liên phòng trong quyền xem' if scope=='executive' else DEPARTMENTS[scope]
    metrics = ''.join(f'<li><b>{n}</b>{text}</li>' for n,text in (
        (len(late),'Quá hạn xử lý'), (len(blocked),'Đã báo vướng'), (len(need_owner),'Cần phân công')))
    groups = []
    def render(keys):
        def order(k):
            return (k not in need_owner, k not in blocked, rows[k]['due'] or '9999', int(k))
        return '<ul class="ops-list">' + ''.join(
            _item(rows[k], points.get(int(k)), original[k][1] if k in same else '')
            for k in sorted(keys,key=order)) + '</ul>'

    if week:
        done = {k for k in same if 'done' in rows[k]['flags']}
        shifted = {k for k in same if rows[k]['due'] != original[k][1]}
        gap = len(original)-len(same)
        status = 'Đang theo dõi' if today<=week[1] else 'Đối chiếu sau đợt'
        extra = (f'<p>{gap} việc không còn đối chiếu được trong phạm vi này. Kiểm tra chuyển phòng, '
                 'kết thúc có lý do hoặc quyền xem. Không tính các việc này là hoàn tất.</p>') if gap else ''
        groups.append(f"""<section class="ops-week"><h2>{status} · {task_checkpoints.day(week[0])} - {task_checkpoints.day(week[1])}</h2>
<p><b>{len(done)}/{len(original)} đã hoàn tất</b> · {len(same-done)} còn mở · {len(shifted)} khác hạn đầu đợt</p>
<p>Đối chiếu theo tình trạng hiện tại. Việc đổi hạn vẫn nằm trong nhóm, kể cả khi hết trễ.</p>{extra}
{render(same-done) if same-done else ''}
{'<details><summary>Đã hoàn tất ('+str(len(done))+')</summary>'+render(done)+'</details>' if done else ''}</section>""")
    if late and (not week or today>week[1]):
        groups.append(f"""<form method="post" action="/workplace/queue" class="ops-start">
<input type="hidden" name="csrf" value="{e(csrf)}"><input type="hidden" name="review_day" value="{today}">
<p>Lưu riêng danh sách việc quá hạn xử lý và hạn hiện tại lúc bấm. Theo dõi 7 ngày làm việc, trừ cuối tuần và ngày nghỉ trên lịch sản xuất. Không đổi hồ sơ hay gửi thông báo.</p>
<button name="action" value="start_review">{'Bắt đầu đợt mới' if week else 'Theo dõi 7 ngày'}</button></form>""")
    for heading,keys in [('Quá hạn ngoài danh sách đầu đợt' if week else 'Quá hạn xử lý', late-same),
                         ('Cần phối hợp, phân công hoặc báo lại', (blocked|due|need_owner|response|waiting)-late-same)]:
        if keys:
            groups.append(f'<section><h2>{heading} · {len(keys)}</h2>{render(keys)}</section>')
    if not groups:
        groups.append('<p>Chưa thấy việc thường cần giao ban. Kiểm tra thêm tiến độ trên hồ sơ chuyên môn.</p>')
    return f"""<div class="ops-review"><header><small>{e(room)} · {task_checkpoints.day(today)}</small>
<h1>Giao ban 15 phút</h1><p>Chốt người xử lý, kết quả cần có và ngày báo lại. Mở từng việc để cập nhật tại hồ sơ gốc.</p>
<ul class="ops-totals">{metrics}</ul><small>Một việc có thể thuộc nhiều chỉ số. Chỉ tính việc thông thường đang mở.</small></header>
{_signals(db,user,allowed,today)}{''.join(groups)}<a href="/workplace/queue">← Bàn làm việc</a></div>"""
