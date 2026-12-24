"""Life Gift's RA register uses the same document and revision IDs as the library."""
from html import escape

from file_views import batch_upload
from legal_documents import LEGAL_URL, LIBRARY_EXTENSIONS, REGULATORY, SHARING, status

PRODUCTS_URL = LEGAL_URL + '?section=product'
CLASSIFICATIONS = ('Thực phẩm bảo vệ sức khỏe', 'Thực phẩm bổ sung', 'Thực phẩm dinh dưỡng y học',
                   'Thực phẩm dùng cho chế độ ăn đặc biệt', 'Thực phẩm thông thường', 'Mỹ phẩm', 'Thiết bị y tế')
DETAILS = (
    ('title', 'Tên sản phẩm'), ('classification', 'Phân loại'), ('reference', 'Số công bố'), ('issued', 'Ngày công bố'),
    ('regulatory', 'Tình trạng công bố'), ('holder', 'Đơn vị đứng tên'), ('issuer', 'Cơ quan tiếp nhận'),
    ('site', 'Cơ sở sản xuất'), ('dosage_form', 'Dạng sản phẩm'), ('packaging', 'Quy cách đóng gói'),
    ('ingredients', 'Thành phần chính'), ('uses', 'Công dụng'), ('audience', 'Đối tượng sử dụng'),
)


def product_form(db, csrf, values, current=None, error=''):
    def value(key):
        return escape(str(values.get(key) or ''))

    def options(items, selected):
        return ''.join(f'<option value="{escape(key)}"{" selected" if key == selected else ""}>{escape(label)}</option>'
                       for key, label in items)

    target = LEGAL_URL
    base = keep = ''
    if current:
        target += f'/{current["document"]}'
        base = f'<input type="hidden" name="base" value="{current["id"]}">'
        names = [current['filename']] if current['filename'] else []
        names.extend(name for name, in db.execute('SELECT filename FROM legal_extra_files WHERE revision=? ORDER BY id',
                                                 (current['id'],)))
        if names:
            checked = ' checked' if not error or values.get('keep_files') else ''
            keep = f"""<label><input type="checkbox" name="keep_files" value="1"{checked}> Giữ tệp từ phiên bản trước</label>
<small>{escape(' · '.join(names))}</small>
<small>Chọn tệp mới sẽ thay toàn bộ tệp trong nhóm tương ứng. Bản cũ vẫn nằm trong lịch sử.</small>"""
    alert = (f'<p class="alert" role="alert">{escape(error)} Nếu vừa chọn tệp mới, hãy chọn lại tệp.</p>' if error else '')
    kinds = ''.join(f'<option value="{name}"></option>' for name in CLASSIFICATIONS)
    stages = options([(s, s or 'Chưa ghi nhận') for s in REGULATORY], values.get('regulatory', ''))
    sharing = options([(k, v) for k, v in SHARING.items() if k != 'customer'], values.get('sharing', 'restricted'))
    picker = batch_upload('Hồ sơ công bố, nhãn và tài liệu liên quan', extensions=LIBRARY_EXTENSIONS, removable=True)
    action = 'revise' if current and current['revoked_by'] else 'upload'
    heading_tag = 'h2' if current else 'h1'
    return f"""<section id="tai-ho-so" class="panel library-upload ra-register-form" aria-labelledby="upload-title">
<header><{heading_tag} id="upload-title">{'Cập nhật sản phẩm' if current else 'Thêm sản phẩm Life Gift'}</{heading_tag}></header>
{alert}<form method="post" action="{target}" enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="{action}">
<input type="hidden" name="section" value="product"><input type="hidden" name="company_product" value="1">{base}
<small>Chỉ cần tên và phân loại để lưu. ERP tự đánh số thứ tự. Có thể bổ sung hồ sơ sau.</small>
<div class="profile-fields">
<label>Tên sản phẩm *<input name="title" required maxlength="160" value="{value('title')}" placeholder="Đúng tên trên hồ sơ công bố"></label>
<label>Phân loại *<input name="classification" list="ra-types" required maxlength="120" value="{value('classification')}" placeholder="Chọn hoặc nhập phân loại khác"></label>
<datalist id="ra-types">{kinds}</datalist>
<label>Số công bố<input name="reference" maxlength="80" value="{value('reference')}" placeholder="Giữ nguyên dấu / và số 0 đầu"></label>
<label>Ngày công bố<input type="date" name="issued" value="{value('issued')}"></label>
<label>Dạng sản phẩm<input name="dosage_form" maxlength="120" value="{value('dosage_form')}" placeholder="Ví dụ viên nang cứng"></label>
<label>Quy cách đóng gói<input name="packaging" maxlength="300" value="{value('packaging')}" placeholder="Ví dụ hộp 3 vỉ × 10 viên"></label>
</div>
<label>Công dụng<textarea name="uses" rows="2" maxlength="2000" placeholder="Ghi theo nội dung hồ sơ công bố">{value('uses')}</textarea></label>
<div class="profile-fields">
<label>Đối tượng sử dụng<textarea name="audience" rows="2" maxlength="500">{value('audience')}</textarea></label>
<label>Thành phần chính<textarea name="ingredients" rows="2" maxlength="1500">{value('ingredients')}</textarea></label></div>
<h3>Thông tin công bố</h3>
<div class="profile-fields">
<label>Tình trạng công bố<select name="regulatory">{stages}</select></label>
<label>Ngày hết hiệu lực (nếu có)<input type="date" name="expires" value="{value('expires')}"></label>
<label>Đơn vị đứng tên<input name="holder" maxlength="200" value="{value('holder')}"></label>
<label>Cơ quan tiếp nhận<input name="issuer" maxlength="200" value="{value('issuer')}"></label>
</div>
<label>Cơ sở sản xuất<input name="site" maxlength="300" value="{value('site')}" placeholder="Tên và địa chỉ nhà máy"></label>
<h3>Tài liệu đính kèm</h3>
<div class="library-picker" data-library-limits="{{}}">{keep}{picker}
<small role="status" data-upload-total></small>
<label>Liên kết tệp hoặc thư mục Google Drive<input name="drive_url" type="url" maxlength="1024" value="{value('drive_url')}" placeholder="https://drive.google.com/…"></label>
<small>Với bộ hồ sơ lớn, dán liên kết và kiểm tra quyền truy cập trên Drive.</small></div>
<div class="library-upload-fields" {'data-keep-open' if error else ''}>
<details><summary>Bản gốc chỉ dành cho bộ phận quản lý</summary>
<label>Tệp nội bộ<input name="original" type="file" multiple accept="{','.join(sorted(LIBRARY_EXTENSIONS))}"></label>
<small>Tối đa 5 tệp tính cả bản gốc và tệp đính kèm.</small></details>
<label>Quyền sử dụng sau khi duyệt<select name="sharing">{sharing}</select></label>
<label>Ghi chú phiên bản<textarea name="note" maxlength="1000" placeholder="Ví dụ bổ sung công văn thay đổi nhãn">{value('note')}</textarea></label>
<div class="filters"><button>{'Lưu phiên bản mới' if current else 'Lưu hồ sơ sản phẩm'}</button>
<a href="{target if current else PRODUCTS_URL}">Hủy</a></div></div></form></section>"""


