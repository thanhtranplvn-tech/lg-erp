"""A private start-of-day briefing. The only write is the last display day."""
from datetime import date, datetime
from html import escape

from auth import is_ceo, user_departments
from daily_queue_views import QUEUE_URL, entry_module
from dashboard_actions import personal_actions
from work_actions import DecisionAction
import ceo_brief
import executive_reports
import manufacturing_orders as orders
import order_updates
import personal_plans
import sales_care
import sales_followup
import training
import web_lead_views
import web_leads
import work_desk
import workplace_updates


URL = '/workplace/today'
WEEK = ('Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ nhật')
TIPS = {
    'management': ('Khi giao việc liên phòng, chốt người chịu trách nhiệm và hạn phản hồi đầu tiên để các phòng chủ động phối hợp.',
                   'Khi có nguy cơ trễ giao, hỏi rõ nguyên nhân, phương án xử lý và thời điểm cập nhật cho khách.'),
    'sales': ('Trước khi xin báo giá, xác nhận dạng sản phẩm, công thức, quy cách, số lượng và ngày khách cần hàng.',
              'Kết thúc cuộc trao đổi bằng một bước cụ thể. Hỏi khách ngày nào thuận tiện để liên hệ lại và lưu lịch hẹn.'),
    'planning': ('Đối chiếu lượng cần mua với tồn khả dụng và phần khách đã trả trước. Báo sớm nếu lịch vật tư ảnh hưởng ngày giao.',
                 'So ngày vật tư về với lịch sản xuất. Nếu chưa chắc lịch, ghi rõ điểm vướng và ngày phản hồi cho Kinh doanh.'),
    'qa': ('Rà các lô đang chờ quyết định. Ghi rõ hồ sơ còn thiếu và người cần bổ sung trước khi xem xét tiếp.',
           'Với lô đang tạm giữ, đối chiếu tình trạng xử lý trong hồ sơ trước khi phản hồi kế hoạch giao.'),
    'qc': ('Ưu tiên mẫu gần hạn trả kết quả. Kiểm tra đúng mã lô, hồ sơ và nơi cần nhận kết quả.',
           'Nếu dự kiến chậm, cập nhật nguyên nhân và mốc trả kết quả cho QA và KHVT.'),
    'ra': ('Đối chiếu hồ sơ công bố với đúng sản phẩm, phiên bản nhãn và mốc phản hồi đang chờ.',
           'Ghi lại lần trao đổi gần nhất, giấy tờ còn thiếu và người cần xác nhận trước khi nộp hồ sơ.'),
    'rnd': ('Trước khi làm mẫu, đối chiếu yêu cầu mới nhất và phiên bản công thức đã thống nhất.',
            'Khi bàn giao mẫu, lưu phiên bản và nội dung cần khách phản hồi để lần chỉnh sau có căn cứ.'),
    'production': ('Đối chiếu kế hoạch ca với vật tư đã sẵn sàng. Báo KHVT ngay khi dự kiến trễ mốc.',
                   'Khi bàn giao ca, cập nhật sản lượng, phần còn lại và điểm cần ca sau tiếp tục.'),
    'maintenance': ('Rà lịch máy cùng kế hoạch sản xuất và xác nhận thời gian dừng máy với người phụ trách.',
                    'Với yêu cầu sửa chữa, ghi tình trạng, người nhận và thời gian dự kiến bàn giao lại.'),
    'design': ('Kiểm tra đúng phiên bản nội dung và quy cách bao bì trước khi gửi bản duyệt.',
               'Ghi rõ điểm đã sửa và người chờ xác nhận để tránh dùng nhầm tệp thiết kế.'),
    'finance-hr': ('Đối chiếu hạn thanh toán với chứng từ và trạng thái phê duyệt. Tách khoản dự kiến khỏi khoản đã thu, chi.',
                   'Rà các hồ sơ chờ bổ sung. Nêu rõ giấy tờ còn thiếu và hẹn thời điểm nhận lại.'),
}
GENERAL = ('Chọn một kết quả cần hoàn thành hôm nay. Nếu cần phối hợp, thống nhất người nhận và thời điểm phản hồi.',
           'Trước khi kết thúc ngày làm việc, cập nhật kết quả và ghi rõ phần cần người khác hỗ trợ.')


