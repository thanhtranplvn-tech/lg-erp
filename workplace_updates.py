"""Read-only follow-up on ordinary Workplace tasks, using the same signals as the CEO briefing."""
from datetime import date
from html import escape
import sqlite3
import task_checkpoints
from urllib.parse import urlencode

from auth import DEPARTMENTS, user_departments
from ceo_tasks import TASKS, task_row
from crm import search_text
from home_chrome import deadline_label
from workplace import team_scope


SCOPES = {'mine': 'Việc của tôi', 'team': 'Việc của phòng'}
REASONS = {'late': 'Quá hạn xử lý', 'response_late': 'Quá hạn phản hồi', 'stale': 'Chưa cập nhật',
           'unassigned': 'Cần phân công', 'cooperation': 'Chờ phối hợp', 'missing': 'Thiếu mốc',
           'blocked': 'Đã báo vướng', 'revisit': 'Đến ngày báo lại', 'beyond': 'Hẹn sau hạn xử lý'}
PAGE_SIZE = 12

# Restrict the briefing query further. Watching, creating, assigning and
# forwarding are not in themselves outstanding personal work.
OPEN = f"""
    SELECT t.*, c.acknowledged AS my_ack, c.progress AS my_progress,
           CASE WHEN t.waiting>0 AND c.username IS NULL AND NOT EXISTS (
               SELECT 1 FROM workplace_task_participants p LEFT JOIN users u
                   ON u.username=p.username AND u.active=1 AND u.locked=0
               WHERE p.task_id=t.id AND p.role='collaborator'
                 AND (p.acknowledged=0 OR p.progress<100) AND u.id IS NULL
           ) THEN (
               SELECT group_concat(name, ', ') FROM (
                   SELECT coalesce(nullif(trim(u.full_name),''),p.username) AS name
                   FROM workplace_task_participants p JOIN users u ON u.username=p.username
                   WHERE p.task_id=t.id AND p.role='collaborator' AND (p.acknowledged=0 OR p.progress<100)
                   ORDER BY p.acknowledged, p.progress, name, p.username LIMIT 2
               )
           ) END AS pending_names
    FROM ({TASKS} AND tasks.status IN ('waiting','working')) AS t
    LEFT JOIN workplace_task_participants c
      ON c.task_id=t.id AND c.username=:actor AND c.role='collaborator'
      AND (c.acknowledged=0 OR c.progress<100)
    WHERE t.department=:managed OR c.username IS NOT NULL
       OR (t.assigned_to=:actor AND (:admin OR instr(:teams,',' || t.department || ',')>0))
"""


def priority(item):
    row = item['row']
    deadlines = [row['due'] or '9999']
    if 'response_late' in row['flags']:
        deadlines.append(row['response_due'])
    if item.get('checkpoint'):
        deadlines.append(item['checkpoint']['revisit'])
    return (not item['overdue'], min(deadlines), row['updated'], row['href'])


