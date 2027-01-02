"""Read-only briefing from the same Workplace scope as /workplace/{id}."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import sqlite3

from auth import DEPARTMENTS, is_ceo, user_departments
from workplace import VISIBLE_TASK, team_scope


VIETNAM = timezone(timedelta(hours=7))
SOURCE = 'Giao việc · Lịch sử tiếp nhận và hoàn tất'
DEFINITION = (
    'Việc trong quyền xem, theo phòng đang giữ hồ sơ. Gồm việc mở và việc hoàn tất trong 30 ngày qua. '
    'Việc thiếu ngày hoàn tất vẫn nêu để đối chiếu, không xét đúng hạn. '
    'Loại việc kết thúc không hoàn thành và luồng tự sinh của báo giá, kế hoạch, sự cố chất lượng, yêu cầu nghiên cứu CRM. '
    'Đủ dữ liệu khi có ngày giao, hạn xử lý và mốc tiếp nhận, hoàn tất nếu đã tới bước đó. Hạn phản hồi tính riêng khi có đặt. '
    'Đúng hạn tính trên việc có ngày hoàn tất và hạn xử lý, hết ngày theo giờ Việt Nam. '
    'Cần phân công khi chưa có người nhận hoặc tài khoản phụ trách không còn hoạt động. '
    'Chờ phối hợp khi còn người phối hợp chưa xong. Chưa cập nhật khi đã 3 ngày lịch từ lần giao, tiếp nhận hoặc báo tiến độ gần nhất. '
    'Giờ trung bình tính từ lúc giao tới lần Tiếp nhận đầu tiên hoặc Hoàn tất, kể cả ngoài giờ. '
    'Loại việc chuyển phòng khỏi hai chỉ số giờ. Không xếp hạng cá nhân.'
)


# The latest official update is kept separate from comments and edits: neither
# a reminder from the creator nor editing the title is progress by the assignee.
TASKS = f"""
    SELECT tasks.id, tasks.title, tasks.department, tasks.status, tasks.due, tasks.progress,
           coalesce(nullif(u.full_name,''),tasks.owner) AS owner, d.response_due, tasks.owner AS assigned_to,
           coalesce(u.active=1 AND u.locked=0,0) AS owner_active,
           (SELECT created_at FROM workplace_events WHERE task_id=tasks.id AND action='create'
            ORDER BY id LIMIT 1) AS created,
           (SELECT created_at FROM workplace_events WHERE task_id=tasks.id AND action='receive'
            ORDER BY id LIMIT 1) AS received,
           (SELECT created_at FROM workplace_events WHERE task_id=tasks.id AND action='complete'
            ORDER BY id DESC LIMIT 1) AS completed,
           (SELECT created_at FROM workplace_events WHERE task_id=tasks.id
            AND action IN ('create','receive','update','complete') ORDER BY id DESC LIMIT 1) AS updated,
           EXISTS(SELECT 1 FROM workplace_events WHERE task_id=tasks.id AND action='forward') AS forwarded,
           (SELECT count(*) FROM workplace_task_participants
            WHERE task_id=tasks.id AND role='collaborator' AND (acknowledged=0 OR progress<100)) AS waiting
    FROM workplace_tasks AS tasks
    LEFT JOIN users u ON u.username=tasks.owner
    LEFT JOIN workplace_response_deadlines d ON d.task_id=tasks.id
    WHERE {VISIBLE_TASK}
      AND tasks.closed_without_completion=0 AND tasks.requires_completion_report=0
      AND NOT EXISTS(SELECT 1 FROM quotations WHERE id=tasks.id)
      AND NOT EXISTS(SELECT 1 FROM production_coordination WHERE task_id=tasks.id)
      AND NOT EXISTS(SELECT 1 FROM quality_incident_children WHERE task_id=tasks.id)
      AND NOT EXISTS(SELECT 1 FROM research_intakes WHERE task_id=tasks.id)
