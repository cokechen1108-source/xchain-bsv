"""Independent, per-OS-user signing checkpoints for the closed field wallet."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import time

from ..round3.field.common import check, light, private_folder, save

OLD = '恢复或签字已停止，备份早于本机记录或历史不一致。请核对最新完整备份，不得删除本机记录。'
UNKNOWN = '本机无法证明备份最新，仅可只读核对。核实独立留存的最新签字序号和指纹后再执行 confirm-latest。'
PENDING = '本机有未完成的签字预约，禁止恢复和签字。请保留原件并人工核账。'


def registry():
    # Not under the vault or export path. Restoring a new folder cannot reset it.
    return Path.home()/'.xchain-field-checkpoints'


def checkpoint(state, n=None):
    records = state['records']
    if n is None:
        n = len(records)
    check(type(n) is int and 0 <= n <= len(records), OLD)
    digest = sha256(b'xchain/field-history/v1\0')
    # Dict order is the append order of the authenticated encrypted payload.
    for index, (source, row) in enumerate(records.items()):
        if index == n:
            break
        digest.update(bytes.fromhex(source))
        digest.update(bytes.fromhex(row['signed']['txid']))
    return n, digest.hexdigest()


@contextmanager
def locked_history(owner, state):
    root = registry()
    root.mkdir(mode=0o700, exist_ok=True)
    private_folder(root)
    ident = sha256(f'{light.CHAIN}/{light.GENESIS}/{owner.public_key}'.encode()).hexdigest()
    path = root/(ident+'.json')
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Serialize across all vault copies, including two concurrent restores.
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = None
        check(not path.is_symlink(), OLD)
        if path.exists():
            stat = path.stat()
            check(path.is_file() and stat.st_uid == os.getuid()
                  and not stat.st_mode & 0o077 and stat.st_size <= 4096, OLD)
            current = json.loads(path.read_text())
            check(type(current) is dict and current.get('identity') == ident and
                  current.get('status') in ('pending','active','readonly') and
                  type(current.get('count')) is int and
                  re.fullmatch('[0-9a-f]{64}', current.get('head','')), OLD)
            check(current['status'] != 'pending', PENDING)
            check(checkpoint(state,current['count'])[1] == current['head'], OLD)

        def write(status, confirmed=None):
            nonlocal current
            count, head = checkpoint(state)
            if current:
                check(count >= current['count'], OLD)
            record = dict(identity=ident, count=count, head=head, status=status,
                          confirmation=confirmed or (current or {}).get('confirmation'))
            temporary = root/('pending-' + secrets.token_hex(16))
            save(temporary, record)
            os.replace(temporary,path)
            os.fsync(fd)
            current = record

        confirmed = bool(current and current['status']=='active' and
                         current['count']==len(state['records']))
        # A zero-history import is read-only even on the original machine.
        yield confirmed and not state.get('unverifiedInitial'), write
    finally:
        os.close(fd)


def receipt(state):
    if state['records']:
        return checkpoint(state)
    # The legacy empty prefix must stay stable for existing local histories.
    # A portable zero-history receipt, however, must distinguish two wallets.
    data = ['initial-v1', light.CHAIN, light.GENESIS, state['seed']]
    return 0, sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def confirm(state, write, *, read=None):
    """Read independent operator values, not the values from this import."""
    count, head = receipt(state)
    read = read or input
    check(read('从独立留存的最新导出回执输入签字序号 ') == str(count)
          and read('从该回执输入完整历史指纹 ') == head
          and read('已核实最新备份并停用其他副本，输入 LATEST 确认 ') == 'LATEST',
          '独立记录不符或未确认，保持只读。')
    write('active', dict(confirmed_utc=int(time.time()), count=count, head=head))