def queues(db, user, allowed, current, assignment):
    departments = user_departments(user)
    admin = user[1] == 'admin'
    if 'tasks' not in allowed or not (admin or departments):
        raise PermissionError
    managed = assignment if assignment in DEPARTMENTS and assignment == user[4] else None
    result = {'mine': []}
    if managed:
        result['team'] = []
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    day = date.fromisoformat(current)
    scope = dict(admin=admin, actor=user[0], teams=team_scope(departments), managed=managed)
    records = cursor.execute(OPEN, scope).fetchall()
    checkpoints = task_checkpoints.active(db, (r['id'] for r in records))
    for record in records:
        if record['department'] not in DEPARTMENTS:
            continue
        row = task_row(record, day)
        checkpoint = checkpoints.get(record['id'])
        if checkpoint:
            if checkpoint['blocker']:
                row['flags'].append('blocked')
            if checkpoint['revisit'] <= current:
                row['flags'].append('revisit')
            if row['due'] and checkpoint['revisit'] > row['due']:
                row['flags'].append('beyond')
        flags = [key for key in REASONS if key in row['flags']]
        if not flags:
            continue
        overdue = 'late' in flags or 'response_late' in flags
        item = dict(row=row, flags=flags, overdue=overdue, progress=record['progress'], checkpoint=checkpoint,
                    pending_names=record['pending_names'], state=record['status'], waiting=record['waiting'],
                    response_pending=record['status'] == 'waiting' and not record['received'])
        if row['team'] == managed:
            result['team'].append(item)
        if record['assigned_to'] == user[0] and (admin or row['team'] in departments):
            result['mine'].append(dict(item, action='Tiếp nhận' if record['status']=='waiting' else 'Báo tiến độ'))
        elif record['my_ack'] is not None:
            action = (f'Phần phối hợp của tôi · {record["my_progress"]}%' if record['my_ack']
                      else 'Tiếp nhận phần phối hợp')
            result['mine'].append(dict(item, action=action, collaborating=True))
    for entries in result.values():
        entries.sort(key=priority)
    return result


def next_step(item):
    """Describe the current handoff without assuming a future recipient."""
    def short(value, limit):
        text = ' '.join(value.split())
        return text if len(text) <= limit else text[:limit-1].rstrip() + '…'

    owner = short(item['row']['owner'], 36)
    action = item.get('action')
    if item.get('collaborating'):
        handoff = ('Xác minh người nhận kết quả' if 'unassigned' in item['flags']
                   else f'Báo kết quả cho {owner}')
        return f'{action} · {handoff}'
    if item.get('checkpoint') and 'unassigned' not in item['flags']:
        point = item['checkpoint']
        prefix = 'Cần gỡ vướng' if point['blocker'] else 'Báo lại'
        if not action:
            prefix += ' cùng ' + owner
        return f'{prefix} · {task_checkpoints.day(point["revisit"])} · {short(point["blocker"] or point["step"], 100)}'
    if not action:
        if 'unassigned' in item['flags']:
            return 'Rà soát việc phân công lại' if owner else 'Chọn người phụ trách và hẹn mốc tiếp nhận'
        if item['state'] == 'waiting':
            return f'Xác nhận thời điểm tiếp nhận với {owner}'
        action = f'Kiểm tra tiến độ cùng {owner}'
    if item['pending_names']:
        names = short(item['pending_names'], 58)
        if item['waiting'] > 2:
            names += f' và {item["waiting"] - 2} người khác'
        return f'{action} · Hẹn phản hồi với {names}'
    if item['waiting']:
        return f'{action} · Kiểm tra lại phân công người phối hợp'
    if item['state'] == 'waiting':
        return f'{action} · Xác nhận thời gian dự kiến hoàn tất'
    return f'{action} · Làm rõ kết quả và điểm vướng'


def waiting_on_others(db, user, allowed):
    """Ordinary tasks I sent or delegated, or own with an outstanding collaborator."""
    teams = user_departments(user)
    admin = user[1] == 'admin'
    if 'tasks' not in allowed or not (admin or teams):
        return []
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    actor = user[0]
    rows = cursor.execute(f"""
        SELECT t.* FROM ({TASKS} AND tasks.status IN ('working','waiting')) AS t
        WHERE (t.assigned_to=:actor AND t.waiting>0
               AND (:admin OR instr(:teams,',' || t.department || ',')>0))
           OR (t.assigned_to<>:actor AND EXISTS (
               SELECT 1 FROM workplace_events e WHERE e.task_id=t.id AND e.actor=:actor
               AND e.action IN ('create','assign','forward')))
    """, dict(admin=admin, actor=actor, teams=team_scope(teams)))
    results = []
    for row in rows:
        if row['department'] not in DEPARTMENTS:
            continue
        due = row['due']
        if row['assigned_to'] == actor:
            label = f'Chờ {row["waiting"]} người phối hợp · Xem phần còn thiếu'
        elif not row['owner_active']:
            label = f'{DEPARTMENTS[row["department"]]} · Cần xác nhận người nhận việc'
        elif row['status'] == 'waiting':
            label = f'Chờ {row["owner"]} tiếp nhận'
            if not row['received'] and row['response_due']:
                label += ' · Hạn phản hồi lần đầu'
                due = row['response_due']
        else:
            label = f'Chờ {row["owner"]} báo kết quả · Tiến độ {row["progress"]}%'
        results.append((f'/workplace/{row["id"]}', row['title'], label, due))
    return results


