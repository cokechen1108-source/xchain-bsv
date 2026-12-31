"""Copy one encrypted browser export. Never unlock, overwrite or unlink anything."""
import argparse
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

MAX = 384 * 1024 * 1024


def validate(rows):
    if len(dict(rows)) != len(rows):
        raise ValueError('重复字段')
    return dict(rows)


def check_archive(raw):
    data = json.loads(raw, object_pairs_hook=validate)
    if not (type(data) is dict and set(data) ==
            {'network', 'version', 'salt', 'seed', 'count', 'proof', 'records'} and
            data['network'] in ('xchain-pq-fast-v4', 'xchain-pq-v4') and
            type(data['version']) is int and data['version'] == 3 and
            re.fullmatch('[a-f0-9]{32}', data['salt']) and
            type(data['count']) is int and type(data['records']) is list and
            len(data['records']) == data['count'] <= 100000):
        raise ValueError('仅支持第 3 版加密备份')
    for field in [data['seed'], data['proof'], *data['records']]:
        if not (type(field) is str and len(field) <= 256 * 1024):
            raise ValueError('备份内容无效')
        packed = base64.b64decode(field, validate=True)
        if len(packed) <= 28 or base64.b64encode(packed).decode('ascii') != field:
            raise ValueError('密文格式无效')


def copy(source, dest):
    # No directory supplied by an untrusted archive, no following a final symlink.
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), 'rb') as src:
        before = os.fstat(src.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX:
            raise ValueError('请选择加密备份普通文件')
        raw = src.read(before.st_size + 1)
        if len(raw) != before.st_size or before.st_mtime_ns != os.fstat(src.fileno()).st_mtime_ns:
            raise ValueError('备份文件已改变')
    check_archive(raw)
    expected = sha256(raw).hexdigest()
    folder = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(source.name, flags, 0o600, dir_fd=folder), 'wb') as target:
            target.write(raw)
            target.flush()
            os.fsync(target.fileno())
            created = os.fstat(target.fileno())
        with os.fdopen(os.open(source.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                               dir_fd=folder), 'rb') as check:
            if not os.path.samestat(created, os.fstat(check.fileno())):
                raise ValueError('副本已改变')
            digest = sha256()
            for block in iter(lambda: check.read(1024 * 1024), b''):
                digest.update(block)
            if digest.hexdigest() != expected:
                raise ValueError('副本与原件不一致')
    finally:
        os.close(folder)
    return expected


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='只复制浏览器第 3 版加密备份，不会解密、覆盖或删除')
    parser.add_argument('source', type=Path)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    try:
        result = copy(args.source, args.directory)
    except FileExistsError:
        raise SystemExit('目标文件已存在，未覆盖。')
    except FileNotFoundError:
        raise SystemExit('找不到原件或目标目录。')
    except (ValueError, OSError, TypeError, RecursionError):
        raise SystemExit('副本未核实。请保留原件，检查加密备份格式和目标目录。')
    print('加密副本与原件指纹一致。SHA-256', result)
    print('仅核对复制结果，仍须独立核对最新回执和恢复能力。确认无误后可自行删除下载目录里的原件。')
