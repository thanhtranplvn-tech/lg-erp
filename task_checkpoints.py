"""Owner's next action. A checkpoint is part of a real progress event, never a new task."""
from datetime import date
from html import escape

import products


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS workplace_checkpoints (
        event_id INTEGER PRIMARY KEY REFERENCES workplace_events(id) ON DELETE CASCADE,
        step TEXT NOT NULL, revisit TEXT NOT NULL, blocker TEXT NOT NULL
    )""")


def is_regular(db, identity):
    # Some standalone Workplace installs don't have the specialist modules.
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, column in (('quotations','id'), ('research_intakes','task_id'),
                          ('production_coordination','task_id'), ('quality_incident_children','task_id')):
        if table in tables and db.execute(f'SELECT 1 FROM {table} WHERE {column}=?', (identity,)).fetchone():
            return False
    return bool(db.execute('SELECT 1 FROM workplace_tasks WHERE id=? AND requires_completion_report=0',
                           (identity,)).fetchone())


def record(db, identity, fields, event):
    """Called inside move_task after its authorization, revision check and progress event."""
    step, revisit, blocker = (fields.get(k, '').strip() for k in ('next_step','next_check','blocker'))
    if not (step or revisit or blocker):
        return
    if not is_regular(db, identity):
        raise PermissionError
    if not step or len(step)>240 or len(blocker)>240:
        raise ValueError('Ghi bước tiếp theo. Mỗi nội dung tối đa 240 ký tự.')
    try:
        if date.fromisoformat(revisit).isoformat() != revisit or revisit < products.today():
            raise ValueError
    except ValueError:
        raise ValueError('Chọn ngày báo lại từ hôm nay trở đi.') from None
    saved = db.execute("""INSERT INTO workplace_checkpoints(event_id,step,revisit,blocker)
        SELECT e.id,?,?,? FROM workplace_events e JOIN workplace_tasks t ON t.id=e.task_id
        WHERE e.id=? AND e.task_id=? AND e.actor=t.owner AND e.action IN ('receive','update')
          AND t.status='working'""", (step, revisit, blocker, event, identity))
    if not saved.rowcount:
        raise PermissionError


# A later handoff, assignment or closure retires the prior commitment. An ordinary
# progress note without a new date preserves it. Comments cannot change this state.
CURRENT = """SELECT e.task_id, c.step, c.revisit, c.blocker
    FROM workplace_checkpoints c JOIN workplace_events e ON e.id=c.event_id
    JOIN workplace_tasks t ON t.id=e.task_id
    WHERE t.status='working' AND e.actor=t.owner AND NOT EXISTS (
        SELECT 1 FROM workplace_events later
        LEFT JOIN workplace_checkpoints nc ON nc.event_id=later.id
        WHERE later.task_id=e.task_id AND later.id>e.id
          AND (later.action IN ('assign','forward','close','complete','receive') OR nc.event_id IS NOT NULL)
    )"""


def active(db, ids):
    """Resolve only records already selected through the caller's Workplace ACL."""
    ids = list(ids)
    result = {}
    for start in range(0,len(ids),400):
        batch = ids[start:start+400]
        query = CURRENT + ' AND t.id IN (' + ','.join('?' for _ in batch) + ')'
        for key, step, revisit, blocker in db.execute(query, batch):
            result[key] = dict(step=step, revisit=revisit, blocker=blocker)
    return result


def day(value):
    return '/'.join(reversed(value.split('-')))


def inputs(values):
    step, revisit, blocker = (escape(values.get(k, '')) for k in ('next_step','next_check','blocker'))
    opened = ' open' if step or revisit or blocker else ''
    return f"""<details class="lg-check"{opened}><summary>Hẹn báo lại hoặc báo vướng</summary>
<p>Ghi khi cần theo dõi tiếp. Ngày báo lại không thay đổi hạn xử lý. Để trống cả ba ô để giữ hẹn hiện có.</p>
<label>Bước tiếp theo<input name="next_step" maxlength="240" value="{step}" placeholder="Ví dụ, xác nhận ngày vật tư về với Kho"></label>
<label>Ngày báo lại<input type="date" name="next_check" min="{products.today()}" value="{revisit}"></label>
<label>Đang chờ ai, cần gì? (nếu có)<input name="blocker" maxlength="240" value="{blocker}"></label>
<p>Để trống ô đang chờ khi hẹn lại nếu đã gỡ vướng.</p></details>"""


def summary(db, identity):
    rows = db.execute("""SELECT c.event_id,e.created_at,c.step,c.revisit,c.blocker
        FROM workplace_events e JOIN workplace_checkpoints c ON e.id=c.event_id
        WHERE e.task_id=? ORDER BY e.id DESC""", (identity,)).fetchall()
    if not rows:
        return ''
    current = active(db, [int(identity)]).get(int(identity))
    content = ''
    if current:
        due = db.execute('SELECT due FROM workplace_tasks WHERE id=?',(identity,)).fetchone()[0]
        note = ''
        if due and current['revisit']>due:
            note = '<strong>Ngày báo lại vượt hạn xử lý. Cần thống nhất lại tiến độ.</strong>'
        if current['blocker']:
            note += f'<p>Đang chờ · {escape(current["blocker"])}</p>'
        content = (f'<b>Báo lại {day(current["revisit"])}</b><p>{escape(current["step"])}</p>{note}')
    history = []
    for event, created, step, revisit, blocker in rows:
        extra = f' · Chờ {escape(blocker)}' if blocker else ''
        history.append(f'<li>#{event} · Hẹn {day(revisit)} · {escape(step)}{extra}</li>')
    return (f'<section class="lg-check lg-current">{content}<details><summary>Lịch sử hẹn báo lại ({len(rows)})</summary>'
            f'<ul>{"".join(history)}</ul></details></section>')
