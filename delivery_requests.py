"""Coordination requests are Workplace tasks. They never grant a stock movement."""
import json
import re

import workplace
from auth import DEPARTMENTS
from records import MODULE_FIELDS, field

URL = '/deliveries/request'
KINDS = {'materials': 'Nhận nguyên liệu / bao bì', 'sample': 'Giao nhận mẫu / hồ sơ',
         'schedule': 'Phối hợp lịch giao hàng'}


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS delivery_requests (
        task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id) ON DELETE CASCADE,
        author TEXT NOT NULL REFERENCES users(username), token TEXT NOT NULL,
        kind TEXT NOT NULL, source_record INTEGER UNIQUE REFERENCES work_records(id),
        UNIQUE(author,token)
    )""")


def source(db, record, allowed):
    if not record:
        return {}
    if 'delivery' not in allowed:
        raise PermissionError
    if not re.fullmatch('[1-9][0-9]{0,17}', record):
        raise LookupError
    row = db.execute("""SELECT title, project, description, due_date, attributes FROM work_records
                        WHERE id=? AND module='delivery' AND kind='live'""", (record,)).fetchone()
    if not row:
        raise LookupError
    title, project, note, due, raw = row
    attributes = json.loads(raw)
    batch, amount, day = (attributes.get(key, '') for key in MODULE_FIELDS['delivery'])
    return dict(record=record, title=title, project=project or '', due=due or '',
                quantity=amount, description='\n'.join(x for x in (
                    note, batch and 'Lô / đợt giao: ' + batch, day and 'Ngày cam kết: ' + day) if x))


def linked_task(db, record):
    row = db.execute('SELECT task_id FROM delivery_requests WHERE source_record=?', (record,)).fetchone()
    return row[0] if row else None


def create(db, actor, sender, allowed, direct_scope, fields, attachment):
    with db:
        db.execute('BEGIN IMMEDIATE')
        token = fields.get('token', '')
        if not re.fullmatch('[0-9a-f]{32}', token):
            raise ValueError('Phiếu bị thiếu mã gửi. Hãy mở lại biểu mẫu.')
        prior = db.execute('SELECT task_id FROM delivery_requests WHERE author=? AND token=?',
                           (actor, token)).fetchone()
        if prior:
            return prior[0]
        record = fields.get('record', '')
        if record:
            source(db, record, allowed)
            if linked_task(db, record):
                raise ValueError('Hồ sơ này đã có yêu cầu giao nhận. Mở lại hồ sơ để xem tiến độ.')
        kind = fields.get('kind', '')
        if kind not in KINDS:
            raise ValueError('Chọn đúng loại giao nhận.')
        team = fields.get('department', '')
        if team not in DEPARTMENTS:
            raise ValueError('Chọn phòng tiếp nhận.')
        if fields.get('assignee') == actor:
            raise ValueError('Chọn người khác tiếp nhận hoặc để phòng tự phân công.')
        if not any(name != actor for name, _, _ in workplace.department_recipients(db, team)):
            raise ValueError('Phòng này chưa có người khác có quyền nhận việc. Chọn phòng khác hoặc liên hệ quản trị.')
        parts = [KINDS[kind]]
        for key, label, limit in [('project', 'Khách hàng / dự án', 120), ('quantity', 'Số lượng', 200),
                                  ('location', 'Địa điểm', 240), ('contact', 'Liên hệ', 160)]:
            value = field(fields, key, limit)
            if value:
                parts.append(f'{label}: {value}')
        parts.append(field(fields, 'description', 3000))
        task = workplace.insert_task(db, actor, sender, fields | {'description': '\n'.join(parts).strip()},
                                     direct_scope=direct_scope, attachment=attachment)
        db.execute('INSERT INTO delivery_requests(task_id,author,token,kind,source_record) VALUES (?,?,?,?,?)',
                   (task, actor, token, kind, record or None))
        return task


def active(db, actor, teams):
    return db.execute("""SELECT t.id,t.title,t.due,t.status,coalesce(nullif(u.full_name,''),t.owner),t.department
        FROM delivery_requests r JOIN workplace_tasks t ON r.task_id=t.id
        LEFT JOIN users u ON t.owner=u.username
        WHERE t.status IN ('waiting','working')
          AND NOT EXISTS (SELECT 1 FROM workplace_removed_tasks WHERE task_id=t.id)
          AND (:admin OR (t.owner IN ('',:actor) AND instr(:teams,','||t.department||',')>0)
            OR EXISTS (SELECT 1 FROM workplace_task_participants WHERE task_id=t.id AND username=:actor)
            OR (r.author=:actor AND EXISTS (
                SELECT 1 FROM workplace_events e WHERE e.task_id=t.id AND e.action='create'
                  AND instr(:teams,','||e.origin||',')>0)))
        ORDER BY t.due,t.id DESC""", dict(admin=teams is None, actor=actor, teams=workplace.team_scope(teams)))
