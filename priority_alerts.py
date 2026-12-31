"""Live director alerts. Only the link to a normal Workplace task is persisted."""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from hashlib import sha256

import deliveries
import factory_controls
import priority_quality
import priority_reconciliation
import procurement_requests
import quality
import supplier_payments
import workplace
from auth import is_ceo, user_departments
from purchase_budgets import purchase_access
from quotations import quote_role


ASSIGN_URL = '/workplace/priority-alerts/assign'


@dataclass(frozen=True)
class Group:
    code: str
    label: str
    icon: str
    lead: str
    partner: str
    status: str
    action: str
    outcome: str
    source: Callable[..., Iterable[dict]]


DELIVERY = Group('delivery', 'Hàng đang giao bị tạm giữ', 'truck', 'qa', 'planning', 'Tạm giữ',
                 'Liên hệ người vận chuyển, đối chiếu hàng đã giao, chưa giao và số đã nhận lại.',
                 'Có kết luận QA và đối chiếu đủ số lượng theo khách nhận, phiếu xuất.',
                 priority_quality.held_deliveries)
SOURCE = Group('source', 'Nguồn cung tạm dừng', 'shield', 'qa', 'planning', 'Kiểm tra nguồn',
               'Xác minh đúng nhà cung cấp, vật tư và tình trạng từng lô với Kho.',
               'QA xác nhận hướng xử lý từng lô và lưu căn cứ.',
               priority_quality.suspended_sources)
STOCK = Group('stock', 'Chênh lệch tồn khách', 'box', 'planning', 'qa', 'Đối chiếu',
              'Đối chiếu sổ khách với số tồn thực tế, phiếu cấp và phiếu xuất trả. Phân biệt trả hàng với điều chỉnh sổ.',
              'Xác định số còn được cấp theo đúng khách, vật tư và lô. Lưu phiếu đối chiếu.',
              priority_reconciliation.stock_differences)