"""


def can_view(user, allowed):
    return is_ceo(user) and 'tasks' in allowed


def valid_day(value):
    try:
        return date.fromisoformat(value).isoformat() if value else ''
    except (TypeError, ValueError):
        return ''


def moment(value):
    if not value or len(value) < 16:
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(VIETNAM)
    except (ValueError, OverflowError):
        return None


def duration(start, end):
    if start and end and start <= end:
        return (end - start).total_seconds() / 3600
    return None


def elapsed(hours):
    if hours is None:
        return ''
    minutes = round(hours * 60)
    if not minutes:
        return ' (dưới 1 phút)'
    h, m = divmod(minutes, 60)
    parts = [text for value, text in ((h, f'{h} giờ'), (m, f'{m} phút')) if value]
    return ' (' + ' '.join(parts) + ')'


def task_row(record, current, *, include_history=False):
    created, received, completed, updated = (moment(record[k]) for k in ('created','received','completed','updated'))
    done = record['status'] == 'complete'
    if done and completed and not include_history and not 0 <= (current - completed.date()).days < 30:
        return None
    deadline = valid_day(record['due'])
    response_due = valid_day(record['response_due'])
    today = current.isoformat()
    flags, warnings, details = [], [], []
    response = None if record['forwarded'] else duration(created, received)
    resolution = None if record['forwarded'] or not done else duration(created, completed)
    if created:
        details.append(f'Giao {created:%d/%m/%Y %H:%M}')
    if response_due:
        flags.append('response_known')
    if received:
        result = ''
        if response_due:
            result = ' · đúng hạn' if received.date().isoformat() <= response_due else ' · trễ hạn'
        details.append(f'Tiếp nhận {received:%d/%m/%Y %H:%M}{elapsed(response)}{result}')
    elif not done and record['status'] == 'waiting' and not record['received']:
        if response_due and response_due < today:
            flags.append('response_late')
            warnings.append('Quá hạn phản hồi')
        elif not response_due:
            details.append('Chưa đặt hạn phản hồi')

    if done:
        flags.append('done')
        details.append(f'Hoàn tất {completed:%d/%m/%Y %H:%M}{elapsed(resolution)}' if completed else 'Không rõ ngày hoàn tất')
        if deadline and completed:
            flags.append('assessed')
            if completed.date().isoformat() <= deadline:
                flags.append('on_time')
            else:
                flags.append('done_late')
    else:
        flags.append('open')
        if deadline and deadline < today:
            flags.append('late')
            warnings.insert(0,'Quá hạn xử lý')
        if not record['assigned_to'] or not record['owner_active']:
            flags.append('unassigned')
            warnings.append('Cần phân công lại' if record['assigned_to'] else 'Chưa phân công')
        if record['waiting']:
            flags.append('cooperation')
            warnings.append(f'Chờ {record["waiting"]} người phối hợp')
        if updated and (current - updated.date()).days >= 3:
            flags.append('stale')
            warnings.append(f'{(current - updated.date()).days} ngày chưa cập nhật')
        details.append(f'Tiến độ {record["progress"]}%')

    if record['forwarded']:
        details.append('Đã chuyển phòng')
    if response is not None:
        flags.append('response_hours')
    if resolution is not None:
        flags.append('resolution_hours')
    if (not deadline or not created or not updated or updated < created or (done and not completed)
            or (record['status'] != 'waiting' or record['received']) and duration(created, received) is None):
        flags.append('missing')
        warnings.append('Thiếu mốc đối chiếu')

    if 'late' in flags:
        severity = 1
    elif any(key in flags for key in ('stale','response_late','cooperation','unassigned')):
        severity = 2
    else:
        severity = 3 if 'missing' in flags else 4
    if done:
        status = 'Hoàn tất đúng hạn' if 'on_time' in flags else 'Hoàn tất trễ'
        if 'assessed' not in flags:
            status = 'Đã hoàn tất'
    else:
        status = 'Chờ tiếp nhận' if record['status'] == 'waiting' else 'Đang xử lý'
    if warnings:
        details = warnings[1:] + details
    return dict(title=record['title'], detail=' · '.join(details), href=f'/workplace/{record["id"]}',
                owner=record['owner'] or '', due=deadline, updated=updated.date().isoformat() if updated else '',
                severity=severity, label=warnings[0] if warnings else status, team=record['department'],
                flags=flags, response_hours=response, resolution_hours=resolution, response_due=response_due)


def team_summary(team, entries):
    result = dict(team=team, name=DEPARTMENTS[team], total=len(entries))
    for key in ('open','done','on_time','assessed','done_late','late','cooperation','stale','unassigned',
                'response_late','response_known','missing'):
        result[key] = sum(key in row['flags'] for row in entries)
    for key in ('response','resolution'):
        hours = [row[key+'_hours'] for row in entries if row[key+'_hours'] is not None]
        result[key+'_count'] = len(hours)
        result[key+'_hours'] = round(sum(hours)/len(hours),1) if hours else None
    return result


def snapshot(db, user, allowed, current):
    if not can_view(user, allowed):
        raise PermissionError
    day = date.fromisoformat(current)
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    rows, groups = [], defaultdict(list)
    scope = dict(admin=user[1]=='admin', actor=user[0], teams=team_scope(user_departments(user)))
    for record in cursor.execute(TASKS, scope):
        if record['department'] not in DEPARTMENTS:
            continue
        row = task_row(record, day)
        if row:
            rows.append(row)
            groups[row['team']].append(row)
    rows.sort(key=lambda row: (row['severity'], row['due'] or '9999', row['href']))
    teams = [team_summary(team, groups[team]) for team in DEPARTMENTS if team in groups]
    return dict(total=len(rows), covered=sum('missing' not in row['flags'] for row in rows),
                latest=max((row['updated'] for row in rows), default=''), source=SOURCE,
                definition=DEFINITION, rows=rows, teams=teams)
