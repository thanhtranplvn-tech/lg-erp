import json
from html import escape

from qc import QC_RESULTS, QC_STATES, can_assign_qc, qc_employees, qc_state
from quotation_views import text_area, text_input


QC_URL = '/module/qc'


def upload_controls():
    return """<label>Tệp đính kèm (tối đa 10 tệp, tổng 25 MB)
<input type="file" name="attachment" multiple accept=".pdf,.docx,.xlsx,.csv,.txt,.png,.jpg,.jpeg"></label>"""


def qc_form(path, csrf, body, label, *, action='', revision=0):
    return f"""<form method="post" action="{path}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="{action}">
<input type="hidden" name="revision" value="{revision}">{body}<button>{label}</button></form>"""


def result_fields(values, required):
    selected = values.get('result')
    options = ''.join(
        f'<label class="quote-check"><input type="radio" name="result" value="{key}"'
        f'{" checked" if selected == key else ""}{" required" if required else ""}> {label}</label>'
        for key, label in QC_RESULTS.items()
    )
    return (f'<fieldset class="permissions"><legend>Kết luận QC</legend>{options}</fieldset>'
            + text_area('conclusion', 'Kết luận hoặc chỉ tiêu không đạt', values.get('conclusion', ''),
                        limit=4000, required=required))


def qc_fields(db, user, values):
    fields = ''.join(text_input(key, label, values.get(key) or '', limit=limit) for key, label, limit in (
        ('code', 'Mã hồ sơ QC', 80), ('sample', 'Mẫu kiểm – tên nguyên liệu hoặc thành phẩm', 180),
        ('stage', 'Giai đoạn của sản phẩm', 100),
    ))
    if can_assign_qc(user):
        people = qc_employees(db)
        for key, label in (('sampler', 'Người phụ trách lấy mẫu'), ('tester', 'Người phụ trách kiểm mẫu')):
            selected = values.get(key) or ''
            options = ''.join(
                f'<option value="{escape(name)}"{" selected" if name == selected else ""}>'
                f'{escape(full_name or name)} ({escape(name)})</option>' for name, full_name in people
            )
            if selected and selected not in {name for name, _ in people}:
                options += f'<option value="{escape(selected)}" selected>{escape(selected)} (đã lưu)</option>'
            fields += f'<label>{label}<select name="{key}"><option value="">Chưa phân công</option>{options}</select></label>'
    return ('<div class="profile-fields">' + fields + '</div>'
            + text_area('standard', 'Tiêu chuẩn cơ sở (TCCS)', values.get('standard') or '', limit=4000, required=False))


def qc_index(db, user, csrf, *, title, selected='', values=None, plan_visible=False):
    values = values or {}
    entries = []
    for identity, code, sample, stage, status, latest in db.execute("""
        SELECT r.id,r.code,r.title,r.stage,r.status,
               (SELECT result FROM qc_attempts WHERE record_id=r.id ORDER BY number DESC LIMIT 1)
        FROM work_records r WHERE module='qc' ORDER BY r.id DESC
    """):
        state = qc_state({'status': status, 'result': latest})
        if selected in QC_STATES and selected != state:
            continue
        entries.append(f'<a class="work-row" href="/records/qc/{identity}"><span>{escape(code or f"HS-{identity:04d}")}</span>'
                       f'<strong>{escape(sample)}<small>{escape(stage or "")}</small></strong>'
                       f'<span class="tag">{QC_STATES[state]}</span></a>')
    filters = ''.join(f'<a class="tag" href="?status={key}"{" aria-current=true" if selected == key else ""}>{label}</a>'
                      for key, label in QC_STATES.items())
    controls = qc_fields(db, user, values) + result_fields(values, False) + upload_controls()
    creation = qc_form('/records/qc', csrf, controls, 'Lưu hồ sơ QC')
    plan_link = '<a class="back-link" href="/production-plans">Theo dõi kế hoạch sản xuất liên phòng</a>' if plan_visible else ''
    return f"""<header class="page-intro"><h1>{escape(title)}</h1></header>
{plan_link}
<details class="panel action-panel"{' open' if values else ''}><summary>Tạo hồ sơ QC</summary>
<p class="subtle">Hồ sơ mới bắt đầu ở trạng thái Đang kiểm mẫu. Nếu đã có kết quả, có thể lưu kết luận ngay.</p>
{creation}</details>
<section class="panel"><h2>Hồ sơ QC</h2><div class="filters"><a class="tag" href="{QC_URL}">Tất cả</a>{filters}</div>
{''.join(entries) or '<p>Không có hồ sơ phù hợp.</p>'}</section>"""