def product_details(row):
    fields = []
    for key, label in DETAILS:
        if row[key]:
            value = '/'.join(row[key].split('-')[::-1]) if key == 'issued' else row[key]
            fields.append(f'<div><dt>{label}</dt><dd>{escape(value)}</dd></div>')
    return f'<dl class="ra-register-details">{"".join(fields)}</dl>'


def register_table(rows, filtered):
    if not rows:
        message = ('Không có sản phẩm Life Gift khớp bộ lọc.' if filtered else
                   'Chưa có sản phẩm Life Gift. Chọn “Thêm sản phẩm” để lập hồ sơ đầu tiên.')
        return f'<p class="library-empty">{message}</p>'
    lines = []
    for index, row in enumerate(sorted(rows, key=lambda r: r['title'].casefold()), 1):
        day = '/'.join(row['issued'].split('-')[::-1]) if row['issued'] else '—'
        stage = 'Công bố · ' + escape(row['regulatory'] or 'Chưa ghi nhận')
        state = status(row)
        tone = {'Đang sử dụng': 'good', 'Chờ duyệt': 'wait', 'Sắp hết hiệu lực': 'wait',
                'Hết hiệu lực': 'late', 'Đã thu hồi': 'late'}.get(state, '')
        lines.append(f"""<tr><td>{index}</td>
<th scope="row"><a href="{LEGAL_URL}/{row['document']}">{escape(row['title'])}</a>
<small>{escape(' · '.join(v for v in (row['dosage_form'], row['packaging']) if v))}</small></th>
<td data-label="Phân loại">{escape(row['classification'])}</td>
<td data-label="Ngày công bố">{escape(day)}</td><td data-label="Số công bố">{escape(row['reference'] or '—')}</td>
<td data-label="Duyệt ERP"><span class="vault-status {tone}">{state}</span><small>{stage}</small></td></tr>""")
    return f"""<table class="ra-register"><caption>Sản phẩm Life Gift · {len(rows)}</caption>
<thead><tr><th>STT</th><th>Tên sản phẩm</th><th>Phân loại</th><th>Ngày công bố</th><th>Số công bố</th>
<th>Duyệt ERP</th></tr></thead><tbody>{''.join(lines)}</tbody></table>"""
