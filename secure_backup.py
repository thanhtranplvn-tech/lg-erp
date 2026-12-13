"""Encrypted, verifiable SQLite snapshots. Run outside the ERP web process."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import tempfile
import time


DATABASE = Path('/opt/life-gift-erp/shared/life-gift.sqlite3')
ARCHIVES = Path('/var/backups/life-gift-erp')
KEY = Path('/etc/life-gift-erp/backup.key')
MAGIC = b'LGSQLITE\x01'
NONCE = 12
TAG = 16
CHUNK = 1024 * 1024
PATTERN = re.compile(r'life-gift-\d{8}T\d{6}Z-[0-9a-f]{16}\.lgenc')


def private_file(path):
    return os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600), 'wb')


def sync_dir(path):
    if os.name == 'posix':
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish(temp, final):
    # Both are on the same volume. link() fails atomically if final already exists.
    if os.name == 'nt':
        os.rename(temp, final)  # On Windows rename refuses an existing destination.
    else:
        os.link(temp, final)
    sync_dir(final.parent)


def load_key(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size != 32:
        raise ValueError('Khóa sao lưu không hợp lệ.')
    if os.name == 'posix' and (info.st_mode & 0o077 or info.st_uid != os.geteuid()):
        raise PermissionError('Kiểm tra chủ sở hữu và quyền 0600 của khóa.')
    return path.read_bytes()


def init_key(path, folder):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = folder / '.key-id'
    if not path.exists():
        if marker.exists() or any(folder.glob('*.lgenc')):
            raise ValueError('Đã có bản sao. Hãy khôi phục khóa cũ trước.')
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            pending = Path(tmp) / 'new'
            with private_file(pending) as stream:
                stream.write(secrets.token_bytes(32))
                stream.flush()
                os.fsync(stream.fileno())
            publish(pending, path)
    key = load_key(path)
    if not marker.exists():
        if any(folder.glob('*.lgenc')):
            raise ValueError('Thiếu dấu nhận diện khóa của kho sao lưu.')
        with private_file(marker) as stream:
            stream.write(sha256(key).digest())
            stream.flush()
            os.fsync(stream.fileno())
        sync_dir(folder)
    check_key(key, folder)


def check_key(key, folder):
    if (folder / '.key-id').read_bytes() != sha256(key).digest():
        raise ValueError('Khóa không khớp với kho sao lưu. Dừng để bảo toàn bản cũ.')


def validate(db):
    if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
        raise ValueError('Kiểm tra toàn vẹn SQLite thất bại.')
    db.execute('SELECT username FROM users LIMIT 1')
    if db.execute('SELECT 1 FROM sessions LIMIT 1').fetchone():
        raise ValueError('Bản sao còn phiên đăng nhập.')


def snapshot(source, path):
    deadline = time.monotonic() + 1800

    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError('Quá thời gian sao chép SQLite.')

    with private_file(path):
        pass
    with closing(sqlite3.connect(source.absolute().as_uri() + '?mode=ro', uri=True)) as live, \
            closing(sqlite3.connect(path)) as copy:
        live.backup(copy, pages=256, progress=progress)
        copy.execute('PRAGMA trusted_schema=OFF')
        copy.execute('PRAGMA journal_mode=DELETE')
        copy.execute('PRAGMA secure_delete=ON')
        with copy:
            copy.execute('DELETE FROM sessions')
        validate(copy)


def crypt(source, output, key, *, decrypt):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    if len(key) != 32:
        raise ValueError('Cần khóa 256 bit.')
    digest = sha256()
    with source.open('rb') as src, private_file(output) as dst:
        remaining = os.fstat(src.fileno()).st_size
        if decrypt:
            remaining -= len(MAGIC) + NONCE + TAG
            if remaining <= 0 or src.read(len(MAGIC)) != MAGIC:
                raise ValueError('Định dạng bản sao không hợp lệ.')
            nonce = src.read(NONCE)
            src.seek(-TAG, os.SEEK_END)
            transform = Cipher(algorithms.AES(key), modes.GCM(nonce, src.read(TAG))).decryptor()
            src.seek(len(MAGIC) + NONCE)
        else:
            nonce = secrets.token_bytes(NONCE)
            transform = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
            dst.write(MAGIC + nonce)
        transform.authenticate_additional_data(MAGIC + nonce)
        while remaining:
            block = src.read(min(CHUNK, remaining))
            if not block:
                raise ValueError('Bản sao bị thiếu dữ liệu.')
            remaining -= len(block)
            result = transform.update(block)
            digest.update(result if decrypt else block)
            dst.write(result)
        # The caller must not open the plaintext until GCM authentication succeeds.
        dst.write(transform.finalize())
        if not decrypt:
            dst.write(transform.tag)
        dst.flush()
        os.fsync(dst.fileno())
    return digest.digest()


def verify(archive, scratch, key):
    digest = crypt(archive, scratch, key, decrypt=True)
    with closing(sqlite3.connect(scratch.absolute().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        validate(db)
    return digest


def restore(archive, target, key):
    if any(Path(str(target) + suffix).exists() for suffix in ('', '-wal', '-shm', '-journal')):
        raise FileExistsError('Hãy chọn tên mới để phục hồi.')
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        scratch = Path(tmp) / 'restore.sqlite3'
        verify(archive, scratch, key)
        publish(scratch, target)


def backup(source, folder, key, *, scratch_dir=None):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not source.is_file() or source.is_symlink() or not source.stat().st_size:
        raise ValueError('Không tìm thấy dữ liệu ERP hợp lệ.')
    scratch = Path(scratch_dir or folder)
    size = source.stat().st_size
    # One temporary SQLite database plus the encrypted archive. Allow for growth and journals.
    reserve = max(256 * 1024**2, size // 4)
    needed = size * (2 if scratch.stat().st_dev == folder.stat().st_dev else 1)
    if shutil.disk_usage(folder).free < needed + reserve or shutil.disk_usage(scratch).free < size + reserve:
        raise OSError('Không đủ dung lượng trống để sao lưu và khôi phục thử.')
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    final = folder / f'life-gift-{timestamp}-{secrets.token_hex(8)}.lgenc'
    with tempfile.TemporaryDirectory(dir=scratch) as work, \
            tempfile.TemporaryDirectory(dir=folder) as stage:
        plain = Path(work) / 'copy.sqlite3'
        pending = Path(stage) / 'archive'
        snapshot(source, plain)
        original = crypt(plain, pending, key, decrypt=False)
        plain.unlink()
        if verify(pending, plain, key) != original:
            raise ValueError('Dữ liệu sau phục hồi không khớp.')
        publish(pending, final)
    return final


def rotate(folder, latest):
    # Keep at least seven copies and never prune anything younger than seven days.
    archives = sorted((p for p in folder.iterdir() if PATTERN.fullmatch(p.name)
                       and not p.is_symlink() and p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    cutoff = time.time() - 7 * 86400
    for path in archives[7:]:
        if path != latest and path.stat().st_mtime < cutoff:
            path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--key', type=Path, default=KEY)
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('init')
    commands.add_parser('run')
    for action in ('restore', 'verify'):
        command = commands.add_parser(action)
        command.add_argument('archive', type=Path)
        if action == 'restore':
            command.add_argument('target', type=Path)
    args = parser.parse_args()
    if args.action == 'init':
        init_key(args.key, ARCHIVES)
        print('Đã kiểm tra khóa. Hãy giữ bản dự phòng khóa ở nơi riêng.')
        return
    key = load_key(args.key)
    if args.action == 'run':
        check_key(key, ARCHIVES)
        result = backup(DATABASE, ARCHIVES, key, scratch_dir='/var/tmp')
        rotate(ARCHIVES, result)
        print(f'Đã sao lưu mã hóa và khôi phục thử thành công · {result.name}')
    elif args.action == 'restore':
        restore(args.archive, args.target, key)
        print('Đã khôi phục vào tệp mới. Phiên đăng nhập cũ đã được loại bỏ.')
    else:
        with tempfile.TemporaryDirectory() as tmp:
            verify(args.archive, Path(tmp) / 'verify.sqlite3', key)
        print('Đã xác thực và khôi phục thử thành công.')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        raise SystemExit(f'Không hoàn tất · {type(exc).__name__} · {exc}') from None
