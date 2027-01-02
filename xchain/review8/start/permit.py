"""Private, non-transferable startup receipt. Defense in depth, not consensus."""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from ...round3.field.common import MiningPaused, check, light, private_folder
from ...round5 import clock

RESTART = '请使用本次统一启动的节点和日志目录，禁止直接启动节点'


def directory(path):
    private_folder(path)
    check(path.resolve(strict=True) == path and stat.S_IMODE(path.stat().st_mode) == 0o700,
          '请使用专用账号的真实目录，权限 0700')


def private_read(path, *, pid_lock=False, refreshing=False):
    directory(path.parent)
    with os.fdopen(os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK), 'rb') as handle:
        info = os.fstat(handle.fileno())
        check(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
              and info.st_uid == os.getuid() and info.st_nlink == 1 and info.st_size < 4096,
              '启动记录权限或大小异常')
        if pid_lock:
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise ValueError(RESTART)
        data = handle.read(4096)
        if refreshing and (not data or len(data) != info.st_size):
            raise MeasurementPending('新对时记录尚未写完，暂停出块')
        check(len(data) == info.st_size, '启动记录读取不完整')
        return data


def daemon(args):
    directory(args.data)
    network = args.data/light.CHAIN
    if network.exists() or network.is_symlink():
        directory(network)
    binary = args.data.parent/'bin'/'bitcoind'
    directory(binary.parent)
    info = binary.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
          and stat.S_IMODE(info.st_mode) in (0o500, 0o700) and os.access(binary, os.X_OK),
          '专用账号节点程序权限异常，请核实 0500 或 0700')
    return binary


def process_identity(pid, binary):
    # Never inspect or print argv, environment, RPC credentials or genesis proof.
    try:
        row = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'ppid=,uid=,lstart=,stat='],
                             capture_output=True, text=True, timeout=2, env={'LC_ALL': 'C'})
        ppid, uid, rest = row.stdout.strip().split(None, 2)
        birth, status = rest.rsplit(None, 1)
        check(row.returncode == 0 and int(uid) == os.getuid() and status[0] not in 'ZXT', RESTART)
        if sys.platform == 'darwin':
            import ctypes
            path = ctypes.create_string_buffer(4096)
            lib = ctypes.CDLL('/usr/lib/libproc.dylib')
            check(lib.proc_pidpath(pid, path, len(path)) > 0, RESTART)
            actual = Path(os.fsdecode(path.value))
        else:
            actual = Path(os.readlink(f'/proc/{pid}/exe'))
        check(actual == binary, RESTART)
        return dict(pid=pid, supervisor=int(ppid), birth=birth)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError(RESTART) from exc


def running(args, log):
    binary = daemon(args)
    info = binary.stat()
    raw = private_read(log/'node.pid', pid_lock=True)
    check(raw.strip().isdigit() and 1 < int(raw) < 2**31, RESTART)
    return dict(**process_identity(int(raw), binary), inode=info.st_ino, device=info.st_dev,
                changed_ns=info.st_ctime_ns)


class MeasurementPending(MiningPaused):
    """A new attempt invalidates the previous result even before a reply arrives."""


def current_clock(args, initial=None):
    """Follow completed measurements in this run, never fallback after a failed attempt."""
    folder = args.record.parent
    directory(folder)
    number = clock.latest(folder)
    if initial is not None:
        # A pending or expired measurement must not mask a changed startup record.
        origin = Path(initial['path'])
        check(folder == origin.parent and number >= initial['attempt']
              and sha256(private_read(origin)).hexdigest() == initial['digest'], '本次启动对时记录不一致')
    refreshing = initial is not None and number > initial['attempt']
    try:
        marker = json.loads(private_read(folder/f'.clock-attempt-{number:012d}', refreshing=refreshing))
        name = marker.get('record') if type(marker) is dict else None
        check(type(name) is str and Path(name).name == name and name not in ('', '..'), '对时记录无效')
        path = folder/name
        raw = private_read(path, refreshing=refreshing)
        record = json.loads(raw)
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        if not refreshing:
            raise
        raise MeasurementPending('新对时尚未完成，无法核对，暂停出块') from exc
    if initial is not None and not refreshing:
        check(path == origin and sha256(raw).hexdigest() == initial['digest'], '本次启动对时记录不一致')
    check(type(record) is dict and record.pop('attempt', None) == number, '请两机重新测量')
    clock.validate(record, args.role, args.pqlan, args.peer)
    try:
        clock.require_latest(path, number)
    except ValueError as exc:
        if initial is not None and clock.latest(folder) > number:
            raise MeasurementPending('复核期间已发起新对时，暂停出块') from exc
        raise
    if initial is None:
        check(path == args.record, '请使用最新对时记录')
    return dict(path=str(path), attempt=number, digest=sha256(raw).hexdigest())


def reason(exc):
    """Only fixed strings may be logged."""
    message = str(exc) if isinstance(exc, ValueError) else ''
    if isinstance(exc, MeasurementPending):
        return '新对时尚未完成'
    if isinstance(exc, MiningPaused) and '设备' in message:
        return '暂时无法核对对端设备'
    for key, summary in [('24 小时', '首块超过 24 小时'), ('设备', '登记设备变化或无法核对'),
                         ('2 秒', '对时超差'), ('30 分钟', '对时过期'), ('对时', '对时核对失败'),
                         ('创世', '创世身份或时间不符'), ('权限', '权限异常'),
                         ('凭据', '凭据变化'), ('统一启动', '非本次启动或进程变化')]:
        if key in message:
            return summary
    return '本机节点或启动条件核对失败'