def link(scope, reason='', search='', page=1):
    values = dict(review=scope, status=reason, q=search, page=page if page>1 else '')
    return '/workplace?' + escape(urlencode({k:v for k,v in values.items() if v}))


def desk(db, user, allowed, current, assignment):
    cards = []
    result = queues(db, user, allowed, current, assignment)
    for key, items in result.items():
        if not items:
            continue
        overdue = sum(item['overdue'] for item in items)
        extra = f'{overdue} quá hạn' if overdue else 'Xem lý do'
        cards.append(f'<a href="{link(key)}"><span>{SCOPES[key]}</span>'
                     f'<strong>{len(items)}</strong><small>{extra} →</small></a>')
    if not cards:
        return ''
    first = (result['mine'] or result['team'])[0]
    row = first['row']
    return ('<section class="panel desk-updates"><h2>Việc cần cập nhật</h2>'
            f'<nav class="update-actions" aria-label="Rà soát công việc">{"".join(cards)}</nav>'
            f'<a class="desk-update-next" href="{row["href"]}"><strong>{escape(row["title"])}</strong>'
            f'<span>{escape(next_step(first))}</span></a></section>')


def card(item):
    row = item['row']
    labels = []
    for key in item['flags']:
        text = REASONS[key]
        if key == 'cooperation':
            text = f'Chờ {item["waiting"]} người phối hợp'
        elif key == 'response_late' and item.get('collaborating'):
            text = 'Quá hạn phản hồi của người phụ trách'
        elif key == 'unassigned' and row['owner']:
            text = 'Cần phân công lại'
        style = ' workplace-entry-overdue' if key in ('late','response_late') else ''
        labels.append(f'<span class="tag{style}">{text}</span>')
    facts = [f'Tiến độ chung {item["progress"]}%']
    if item['response_pending'] and row['response_due']:
        prefix = 'Người phụ trách phản hồi ' if item.get('collaborating') else 'Phản hồi '
        facts.append(prefix + deadline_label(row['response_due']))
    facts.append('Hạn xử lý ' + deadline_label(row['due']) if row['due'] else 'Chưa có hạn xử lý')
    facts.append('Cập nhật ' + deadline_label(row['updated']) if row['updated'] else 'Thiếu ngày cập nhật')
    action = escape(next_step(item))
    if item.get('checkpoint') and item['checkpoint']['blocker']:
        action += '<br>Bước tiếp theo · ' + escape(item['checkpoint']['step'])
    return f"""<li><a class="workplace-entry" href="{row['href']}">
<strong>{escape(row['title'])}</strong>
<small class="workplace-entry-person">{escape(row['owner'] or 'Chưa có người nhận')} · {escape(DEPARTMENTS[row['team']])}</small>
<span class="update-tags">{''.join(labels)}</span>
<small class="workplace-entry-meta">{' · '.join(facts)}</small>
<span>{action} →</span></a></li>"""