def clock():
    return datetime.now(training.VIETNAM)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS daily_brief_views (
        username TEXT PRIMARY KEY REFERENCES users(username) ON DELETE CASCADE,
        last_day TEXT NOT NULL
    )""")


def launcher(csrf, *, compact=False):
    text = 'Việc hôm nay' if compact else 'Việc nên làm hôm nay'
    return (f'<button type="button" hidden class="sd-launch" data-csrf="{escape(csrf)}" '
            f'aria-haspopup="dialog" aria-controls="sd-dialog">{text}</button>'
            '<dialog id="sd-dialog" aria-labelledby="sd-title"></dialog>'
            '<script defer src="/daily-brief.js"></script>')


def _short(text, limit=90):
    value = ' '.join((text or '').split())
    return value if len(value) <= limit else value[:limit-1].rstrip() + '…'


def _when(due, now, *, appointment=False):
    try:
        at = datetime.fromisoformat(due)
    except (TypeError, ValueError):
        return 4, 'Chưa có hạn'
    if at.tzinfo:
        at = at.astimezone(training.VIETNAM)
    short = at.strftime('%d/%m' if at.year == now.year else '%d/%m/%Y')
    if 'T' in due:
        short += ' · ' + at.strftime('%H:%M')
    if appointment:
        return 1, short
    if at.date() < now.date() or ('T' in due and at.tzinfo and at <= now):
        return 0, 'Quá hạn · ' + short
    if at.date() == now.date():
        return 1, 'Hôm nay · ' + short
    return 3, short


def _quote_rank(row, current):
    # A reminder to revisit the quote is distinct from a customer appointment.
    revisit = row['internal_due']
    if revisit and revisit <= current and not row['customer_appointment'] and row['last_contact'] != current:
        if revisit < current:
            return 0, revisit, _date_note('Quá ngày xem lại', revisit)
        if row['valid_until'] != current:
            return 1, revisit, ' · Xem lại hôm nay'
    if row['valid_until'] == current:
        return 1, current, ' · Hết hạn hôm nay'
    expiry = row['valid_until']
    timing = _date_note('Hết hạn' if expiry and expiry < current else 'Hiệu lực đến', expiry)
    return (4 if row['priority'] == 4 else 3), expiry or '9999', timing


def _by_customer(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row['customer_id'], []).append(row)
    return groups


def _inbox(db, role, actor, now, add):
    # Same permissions and escalation rules as the inbox. Group only linked enquiries
    # visible in its history. Separate unassigned reviews from requests to contact.
    groups = {}
    for lead in web_leads.records(db, role, actor, now, only_active=True):
        if not web_lead_views._notify(lead, role, actor):
            continue
        key = (lead['customer_id'], lead['thread_id'], lead['status'], lead['owner'])
        if not lead['customer_id'] and not lead['thread_id']:
            key = lead['id']
        groups.setdefault(key, []).append(lead)
    for items in groups.values():
        lead = min(items, key=web_lead_views._priority)
        if lead['status'] == 'review':
            tip = 'Đối chiếu thông tin liên hệ và người phụ trách trước khi giao.'
        elif lead['owner'] != actor:
            owner = _short(lead['owner_name'] or lead['owner'], 36)
            tip = f'Kiểm tra tiến độ liên hệ với {owner} và chốt mốc phản hồi.'
        else:
            tip = 'Xác nhận nhu cầu, số lượng và thời điểm khách cần hàng. Ghi kết quả sau cuộc gọi.'
        count = f'{len(items)} yêu cầu · ' if len(items) > 1 else ''
        if count:
            tip = 'Xem các yêu cầu cùng khách trước khi liên hệ. ' + tip
        add(0 if lead['sla'] >= 30 else 1, lead['submitted_at'], web_leads.URL + '?id=' + str(lead['id']),
            f"Khách website · {count}{lead['minutes']} phút làm việc",
            lead['name'] or lead['company'] or 'Yêu cầu tư vấn', tip, 'Mở yêu cầu')


def _sales(db, user, allowed, now, add):
    actor, current = user[0], now.date().isoformat()
    role = web_leads.access(user, allowed)
    if role:
        _inbox(db, role, actor, now, add)
    if 'sales' not in user_departments(user) or not sales_care.access(user, allowed):
        return
    pending = sales_care.desk_data(db, 'own', actor, current)[0]
    appointments = _by_customer(row for row in pending if row['due'] <= current)
    reminded = set(appointments)
    for items in appointments.values():
        row = min(items, key=lambda r: (r['due'], r['id']))
        _, label = _when(row['due'], now)
        if len(items) > 1:
            label = f'{len(items)} lịch hẹn · Sớm nhất · {label}'
            advice = 'Xem các lịch của khách trước khi liên hệ để tránh gọi trùng. Ghi kết quả riêng cho từng lịch.'
        else:
            label = 'Lịch hẹn · ' + label
            kind = 'Hỏi nhu cầu tái đơn' if row['kind'] == 'reorder' else 'Hỏi phản hồi báo giá'
            advice = f"{kind} · {row['product']}. Ghi kết quả và ngày hẹn tiếp."
        add(0 if row['due'] < current else 1, row['due'], f"{QUEUE_URL}?care={row['id']}#care-{row['id']}",
            label, row['customer'], advice, 'Mở lịch sớm nhất' if len(items) > 1 else 'Mở lịch hẹn')
    quotes = sales_followup.quote_rows(db, 'own', actor, current)
    for group in sales_followup.customer_groups(quotes, current):
        customer = group['customer_id']
        if customer in reminded:
            continue
        reminded.add(customer)
        # The destination must match the date displayed, even on a later-expiring quote.
        (priority, due, timing), focus = min((_quote_rank(row, current), row['id']) for row in group['rows'])
        add(priority, due, f"{sales_followup.URL}?tab=due&focus={focus}#customer-{customer}",
            f"KH-{customer:06d} · {group['count']} báo giá cần xem{timing}", group['customer'],
            group['guidance'], 'Xem báo giá của khách')
    forecasts = sales_followup.forecasts(db, 'own', actor, current)
    for customer, items in _by_customer(forecasts).items():
        if customer in reminded:
            continue
        row = min(items, key=lambda r: (r['due'], r['line']))
        line = row['line']
        label = f'{len(items)} gợi ý tái đơn' if len(items) > 1 else 'Dự kiến tái đơn'
        add(4, row['due'], f'{sales_followup.URL}?tab=repeat&focus={line}#reorder-{line}',
            _date_note(label, row['due']).removeprefix(' · ') or label, row['customer'],
            f"Kiểm tra nhu cầu {_short(row['product'], 48)}. Chỉ hẹn khi khách đồng ý.",
            'Xem chu kỳ')


def _date_note(kind, value):
    try:
        return f' · {kind} {date.fromisoformat(value):%d/%m/%Y}'
    except (TypeError, ValueError):
        return ''


def _exception_step(row):
    """Only use the owner and dates returned by the authorized report."""
    flags = row.get('flags', ())
    owner = _short(row.get('owner'), 36)
    label = row['label']
    if 'qa_hold' in row:
        label += _date_note('Hạn giao', row['due'])
    elif 'response_due' in row:
        if 'response_late' in flags:
            label += _date_note('Hạn phản hồi', row['response_due'])
        label += _date_note('Hạn xử lý', row['due'])
        if 'unassigned' in flags:
            owner = ''
    elif 'collection_days' in row:
        label += _date_note('Hạn thu', row['due'])
    elif 'payment_days' in row:
        label += _date_note('Hạn chi', row['due'])
    elif row['href'].startswith('/records/legal-documents/'):
        label += _date_note('Hết hiệu lực', row['due'])
    elif 'delivery' not in flags:
        label += _date_note('Hạn xử lý', row['due'])
    return label, (f'{owner} · ' if owner else '') + ceo_brief.next_step(row)


def _oversight(db, user, allowed, current, add):
    if is_ceo(user):
        for row in ceo_brief.exception_list(*ceo_brief.snapshot(db, user, allowed, current)):
            label, advice = _exception_step(row)
            priority = -1 if row.get('qa_hold') and row['severity'] == 1 else 0 if row['severity'] == 1 else 2
            add(priority, row['due'], row['href'], label, row['title'], advice, 'Xem vướng mắc')
    elif 'management' in user_departments(user):
        for section in executive_reports.sections_for(user, allowed):
            if section not in ('quality', 'production'):
                continue
            # Only plan entries carry production risks. Avoid fetching shipments for every lot.
            entries = (executive_reports.plan_entries(db, current) if section == 'production'
                       else executive_reports.quality_entries(db, allowed, current))
            for row in entries:
                if {'hold', 'risk'} & set(row.groups):
                    advice = ('Kiểm tra kết luận chất lượng trước khi xác nhận giao.' if 'hold' in row.groups
                              else 'Xác minh mốc bị vướng và thời điểm có thể giao.')
                    add(1, row.day, row.href, row.status + _date_note(row.day_label, row.day), row.title,
                        f'{row.detail} · {advice}', 'Xem rủi ro')


def _operations(db, user, allowed, current, add):
    scope = orders.scope_for(user, allowed)
    if orders.can_open(scope) and orders.can_track_po(scope, None):
        for topic in order_updates.TOPICS:
            if not scope[topic]:
                continue
            for row in order_updates.records(db, scope, topic, current):
                reasons = row['reasons']
                target = row['plan_target'] if set(reasons) == {'plan'} else row['target']
                kind = 'Hạn giao' if topic == 'planning' else 'Hạn thu'
                if topic == 'finance':
                    advice = 'Đối chiếu lịch thu và số đã nhận.'
                elif target == row['plan_target']:
                    advice = 'Kiểm tra kế hoạch đã nối với dòng đơn.'
                else:
                    advice = 'Xác nhận ngày giao dự kiến và mốc phản hồi.'
                add(1 if 'late' in reasons else 3, row['due'], f"{orders.PO_URL}/{row['po']}#{target}",
                    order_updates.TOPICS[topic] + _date_note(kind, row['due']), row['name'],
                    advice + ' ' + ' · '.join(reasons.values()), 'Mở đơn hàng')
    for module in ('ra', 'rnd'):
        if module not in allowed:
            continue
        for key, title, stage, due in db.execute("""
            SELECT id,title,coalesce(stage,''),due_date FROM work_records
            WHERE kind='live' AND module=? AND owner=? AND status NOT IN ('Hoàn thành','Đã hủy','Đã xác nhận','Tạm dừng')
        """, (module, user[0])):
            add(0 if due and due < current else 1 if due == current else 4, due, f'/records/{module}/{key}',
                ('Công bố' if module == 'ra' else 'Nghiên cứu') + (' · ' + stage if stage else ''), title,
                'Bạn phụ trách · Đối chiếu tài liệu, cập nhật tiến độ và mốc phản hồi.', 'Mở hồ sơ', dated=True)


def _record_key(path):
    # Some list pages identify individual records only by anchor or query.
    if path.startswith((personal_plans.PATH + '#', '/leave#', '/account/salary-advances#',
                        web_leads.URL, sales_followup.URL, QUEUE_URL)):
        return path
    base = path.partition('#')[0]
    # The preferred link retains its exact version and milestone.
    return base.partition('?version=')[0] if base.startswith('/production-plans/') else base


def suggestions(db, user, allowed, assignment, now):
    current = now.date().isoformat()
    ranked = {}

    def add(priority, due, path, label, title, advice, cta='Mở hồ sơ', *, dated=False, decision=False):
        if not path or not path.startswith('/') or path.startswith('//'):
            return
        if dated:
            date_rank, timing = _when(due, now)
            if date_rank == 4:
                priority, due = 4, ''
            label += (' · Hạn xử lý · ' if due else ' · ') + timing
        key = _record_key(path)
        # At equal urgency customer contact and appointments take precedence over a general plan.
        kind = 0 if decision else 1 if path.startswith(web_leads.URL) else 2 if path.startswith(QUEUE_URL) else 3
        rank = (priority, kind, due or '9999', path)
        if key not in ranked or rank < ranked[key][0]:
            ranked[key] = rank, (path, label, title, advice, cta)

    updates = {}
    if 'tasks' in allowed and (user[1] == 'admin' or user_departments(user)):
        queues = workplace_updates.queues(db, user, allowed, current, assignment)
        updates = {i['row']['href']: i for i in queues['mine']}
        for item in queues.get('team', []):
            row = item['row']
            # A team lead may also own this task or have a separate part to contribute.
            if row['href'] in updates:
                continue
            if item['overdue'] or {'unassigned','blocked','revisit','beyond'}.intersection(item['flags']):
                response = 'response_late' in item['flags'] and 'late' not in item['flags']
                due = row['response_due'] if response else row['due']
                dated = _date_note('Hạn phản hồi' if response else 'Hạn xử lý', due)
                label = 'Đã báo vướng' if 'blocked' in item['flags'] else row['label']
                add(1 if item['overdue'] or item['checkpoint'] else 2, due, row['href'], 'Việc của phòng · ' + label + dated,
                    row['title'], workplace_updates.next_step(item), 'Rà soát phân công')

    for entry in personal_actions(db, user, allowed):
        path, title, detail, due = entry
        decision = isinstance(entry, DecisionAction)
        event = entry_module(path)
        # Bare plan links carry the planned start. Versioned team and milestone links carry real deadlines.
        plan_start = event == 'production-plans' and path.removeprefix('/production-plans/').isdigit()
        if plan_start or event in ('leave', 'meetings', 'training', 'salary-advances'):
            priority, timing = _when(due, now, appointment=True)
            if plan_start:
                timing = 'Dự kiến bắt đầu sản xuất · ' + timing if priority == 1 else 'Chưa có ngày dự kiến bắt đầu sản xuất'
            else:
                timing = ('Ngày muốn nhận · ' if event == 'salary-advances' else 'Lịch · ') + timing
            if priority == 1 and due[:10] > current:
                priority = 3
        else:
            priority, timing = _when(due, now)
            if due and event == 'production-plans':
                timing = ('Mốc phối hợp · ' if '#team-' in path else 'Mốc kế hoạch · ') + timing
            elif due and event in ('supplier-payments','quotations','deliveries'):
                kind = {'supplier-payments':'Hạn chi', 'quotations':'Hạn báo giá', 'deliveries':'Hẹn giao'}[event]
                timing = kind + ' · ' + timing
        if decision:
            priority = min(priority, 1 if 'management' in user_departments(user) else 2)
        item = updates.get(path)
        if item:
            row = item['row']
            detail = workplace_updates.next_step(item)
            if not item.get('collaborating') and item['response_pending'] and row['response_due']:
                timing = 'Hạn phản hồi lần đầu · ' + timing
                deadline = '/'.join(reversed(row['due'].split('-'))) if row['due'] else 'chưa xác định'
                detail = f'Hạn xử lý {deadline} · {detail}'
            elif due:
                timing = 'Hạn xử lý · ' + timing
            if not item.get('collaborating'):
                timing = 'Bạn phụ trách · ' + timing
            if 'cooperation' in item['flags'] or 'stale' in item['flags']:
                priority = min(priority, 2)
            if not item.get('collaborating') and item.get('checkpoint'):
                point = item['checkpoint']
                if point['revisit'] <= current:
                    priority = min(priority, 0 if point['revisit'] < current else 1)
                    timing = ('Quá ngày báo lại' if point['revisit'] < current else 'Báo lại hôm nay') + ' · ' + timing
                elif point['blocker'] or 'beyond' in item['flags']:
                    priority = min(priority, 2)
        add(priority, due, path, ('Chờ quyết định · ' if decision else '') + timing, title, detail,
            'Xem để quyết định' if decision else 'Mở hồ sơ', decision=decision)

    for key, title, due, owner, name, progress in work_desk.plans(db, user[0]):
        if (due or '') <= current and progress < 100:
            responsible = '' if owner == user[0] else f'{_short(name, 36)} phụ trách · '
            add(0 if due and due < current else 1, due, f'{personal_plans.PATH}#personal-plan-{key}',
                'Kế hoạch cá nhân' if owner == user[0] else 'Kế hoạch phối hợp', title,
                f'{responsible}Đã ghi nhận {progress}%. Cập nhật kết quả hoặc nêu trở ngại.', 'Mở kế hoạch', dated=True)
    for start, path, title, kind, _ in work_desk.agenda(db, user, now.strftime('%Y-%m-%dT%H:%M')):
        if start[:10] == current:
            add(1, start, path, kind + ' · ' + start[11:16], title, 'Kiểm tra giờ, tài liệu và nội dung cần chuẩn bị.', 'Xem lịch')
    _sales(db, user, allowed, now, add)
    _oversight(db, user, allowed, current, add)
    _operations(db, user, allowed, current, add)
    return [item for _, item in sorted(ranked.values())]


def _tip(team, day, rows):
    # Use the first actionable file, not the employee's job title alone. No free text is sent elsewhere.
    if rows:
        path, label, _, advice, _ = rows[0]
        module = entry_module(path)
        if path.startswith(web_leads.URL):
            if 'Đối chiếu' in advice or 'Kiểm tra' in advice:
                return 'Kiểm tra ai đang phụ trách trước khi giao lại để tránh hai người cùng gọi khách.'
            return 'Có thể hỏi “Anh chị đã có công thức hay cần bên em phát triển mẫu? Mình dự kiến bao nhiêu hộp và cần hàng khi nào?”'
        if 'Hạn phản hồi lần đầu' in label or 'Hạn phản hồi lần đầu' in advice:
            return 'Phản hồi trước bằng ba ý ngắn. Đã nhận việc gì, cần ai hỗ trợ và khi nào có kết quả dự kiến.'
        if 'Chờ quyết định' in label and team == 'management':
            return 'Xem phiên bản mới nhất và tác động đến hạn giao. Nếu cần bổ sung, ghi rõ nội dung còn thiếu và người phản hồi.'
        if path.startswith(sales_followup.URL + '?tab=due'):
            return 'Xem lịch hẹn và lần liên hệ gần nhất để tránh gọi trùng. Ghi kết quả riêng cho từng báo giá.'
        if path.startswith(sales_followup.URL + '?tab=repeat'):
            return 'Chu kỳ đặt hàng chỉ để tham khảo. Xem các sản phẩm của cùng khách và kiểm tra lịch hẹn trước khi liên hệ.'
        if path.startswith(QUEUE_URL + '?care='):
            return 'Xem lần liên hệ gần nhất trước khi gọi. Nếu khách chưa nghe máy, lưu đúng kết quả và ngày thử lại.'
        guidance = {
            'quality-lots': 'Đối chiếu mã lô và trạng thái QA trước khi báo KHVT. Giữ nguyên trạng thái tạm giữ đến khi có quyết định hợp lệ.',
            'quality-incidents': 'Kiểm tra tình trạng kiểm soát sự cố và người chịu trách nhiệm cho hành động tiếp theo.',
            'deliveries': 'Kiểm tra đúng lô, số lượng được phép giao, địa chỉ và người nhận trước khi xác nhận.',
            'production-plans': 'So mốc dự kiến với ngày cần giao. Khi có nguy cơ trễ, báo rõ phần việc bị ảnh hưởng và thời điểm có thể cập nhật.',
            'document-submissions': 'Mở bản mới nhất và xem ghi chú sửa đổi. Phân biệt duyệt nội dung với xác nhận tài liệu đã ký.',
            'supplier-payments': 'Đối chiếu bên nhận, chứng từ và các lần đã thanh toán trước khi quyết định.',
            'training': 'Mở tài liệu trước buổi học. Ghi một tình huống thực tế cần người hướng dẫn giải đáp.',
            'meetings': 'Chuẩn bị nội dung cần chốt. Sau họp ghi rõ ai thực hiện và hạn phản hồi.',
        }
        if module in guidance:
            return guidance[module]
    tips = TIPS.get(team, GENERAL)
    return tips[day.toordinal() % len(tips)]


def fragment(user, now, rows):
    day = now.date()
    teams = user_departments(user)
    team = 'management' if 'management' in teams else next(iter(teams), '')
    tip = _tip(team, day, rows)
    count = len(rows)
    if not count:
        summary = 'Chưa có việc nổi bật trong phạm vi bạn được xem. Hãy kiểm tra lịch và kế hoạch hôm nay.'
    elif count == 1:
        summary = 'Có một mục cần xem hôm nay.'
    elif count > 3:
        summary = f'Ưu tiên 3 trong {count} mục cần xem. Mở từng hồ sơ để kiểm tra và cập nhật.'
    else:
        summary = f'{count} mục cần xem theo thứ tự ưu tiên.'
    cards = ''.join(
        f'<li><a href="{escape(path)}"><span class="sd-label">{escape(_short(label, 75))}</span>'
        f'<strong>{escape(_short(title))}</strong><p>{escape(_short(advice, 150))}</p>'
        f'<span class="sd-go">{escape(cta)} →</span></a></li>'
        for path, label, title, advice, cta in rows[:3])
    more = f'<a href="{QUEUE_URL}#desk-queue">Bàn làm việc →</a>'
    if is_ceo(user):
        more = f'<a href="{ceo_brief.URL}">Bản tin sáng →</a>'
    return f"""<div class="sd-head"><div><span>{WEEK[day.weekday()].upper()} · {day:%d/%m/%Y}</span>
