import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


SITE = re.compile(r'^\s*server_name\s+erp\.lifegiftvietnam\.com\s*;', re.MULTILINE)
SERVER = re.compile(r'^[ \t]*server[ \t]*\{', re.MULTILINE)
RECORDS = re.compile(r'^([ \t]*)location (?:\^~ )?/records/ \{[^{}]*proxy_pass http://127\.0\.0\.1:8000;', re.MULTILINE)
BODY_SIZE = re.compile(r'(^[ \t]*client_max_body_size\s+)[^;\n]+;', re.MULTILINE)
LIMITS = {'/records/': '51m', '/quotations/': '51m', '/account/avatar': '11m', '/records/training/': '51m'}


def apply_limits(original):
    records = list(RECORDS.finditer(original))
    if len(records) != 1:
        raise ValueError('Cần xác định đúng khối /records/ của site ERP trong cấu hình Nginx.')
    position = records[0].end()
    servers = [match.start() for match in SERVER.finditer(original)]
    start = max((server for server in servers if server < position), default=0)
    end = min((server for server in servers if server > position), default=len(original))
    if not SITE.search(original[start:position]):
        raise ValueError('Khối /records/ phải nằm trong site erp.lifegiftvietnam.com.')
    config = original[start:end]
    for location, size in LIMITS.items():
        anchor = re.compile(r'^([ \t]*)location\s+(?:(?:\^~|=)\s+)?' + re.escape(location) + r'\s*\{', re.MULTILINE)
        anchors = list(anchor.finditer(config))
        if not anchors and location == '/records/training/':
            continue
        if len(anchors) != 1:
            raise ValueError(f'Cần xác định đúng khối {location} trong site ERP.')
        opening = anchors[0].end()
        next_brace = re.search(r'[{}]', config[opening:])
        if not next_brace:
            raise ValueError(f'Không tìm thấy cuối khối {location} trong site ERP.')
        closing = opening + next_brace.start()
        directives = config[opening:closing]
        updated, count = BODY_SIZE.subn(lambda match: f'{match[1]}{size};', directives)
        if count > 1:
            raise ValueError(f'Có nhiều giới hạn tải tệp trong khối {location}.')
        if count == 0:
            updated = f'\n{anchors[0][1]}    client_max_body_size {size};' + directives
        config = config[:opening] + updated + config[closing:]
    return original[:start] + config + original[end:]


def replace_config(path, text):
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.lg-uploads-') as temporary:
        updated = Path(temporary) / path.name
        updated.write_text(text, encoding='utf-8')
        shutil.copystat(path, updated)
        original = path.stat()
        os.chown(updated, original.st_uid, original.st_gid)
        os.replace(updated, path)


def main():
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
    updated = apply_limits(original)
    if updated == original:
        subprocess.run(['systemctl', 'reload', 'nginx'], check=True)
        print('Nginx đã có giới hạn tải tệp của ERP.')
        return
    replace_config(path, updated)
    try:
        subprocess.run(['nginx', '-t'], check=True)
        subprocess.run(['systemctl', 'reload', 'nginx'], check=True)
    except (OSError, subprocess.CalledProcessError):
        replace_config(path, original)
        raise
    print('Đã áp dụng cấu hình Nginx cho giới hạn 10 MB mỗi tệp trên ERP.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