def page(db, user, allowed, current, query, assignment):
    result = queues(db, user, allowed, current, assignment)
    scope = query.get('review', [''])[0]
    if scope not in result:
        raise PermissionError
    reason = query.get('status', [''])[0]
    if reason not in REASONS:
        reason = ''
    search = query.get('q', [''])[0][:120].strip()
    phrase = search_text(' '.join(search.split()))
    options = []
    for key, entries in result.items():
        marker = ' aria-current="page"' if key == scope else ''
        options.append(f'<a class="tag" href="{link(key)}"{marker}>{SCOPES[key]} · {len(entries)}</a>')
    base = result[scope]
    if phrase:
        base = [item for item in base if any(phrase in search_text(' '.join(item['row'][key].split()))
                                             for key in ('title','owner'))]
    choices = []
    for key, name in {'':'Tất cả', **REASONS}.items():
        count = sum(not key or key in item['flags'] for item in base)
        selected = ' selected' if reason==key else ''
        choices.append(f'<option value="{key}"{selected}>{name} ({count})</option>')
    filtered = [item for item in base if not reason or reason in item['flags']]
    pages = max(1, (len(filtered)+PAGE_SIZE-1)//PAGE_SIZE)
    number = query.get('page',['1'])[0]
    position = max(1, min(pages, int(number))) if number.isascii() and number.isdigit() and len(number)<7 else 1
    cards = ''.join(card(item) for item in filtered[(position-1)*PAGE_SIZE:position*PAGE_SIZE])
    pager = ''.join(f'<a class="tag" href="{link(scope,reason,search,n)}#review-list">{title}</a>'
                    for n,title in ((position-1,'Trang trước'),(position+1,'Trang sau')) if 1<=n<=pages)
    navigation = f'<nav class="filters" aria-label="Trang kết quả">Trang {position}/{pages} {pager}</nav>' if pager else ''
    heading = DEPARTMENTS[user[4]] if scope=='team' else 'Tôi phụ trách hoặc còn phần phối hợp'
    hint = ('Gồm cả việc của bạn tại phòng này.' if scope=='team'
            else 'Gồm việc bạn phụ trách và phần phối hợp chưa xong.')
    empty = 'Chưa thấy việc cần cập nhật.' if not result[scope] else 'Không có việc khớp bộ lọc.'
    body = f'<ul>{cards}</ul>' if cards else f'<p class="workplace-list-empty">{empty}</p>'
    reset = f'<a href="{link(scope)}">Xóa bộ lọc</a>' if reason or search else ''
    return f"""<div class="workplace-list-page update-review"><header class="page-intro">
<h1>Việc cần cập nhật</h1>
<nav class="filters" aria-label="Phạm vi công việc">{''.join(options)}</nav>
<p>{hint}</p></header>
<form class="workplace-filters" method="get" action="/workplace#review-list" aria-label="Lọc việc cần cập nhật">
<label>Tìm việc hoặc người phụ trách<input type="search" name="q" value="{escape(search)}" maxlength="120"></label>
<input type="hidden" name="review" value="{scope}">
<label>Lý do<select name="status">{''.join(choices)}</select></label>
<div class="workplace-filter-actions"><button>Lọc</button>{reset}</div></form>
<div class="workplace-board"><section class="workplace-lane" id="review-list" tabindex="-1">
<h2>{escape(heading)} <small>{len(filtered)}/{len(result[scope])}</small></h2>{body}{navigation}</section></div>
<details class="workplace-history"><summary>Cách tính và phạm vi</summary>
<p>Giao việc · {deadline_label(current)}. Quá hạn tính từ ngày kế tiếp theo giờ Việt Nam.
Chưa cập nhật khi đã qua 3 ngày lịch từ lúc giao, tiếp nhận hoặc báo tiến độ gần nhất.
Bình luận và sửa tiêu đề không làm mới mốc này. Hạn phản hồi chỉ tính cho lần tiếp nhận đầu tiên.</p>
<p>Mỗi việc chỉ tính một lần trong cùng danh sách. Chờ phối hợp khi còn người chưa xác nhận hoặc chưa đạt 100% phần việc.
Các nhãn mô tả tình trạng chung của việc. Việc tự sinh từ báo giá, kế hoạch sản xuất, sự cố chất lượng và yêu cầu nghiên cứu CRM được theo dõi ở luồng riêng.</p>
</details></div>"""
