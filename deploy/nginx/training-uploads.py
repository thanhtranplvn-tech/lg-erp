import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


SITE = re.compile(r'^\s*server_name\s+erp\.lifegiftvietnam\.com\s*;', re.MULTILINE)
SERVER = re.compile(r'^[ \t]*server[ \t]*\{', re.MULTILINE)
RECORDS = re.compile(r'^([ \t]*)location (?:\^~ )?/records/ \{[^{}]*proxy_pass http://127\.0\.0\.1:8000;', re.MULTILINE)
TRAINING = re.compile(r'^([ \t]*location \^~ /records/training/ \{[^{}]*\})', re.MULTILINE)


def apply_limit(original, block):
    records = list(RECORDS.finditer(original))
    if len(records) != 1:
        raise ValueError('Cần xác định đúng khối /records/ của site ERP trong cấu hình Nginx.')
    position = records[0].end()
    servers = [match.start() for match in SERVER.finditer(original)]
    start = max((server for server in servers if server < position), default=0)
    end = min((server for server in servers if server > position), default=len(original))
    if not SITE.search(original[start:position]):
        raise ValueError('Khối /records/ phải nằm trong site erp.lifegiftvietnam.com.')
    if block.strip() in original[start:end]:
        return original
    if re.search(r'^[ \t]*location\s+[^\n{]*?/records/training', original[start:end], re.MULTILINE):
        raise ValueError('Site đã có quy tắc riêng cho Lịch đào tạo. Hãy đối chiếu với cấu hình trong bản phát hành.')
    return original[:position] + '\n\n' + block + original[position:]


def replace_config(path, text):
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.lg-training-') as temporary:
        updated = Path(temporary) / path.name
        updated.write_text(text, encoding='utf-8')
        shutil.copystat(path, updated)
        original = path.stat()
        os.chown(updated, original.st_uid, original.st_gid)
        os.replace(updated, path)


def main():
    template = Path(__file__).with_name('life-gift-erp.conf').read_text(encoding='utf-8')
    block = TRAINING.search(template)[1]
    active = subprocess.check_output(['nginx', '-T'], text=True, encoding='utf-8')
    candidates = set()
    for name in re.findall(r'^# configuration file (/etc/nginx/[^\n]+):\s*$', active, re.MULTILINE):
        path = Path(name).resolve()
        if path.is_relative_to('/etc/nginx') and path.is_file():
            original = path.read_text(encoding='utf-8')
            if SITE.search(original) and RECORDS.search(original):
                candidates.add(path)
    if len(candidates) != 1:
        raise ValueError('Chưa xác định được một tệp cấu hình Nginx đang dùng cho site ERP.')
    path = candidates.pop()
    original = path.read_text(encoding='utf-8')
    updated = apply_limit(original, block)
    if updated == original:
        subprocess.run(['systemctl', 'reload', 'nginx'], check=True)
        print('Nginx đã có giới hạn tải tệp của Lịch đào tạo.')
        return
    replace_config(path, updated)
    try:
        subprocess.run(['nginx', '-t'], check=True)
        subprocess.run(['systemctl', 'reload', 'nginx'], check=True)
    except (OSError, subprocess.CalledProcessError):
        replace_config(path, original)
        raise
    print('Đã áp dụng giới hạn 10 MB mỗi tệp cho Lịch đào tạo.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