PAYMENT = Group('payment', 'Phiếu chi cần rà soát', 'wallet', 'finance-hr', 'planning', 'Rà soát chi',
                'Đối chiếu phiên bản duyệt, nhà cung cấp và các khoản đã chi hoặc chờ chi trên cùng đề xuất.',
                'Kế toán xác nhận căn cứ của từng khoản, xử lý phiếu cũ và trình duyệt lại nếu cần.',
                priority_reconciliation.payment_risks)


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS priority_alert_tasks(
            task_id INTEGER PRIMARY KEY REFERENCES workplace_tasks(id),
            alert_key TEXT NOT NULL,
            group_code TEXT NOT NULL,
            source_path TEXT NOT NULL,
            basis TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS priority_task_lookup ON priority_alert_tasks(alert_key, task_id);
    """)


def can_open(group, user, allowed):
    if group == PAYMENT:
        return supplier_payments.can_view(supplier_payments.payment_scope(user, allowed))
    if group == STOCK:
        return bool(user[1] == 'admin' or 'warehouse' in allowed or purchase_access(allowed)
                    or quote_role(user, allowed) == 'planning')
    return quality.can_view(quality.scope_for(user, allowed))


def groups_for(user, allowed):
    if not (is_ceo(user) or user[1] == 'admin'):
        return ()
    result = []
    if quality.can_view(quality.scope_for(user, allowed)):
        shipping = deliveries.scope_for(user, allowed)
        if shipping['director'] or shipping['admin']:
            result.append(DELIVERY)
        if 'suppliers' in factory_controls.scope(user, allowed)['tabs']:
            result.append(SOURCE)
        if can_open(STOCK, user, allowed):
            result.append(STOCK)
    if can_open(PAYMENT, user, allowed) and procurement_requests.reviewer_roles(user):
        result.append(PAYMENT)
    return tuple(result)


def last_tasks(db, key=None):
    """Include removed/closed IDs so a stale submit cannot reopen a finished task."""
    rows = db.execute("""
        SELECT a.alert_key, t.id, t.status, t.department, coalesce(nullif(u.full_name,''),t.owner),
               t.due, r.task_id IS NOT NULL, t.closed_without_completion, a.basis
        FROM (SELECT alert_key, max(task_id) AS task_id FROM priority_alert_tasks
              WHERE ? IS NULL OR alert_key=? GROUP BY alert_key) a0
        JOIN priority_alert_tasks a ON a.task_id=a0.task_id
        JOIN workplace_tasks t ON t.id=a.task_id
        LEFT JOIN users u ON u.username=t.owner
        LEFT JOIN workplace_removed_tasks r ON r.task_id=t.id
    """, (key, key))
    return {row[0]: dict(id=row[1], state='closed' if row[7] else row[2], team=row[3],
                         owner=row[4], due=row[5], removed=row[6], basis=row[8],
                         active=not row[6] and row[2] in workplace.ACTIVE_TASK_STATES) for row in rows}


def basis(item):
    parts = ('key', 'title', 'meta', 'detail', 'amount', 'unit', 'href')
    return sha256(repr(tuple(str(item[k]) for k in parts)).encode()).hexdigest()


@dataclass(frozen=True)
class TaskAccess:
    can_process: bool
    eligible: dict
    path: str = ''
    notice: str = ''

    def validate(self, action, team, owner):
        if action != 'assign' and not self.can_process:
            raise PermissionError
        if action in ('assign', 'forward'):
            members = self.eligible.get(team, set())
            if not members or (owner and owner not in members):
                raise ValueError('Chọn phòng hoặc người có quyền xem hồ sơ cần đối chiếu.')


def task_access(db, task, user, allowed_modules, *, details=False):
    row = db.execute('SELECT group_code,alert_key,source_path,basis FROM priority_alert_tasks WHERE task_id=?',
                     (task,)).fetchone()
    if not row:
        return None
    group = next(g for g in (DELIVERY, SOURCE, STOCK, PAYMENT) if g.code == row[0])
    eligible = {}
    for person in workplace.receiving_members(db):
        if can_open(group, person, allowed_modules(person)):
            for team in user_departments(person):
                eligible.setdefault(team, set()).add(person[0])
    permitted = can_open(group, user, allowed_modules(user))
    if not details or not permitted:
        return TaskAccess(permitted, eligible)
    # A multi-lot suspension or payment may now point at a different record.
    item = next((r for r in group.source(db) if r['key'] == row[1]), None)
    if not item:
        return TaskAccess(True, eligible, row[2], 'Cảnh báo không còn trong danh sách hiện tại. Đây là hồ sơ lúc giao việc.')
    notice = 'Căn cứ đã thay đổi từ lúc giao. Kiểm tra lại hồ sơ nguồn.' if basis(item) != row[3] else ''
    return TaskAccess(True, eligible, item.get('lot_href', item['href']), notice)


def recipients(db, actor, allowed_modules):
    # Lead must be able to open the linked record. A collaborator may coordinate
    # without source access and only sees the generic instructions on the task.
    leads, partners = {}, {}
    team_groups = {g.lead: g for g in (SOURCE, STOCK, PAYMENT)}
    for person in workplace.receiving_members(db):
        if person[0] == actor:
            continue
        for team in user_departments(person):
            if team not in team_groups:
                continue
            name = person[3] or person[0]
            partners.setdefault(team, {})[person[0]] = name
            if can_open(team_groups[team], person, allowed_modules(person)):
                leads.setdefault(team, {})[person[0]] = name
    return leads, partners


def assign(db, user, allowed_modules, direct_scope, fields):
    allowed = allowed_modules(user)
    group = next((g for g in groups_for(user, allowed) if g.code == fields.get('group')), None)
    if not group or 'tasks' not in allowed:
        raise PermissionError
    key = fields.get('alert', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        item = next((r for r in group.source(db) if r['key'] == key), None)
        if not item or fields.get('basis') != basis(item):
            raise ValueError('Dữ liệu nguồn đã thay đổi. Mở lại trang chủ để kiểm tra cảnh báo mới nhất.')
        last = last_tasks(db, key).get(key, {})
        if last.get('active'):
            return last['id']
        if fields.get('previous') != str(last.get('id', 0)):
            raise ValueError('Công việc trước đã thay đổi. Kiểm tra lại trước khi giao việc lần nữa.')
        due = fields.get('due', '')
        try:
            if date.fromisoformat(due).isoformat() != due or due < quality.today():
                raise ValueError
        except ValueError:
            raise ValueError('Chọn hạn xử lý từ hôm nay trở đi.') from None
        people, partners = recipients(db, user[0], allowed_modules)
        owner = fields.get('assignee', '')
        partner = fields.get('partner', '')
        if not people.get(group.lead):
            raise ValueError('Phòng phụ trách chưa có người nhận việc có quyền xem hồ sơ nguồn.')
        if owner and (direct_scope not in ('*', group.lead) or owner not in people[group.lead]):
            raise PermissionError
        if partner and (direct_scope != '*' or partner not in partners.get(group.partner, {})):
            raise PermissionError
        # Workplace is shared across the destination department. Do not copy amounts,
        # names, or confidential source text into a task, even for a named assignee.
        ref = key.split(':')[-1]
        task = dict(department=group.lead, assignee=owner, due=due, response_due=fields.get('response_due', ''),
                    title=f'{group.label} · #{ref}',
                    description=f'{group.action}\n{group.outcome}')
        if partner:
            task['collaborator_' + partner] = '1'
        task_id = workplace.insert_task(db, user[0], 'management', task, direct_scope=direct_scope)
        db.execute('INSERT INTO priority_alert_tasks(task_id,alert_key,group_code,source_path,basis) VALUES (?,?,?,?,?)',
                   (task_id, key, group.code, item.get('lot_href', item['href']), basis(item)))
        return task_id