<h2 id="sd-title">Việc nên làm hôm nay</h2></div>
<button type="button" aria-label="Đóng" data-sd-close>×</button></div>
<div class="sd-body"><p class="sd-summary">{summary}</p><ol>{cards}</ol>
<aside><strong>Gợi ý hôm nay</strong><p>{escape(tip)}</p>{more}</aside></div>
<div class="sd-foot"><small>Tự hiện một lần mỗi ngày</small><button type="button" data-sd-close>Đã rõ</button></div>"""


def open_for(db, user, allowed, assignment, mode, now):
    if mode not in ('manual', 'auto') or not user:
        raise PermissionError
    now = now.astimezone(training.VIETNAM)
    key = user[0], now.date().isoformat()
    with db:
        db.execute('BEGIN')
        profile = db.execute("""SELECT username,role,modules,full_name,department,position FROM users
                                WHERE username=? AND active=1 AND locked=0""", (user[0],)).fetchone()
        if not profile or tuple(profile) != tuple(user):
            raise PermissionError
        if mode == 'auto' and db.execute('SELECT 1 FROM daily_brief_views WHERE username=? AND last_day>=?', key).fetchone():
            return ''
        content = fragment(user, now, suggestions(db, user, allowed, assignment, now))
    # Compute outside the write lock. One winning insert/update per user and VN calendar day.
    with db:
        changed = db.execute("""INSERT INTO daily_brief_views(username,last_day) VALUES(?,?)
            ON CONFLICT(username) DO UPDATE SET last_day=excluded.last_day
            WHERE last_day<excluded.last_day""", key).rowcount
    return content if changed or mode == 'manual' else ''
