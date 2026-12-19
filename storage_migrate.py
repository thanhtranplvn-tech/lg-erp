"""Produce a verified, compact database beside an offline copy. Never replace the source."""
import argparse
import os
from pathlib import Path
import shutil
import sqlite3
from contextlib import closing
import attachment_store


def export(source, destination, *, restore=False):
    source = source.resolve(strict=True)
    if not source.is_file() or destination.exists():
        raise ValueError('Chọn tệp nguồn hợp lệ và tên tệp đích chưa tồn tại.')
    if any(Path(str(destination) + suffix).exists() for suffix in ('-wal', '-shm', '-journal')):
        raise ValueError('Thư mục đích còn tệp giao dịch trùng tên.')
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as live:
        if not live.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone():
            raise ValueError('Không tìm thấy bảng người dùng ERP.')
        size = source.stat().st_size
        if attachment_store.enabled(live):
            size += live.execute('SELECT coalesce(sum(original_size*refs),0) FROM attachment_objects').fetchone()[0]
        if shutil.disk_usage(destination.parent).free < size * 3 + 64 * 1024**2:
            raise OSError('Không đủ dung lượng để chuyển đổi và kiểm tra bản sao.')
        os.close(os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        try:
            with closing(sqlite3.connect(destination)) as target:
                live.backup(target)
                target.execute('PRAGMA journal_mode=DELETE')
                target.execute('PRAGMA foreign_keys=ON')
                changed = attachment_store.convert(target, restore=restore)
                target.execute('VACUUM')
                if target.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise sqlite3.IntegrityError('Integrity check failed')
                attachment_store.verify(target)
                return changed
        except BaseException:
            destination.unlink(missing_ok=True)
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--restore-inline', action='store_true', help='Restore original bytes for earlier ERP releases')
    args = parser.parse_args()
    count = export(args.source, args.destination, restore=args.restore_inline)
    print(f'Đã kiểm tra bản sao. Chuyển {count} lượt tệp. Dung lượng {args.destination.stat().st_size:,} byte.')