def qc_detail(db, record, user, csrf, values=None):
    values = values or {}
    identity = record['id']
    path = f'/records/qc/{identity}'
    state = qc_state(record)
    attempts = db.execute("""
        SELECT id,number,result,conclusion,author,created_at FROM qc_attempts WHERE record_id=? ORDER BY number
    """, (identity,)).fetchall()
    attachments = {}
    for file_id, attempt, name in db.execute('SELECT id,attempt_id,name FROM qc_files WHERE record_id=? ORDER BY id',
                                             (identity,)):
        attachments.setdefault(attempt, []).append(f'<li><a href="/qc-files/{file_id}">{escape(name)}</a></li>')
    legacy_history = ''.join(
        f'<li><strong>{escape(author)}</strong> · {escape(at)}<p class="record-text">{escape(note)}</p>'
        + (f'<a href="{path}/files/{file_id}">{escape(name)}</a>' if name else '') + '</li>'
        for file_id, author, at, note, name in db.execute("""
            SELECT id,author,created_at,note,file_name FROM work_updates WHERE record_id=? ORDER BY id DESC
        """, (identity,))
    )
    history = ''.join(
        f'<li><strong>Lần {number} · {QC_RESULTS[result]}</strong><small>{escape(author)} · {at} UTC</small>'
        f'<p class="record-text">{escape(note)}</p><ul>{"".join(attachments.get(attempt, []))}</ul></li>'
        for attempt, number, result, note, author, at in attempts
    )
    defaults = dict(record, sample=record['project'] or record['title'])
    legacy_conclusion = ''
    if 'attributes' in record.keys():
        attributes = json.loads(record['attributes'] or '{}')
        if not defaults['standard']:
            defaults['standard'] = attributes.get('Chỉ tiêu kiểm nghiệm', '')
        if not attempts and attributes.get('Kết luận QC'):
            legacy_conclusion = f'<p class="record-text"><strong>Kết luận đã lưu</strong> {escape(attributes["Kết luận QC"])}</p>'
    revision = record['revision']
    edit = qc_form(path, csrf, qc_fields(db, user, values if values.get('action') == 'details' else defaults)
                   + upload_controls(), 'Lưu thông tin QC', action='details', revision=revision)
    test = ''
    if state != 'complete' and (not record['tester'] or record['tester'] == user[0] or can_assign_qc(user)):
        name = f'Kiểm mẫu lần {len(attempts) + 1}' if attempts else 'Kết luận lần kiểm đầu tiên'
        controls = qc_form(path, csrf, result_fields(values, True) + upload_controls(), 'Lưu kết luận',
                           action='result', revision=revision)
        test = f'<section class="panel"><h2>{name}</h2>{controls}</section>'
    names = dict(qc_employees(db))
    sampler, tester = (names.get(record[key]) or record[key] or 'Chưa phân công' for key in ('sampler', 'tester'))
    main_files = ''.join(attachments.get(None, []))
    return f"""<a class="back-link" href="{QC_URL}">← Hồ sơ QC</a>
<header class="operations-heading"><div><h1>{escape(record['code'] or '')} · {escape(record['title'])}</h1>
<p>{QC_STATES[state]}</p></div></header>
<section class="panel"><h2>Thông tin hồ sơ</h2><dl class="profile-fields">
<div><dt>Mẫu kiểm</dt><dd>{escape(defaults['sample'])}</dd></div>
<div><dt>Giai đoạn sản phẩm</dt><dd>{escape(record['stage'] or 'Chưa nhập')}</dd></div>
<div><dt>Người phụ trách lấy mẫu</dt><dd>{escape(sampler)}</dd></div>
<div><dt>Người phụ trách kiểm mẫu</dt><dd>{escape(tester)}</dd></div></dl>
<h3>Tiêu chuẩn cơ sở (TCCS)</h3><p class="record-text">{escape(defaults['standard'] or 'Chưa nhập')}</p>
<p class="record-text">{escape(record['description'])}</p>
{f'<h3>Tệp hồ sơ</h3><ul>{main_files}</ul>' if main_files else ''}
<details{' open' if values.get('action') == 'details' else ''}><summary>Sửa hồ sơ, phân công hoặc thêm tệp</summary>{edit}</details></section>
{test}<section class="panel"><h2>Lịch sử các lần kiểm</h2>{legacy_conclusion}<ul>{history or '<li>Chưa lưu kết luận theo lần kiểm.</li>'}</ul></section>
{f'<section class="panel"><h2>Cập nhật cũ</h2><ul>{legacy_history}</ul></section>' if legacy_history else ''}"""
