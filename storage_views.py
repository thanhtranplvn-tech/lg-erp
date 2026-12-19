"""Aggregate disk capacity only. Do not expose filenames or cross-department matches."""
from pathlib import Path
import shutil
import attachment_store
from auth import is_ceo


def size(n):
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024 or unit == 'TB':
            return f'{n:.1f}'.replace('.', ',').removesuffix(',0') + ' ' + unit
        n /= 1024


def capacity(db):
    path = db.execute('PRAGMA database_list').fetchone()[2]
    if not path:
        return None
    try:
        disk = shutil.disk_usage(Path(path).parent)
    except OSError:
        return None
    # Unprivileged systemd service cannot allocate blocks reserved for root.
    usable = disk.used + disk.free
    if not usable:
        return None
    percent = disk.used * 100 // usable
    level = next((limit for limit in (95, 85, 70) if percent >= limit), 0)
    return percent, level, disk.free


def indicator(db, user, *, detail=False):
    if user[1] != 'admin' and not is_ceo(user):
        return ''
    disk = capacity(db)
    if not disk:
        return ''
    percent, level, free = disk
    labels = {0: 'Bình thường', 70: 'Cần theo dõi', 85: 'Sắp đầy', 95: 'Khẩn cấp'}
    advice = {
        0: 'Cảnh báo trên trang chủ và Bàn làm việc khi ổ đĩa đạt 70%, 85% và 95%.',
        70: 'Kiểm tra tốc độ tăng dung lượng và các bản sao trên cùng ổ đĩa.',
        85: 'Nhờ IT giải phóng dung lượng hoặc mở rộng ổ đĩa sớm.',
        95: 'Báo IT ngay. Máy chủ có thể ngừng nhận tệp và không tạo được phiên đăng nhập.',
    }
    if not detail:
        if not level:
            return ''
        return f"""<aside class="disk-notice disk-{level}" role="alert">
<strong>{labels[level]} · Ổ đĩa đã dùng {percent}%</strong>
<span>Còn {size(free)}. {advice[level]}</span>
<a href="/account#storage">Xem dung lượng</a></aside>"""
    summary = ''
    if attachment_store.enabled(db):
        count, links, original, unique, stored = db.execute("""
            SELECT count(*),coalesce(sum(refs),0),coalesce(sum(original_size*refs),0),
                   coalesce(sum(original_size),0),coalesce(sum(length(payload)),0)
              FROM attachment_objects WHERE refs>0""").fetchone()
        summary = f"""<div class="storage-saving"><strong>Đã tiết kiệm {size(original-stored)}</strong>
<small>{links} lượt đính kèm dùng chung {count} tệp</small></div>
<dl><div><dt>Nhờ tránh lưu trùng</dt><dd>{size(original-unique)}</dd></div>
<div><dt>Nhờ nén</dt><dd>{size(unique-stored)}</dd></div>
<div><dt>Dữ liệu tệp sau tối ưu</dt><dd>{size(stored)}</dd></div></dl>
<small>Chỉ tính nội dung đã tối ưu từ 1 KB. Dung lượng ổ đĩa bao gồm cả ứng dụng khác.</small>"""
    return f"""<section id="storage" class="account-shortcuts storage-panel disk-{level}">
<h2>Dung lượng máy chủ</h2>
<div class="storage-line"><strong>{percent}% đã dùng</strong><span>{labels[level]}</span></div>
<progress value="{percent}" max="100" aria-label="Tỷ lệ ổ đĩa đã dùng"></progress>
<p>Còn {size(free)} khả dụng. {advice[level]}</p>{summary}</section>"""
