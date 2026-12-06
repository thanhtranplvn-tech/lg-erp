import json
from html import escape

from file_views import batch_upload
from qc import QC_FILE_COUNT, QC_FILE_LIMIT, QC_RESULTS, QC_STATES, can_assign_qc, qc_employees, qc_state
from quotation_views import text_area, text_input


QC_URL = '/module/qc'


def upload_controls():
    return '<div class="qc-upload">' + batch_upload(max_files=QC_FILE_COUNT, max_total=QC_FILE_LIMIT) + '</div>'


def qc_form(path, csrf, body, label, *, action='', revision=0):
    return f"""<form class="qc-form" method="post" action="{path}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="{action}">
<input type="hidden" name="revision" value="{revision}">{body}<button>{label}</button></form>"""


def result_fields(values, required):
    selected = values.get('result')
    options = ''.join(
        f'<label class="qc-result-option qc-result-{key}"><input type="radio" name="result" value="{key}"'
        f'{" checked" if selected == key else ""}{" required" if required else ""}> {label}</label>'
        for key, label in QC_RESULTS.items()
    )
    return (f'<fieldset class="qc-result"><legend>Kết luận QC</legend>{options}</fieldset>'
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


def qc_index(db, user, csrf, *, title, selected='', values=None, plan_visible=False, quality_visible=False):
    values = values or {}
    counts = dict.fromkeys(QC_STATES, 0)
    selected = selected if selected in QC_STATES else ''
    entries = []
    for identity, code, sample, stage, status, latest in db.execute("""
        SELECT r.id,r.code,r.title,r.stage,r.status,
               (SELECT result FROM qc_attempts WHERE record_id=r.id ORDER BY number DESC LIMIT 1)
        FROM work_records r LEFT JOIN qc_details d ON d.record_id=r.id
        WHERE module='qc' AND coalesce(d.linked,0)=0 ORDER BY r.id DESC
    """):
        state = qc_state({'status': status, 'result': latest})
        counts[state] += 1
        if selected and selected != state:
            continue
        entries.append(f'<a class="work-row" href="/records/qc/{identity}"><span>{escape(code or f"HS-{identity:04d}")}</span>'
                       f'<strong>{escape(sample)}<small>{escape(stage or "")}</small></strong>'
                       f'<span class="tag qc-state-{state}">{QC_STATES[state]}</span></a>')
    metrics = [('', 'Tất cả hồ sơ', sum(counts.values())),
               *((key, QC_STATES[key], counts[key]) for key in ('testing', 'retest', 'complete'))]
    cards = ''.join(
        f'<a class="decision-card qc-metric-{key or "all"}"'
        f' href="{QC_URL}{f"?status={key}" if key else ""}#qc-records"'
        f'{" aria-current=true" if selected == key else ""}><span>{label}</span><strong>{count}</strong></a>'
        for key, label, count in metrics
    )
    controls = (
        f'<div class="qc-form-section"><h3>Thông tin mẫu kiểm</h3>{qc_fields(db, user, values)}</div>'
        f'<details class="qc-optional"{" open" if values.get("result") or values.get("conclusion") else ""}>'
        f'<summary>Kết luận nếu đã có</summary>{result_fields(values, False)}</details>{upload_controls()}'
    )
    creation = qc_form('/records/qc', csrf, controls, 'Lưu hồ sơ QC')
    plan_link = '<a href="/production-plans">Theo dõi kế hoạch sản xuất</a>' if plan_visible else ''
    lot_link = '<a class="button" href="/records/quality-lots">Chất lượng theo lô</a>' if quality_visible else ''
    return f"""<header class="operations-heading planning-heading qc-heading"><div><h1>{escape(title)}</h1>
<p>Theo dõi mẫu kiểm, kết luận và các lần kiểm lại.</p></div><div class="filters">{lot_link}{plan_link}</div></header>
<nav class="decision-grid planning-metrics qc-metrics" aria-label="Lọc hồ sơ theo trạng thái">{cards}</nav>
<details class="panel action-panel qc-create"{' open' if values else ''}><summary>Tạo hồ sơ QC</summary>
{creation}</details>
<section class="panel" id="qc-records"><div class="section-lead"><h2>Hồ sơ QC</h2>
<span class="tag">{QC_STATES.get(selected, 'Tất cả')} · {len(entries)}</span></div>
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
    history = []
    for attempt, number, result, note, author, at in attempts:
        files = ''.join(attachments.get(attempt, []))
        history.append(f"""<li><strong class="tag qc-result-{result}">Lần {number} · {QC_RESULTS[result]}</strong>
<small>{escape(author)} · {at} UTC</small><p class="record-text">{escape(note)}</p>
{f'<ul class="qc-file-list">{files}</ul>' if files else ''}</li>""")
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
        test = f'<section class="panel qc-test-panel"><h2>{name}</h2>{controls}</section>'
    names = dict(qc_employees(db))
    sampler, tester = (names.get(record[key]) or record[key] or 'Chưa phân công' for key in ('sampler', 'tester'))
    main_files = ''.join(attachments.get(None, []))
    return f"""<a class="back-link" href="{QC_URL}">← Hồ sơ QC</a>
<header class="operations-heading qc-heading"><div><p>{escape(record['code'] or f'HS-{identity:04d}')}</p>
<h1>{escape(record['title'])}</h1></div><span class="tag qc-state-{state}">{QC_STATES[state]}</span></header>
<div class="qc-detail-grid"><div>
<section class="panel"><h2>Thông tin hồ sơ</h2><dl class="profile-fields qc-facts">
<div><dt>Mẫu kiểm</dt><dd>{escape(defaults['sample'])}</dd></div>
<div><dt>Giai đoạn sản phẩm</dt><dd>{escape(record['stage'] or 'Chưa nhập')}</dd></div>
<div><dt>Người phụ trách lấy mẫu</dt><dd>{escape(sampler)}</dd></div>
<div><dt>Người phụ trách kiểm mẫu</dt><dd>{escape(tester)}</dd></div></dl>
<h3>Tiêu chuẩn cơ sở (TCCS)</h3><p class="record-text">{escape(defaults['standard'] or 'Chưa nhập')}</p>
<p class="record-text">{escape(record['description'])}</p>
{f'<h3>Tệp hồ sơ</h3><ul class="qc-file-list">{main_files}</ul>' if main_files else ''}
<details{' open' if values.get('action') == 'details' else ''}><summary>Sửa hồ sơ, phân công hoặc thêm tệp</summary>{edit}</details></section>
{test}</div><div>
<section class="panel"><h2>Lịch sử các lần kiểm</h2>{legacy_conclusion}<ul class="qc-history">
{''.join(history) or '<li>Chưa lưu kết luận theo lần kiểm.</li>'}</ul></section>
{f'<section class="panel"><h2>Cập nhật cũ</h2><ul>{legacy_history}</ul></section>' if legacy_history else ''}
</div></div>"""
