import csv
from datetime import date, timedelta
from io import StringIO
from typing import NamedTuple

from products import today


FOCUS = {
    'all': 'Tất cả hồ sơ',
    'overdue': 'Quá hạn',
    'approval': 'Chờ duyệt',
    'soon': 'Đến hạn trong 7 ngày',
    'active': 'Đang theo dõi',
}


class WorkItem(NamedTuple):
    id: int
    module: str
    title: str
    status: str
    progress: int
    owner: str
    due: str
    stage: str

    @property
    def path(self):
        return f'/records/{self.module}/{self.id}'

    @property
    def closed(self):
        return self.status == 'Đã xác nhận' or (self.module == 'ra' and self.status in ('Hoàn thành', 'Đã hủy'))


def report_scope(groups, allowed, scope):
    visible = {name: set(keys) & set(allowed) for name, keys in groups.items() if set(keys) & set(allowed)}
    scope = scope if scope in visible else ''
    return visible, scope, visible[scope] if scope else set(allowed)


def work_items(db, modules):
    if not modules:
        return []
    parameters = ','.join('?' for _ in modules)
    return [
        WorkItem(*row)
        for row in db.execute(f"""
            SELECT id, module, title, status, progress, owner, due_date, stage
            FROM work_records WHERE kind = 'live' AND module IN ({parameters}) ORDER BY id DESC
        """, tuple(sorted(modules)))
    ]


def report_rows(items, current, focus):
    end = (date.fromisoformat(current) + timedelta(days=6)).isoformat()
    active = [item for item in items if not item.closed]
    groups = {
        'overdue': [item for item in active if item.due and item.due < current],
        'approval': [item for item in active if item.status == 'Chờ duyệt'],
        'soon': [item for item in active if item.due and current <= item.due <= end],
        'active': active,
    }
    overdue = {item.id for item in groups['overdue']}
    pending = {item.id for item in groups['approval']}
    soon = {item.id for item in groups['soon']}

    def order(item):
        return (item.closed, item.id not in overdue, item.id not in pending,
                item.id not in soon, item.due or '9999-12-31', -item.id)

    return {key: len(value) for key, value in groups.items()}, sorted(groups.get(focus, items), key=order)


def operations_csv(db, groups, modules, allowed, scope, focus):
    _, _, keys = report_scope(groups, allowed, scope)
    focus = focus if focus in FOCUS else 'active'
    _, rows = report_rows(work_items(db, keys), today(), focus)

    def cell(value):
        if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
            return "'" + value
        return value

    text = StringIO(newline='')
    writer = csv.writer(text)
    writer.writerow(('Hồ sơ', 'Phân hệ', 'Giai đoạn', 'Trạng thái', 'Tiến độ (%)', 'Người phụ trách', 'Hạn xử lý', 'Đường dẫn'))
    for item in rows:
        writer.writerow([cell(value) for value in (item.title, modules[item.module][0], item.stage, item.status,
                                                   item.progress, item.owner, item.due, item.path)])
    return '\ufeff' + text.getvalue()
