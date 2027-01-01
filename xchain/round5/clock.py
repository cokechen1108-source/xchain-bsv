"""One short A/B UTC comparison in a disconnected lab. Never sets a clock."""
import argparse
from datetime import datetime, timezone
import errno
import ipaddress
import json
import math
import os
import re
from pathlib import Path
import secrets
import socket
import struct
import time

from ..round6 import time_auth as auth
from ..m2.mining.stratum import interface
from ..round3.field.common import MiningPaused, check, private_folder, save

NS = 1_000_000_000
LIMIT = 2 * NS
PORT = 39661
TIMEOUT = 8
EXPIRY = 1800 * NS
UNTRUSTED = '对时结果不可信，请重新测量，暂勿启动节点'
TOO_FAR = '两机时钟相差超过 2 秒，请先对时再启动，不要改系统时间跳时、不要改证明'
SAMPLE = struct.Struct('!QQQQQ')


def hosts(lan, peer):
    try:
        local = interface(lan)
        other = ipaddress.IPv4Address(peer)
        check(not local.ip.is_loopback and str(other) == peer and other in local.network
              and other not in (local.ip, local.network.network_address, local.network.broadcast_address),
              '地址不符')
    except ValueError as exc:
        raise ValueError('只允许同一封闭私网的两个不同主机地址，前缀 /24 至 /30') from exc
    return str(local.ip), str(other)


def utc(ns):
    whole, fraction = divmod(ns, NS)
    date = datetime.fromtimestamp(whole, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    return f'{date}.{fraction:09d}Z'


def evaluate(a0, a1, b, elapsed, tick):
    """The B read occurs between the two A reads. No path symmetry assumption."""
    check(all(type(n) is int and 0 <= n < 2**63 for n in (a0,a1,b,elapsed,tick))
          and a0 <= a1 and elapsed <= TIMEOUT*NS, UNTRUSTED)
    mid = (a0+a1)//2
    wall = a1-a0
    # Round up to a whole nanosecond; charge clock resolution and differences
    # between wall and monotonic elapsed times against the same limit.
    bound = (max(wall, elapsed)+1)//2 + abs(wall-elapsed) + tick
    delta = b-mid
    if bound > LIMIT:
        raise MiningPaused(f'{UNTRUSTED}，误差界 {bound/NS:.9f} 秒超过 2 秒')
    if abs(delta)+bound > LIMIT:
        raise MiningPaused(f'{TOO_FAR}。B 减 A 为 {delta/NS:+.9f} 秒，误差界 {bound/NS:.9f} 秒')
    return dict(a_start_ns=a0, a_end_ns=a1, b_ns=b, elapsed_ns=elapsed, tick_ns=tick,
                a_mid_utc=utc(mid), b_utc=utc(b), b_minus_a_ns=delta, bound_ns=bound,
                threshold_ns=LIMIT)


def timeout(conn, end):
    remaining = end-time.monotonic()
    check(remaining > 0, '对时超过 8 秒，已停止')
    conn.settimeout(remaining)


def receive(conn, size, end):
    buf = bytearray()
    while len(buf)<size:
        timeout(conn, end)
        part = conn.recv(size-len(buf))
        check(part, '对端未完成对时，已停止')
        buf.extend(part)
    return bytes(buf)


def resolution():
    return max(1, math.ceil(time.get_clock_info('time').resolution * NS))


def client(local, peer, port, end, key):
    with socket.socket() as conn:
        conn.bind((local,0))
        timeout(conn,end)
        conn.connect((peer,port))
        ctx = auth.context(local,peer,port)
        challenge = secrets.token_bytes(32)
        question = auth.frame(key,b'1',ctx,challenge)
        start = time.monotonic_ns()
        a0 = time.time_ns()
        conn.sendall(question)
        packet = receive(conn,48+auth.TAG_SIZE,end)
        a1 = time.time_ns()
        elapsed = time.monotonic_ns()-start
        ctx += challenge
        reply = auth.verify(key,b'2',ctx,packet)
        ctx += reply
        b,tick = struct.unpack('!QQ',reply[32:])
        check(0<tick<2**63, UNTRUSTED)
        raw = (a0,a1,b,elapsed,tick+resolution())
        sample = SAMPLE.pack(*raw)
        timeout(conn,end)
        conn.sendall(auth.frame(key,b'3',ctx,sample))
        result = evaluate(*raw)
        receipt = receive(conn,2+auth.TAG_SIZE,end)
        check(auth.verify(key,b'4',ctx+sample,receipt)==b'OK','B 机未确认对时')
        return result


def confirm_closed(local, port):
    # Check that the actual listening endpoint refuses new connections.
    with socket.socket() as probe:
        probe.bind((local,0))
        probe.settimeout(0.4)
        check(probe.connect_ex((local, port)) == errno.ECONNREFUSED,
              '未确认对时端口关闭，停止起链')


def server(local, peer, port, end, key, ready=None):
    with socket.socket() as listener:
        # A previous one-shot exchange may still be in TIME_WAIT.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((local,port))
        listener.listen(1)
        port = listener.getsockname()[1]
        if ready is not None:
            ready(port)
        try:
            timeout(listener,end)
            conn, address = listener.accept()
        except (OSError, ValueError):
            listener.close()
            confirm_closed(local,port)
            raise
    # The listening socket closes on the first connection or on timeout.
    with conn:
        confirm_closed(local,port)
        check(address[0]==peer, '对时来源不是指定的 A 机')
        ctx = auth.context(peer,local,port)
        question = receive(conn,32+auth.TAG_SIZE,end)
        ctx += auth.verify(key,b'1',ctx,question)
        tick = resolution()
        b = time.time_ns()
        reply = secrets.token_bytes(32)+struct.pack('!QQ',b,tick)
        timeout(conn,end)
        conn.sendall(auth.frame(key,b'2',ctx,reply))
        ctx += reply
        packet = receive(conn,SAMPLE.size+auth.TAG_SIZE,end)
        sample = auth.verify(key,b'3',ctx,packet)
        raw = SAMPLE.unpack(sample)
        check(raw[2] == b and raw[4] >= tick, '对时读数不一致')
        result = evaluate(*raw)
        timeout(conn,end)
        conn.sendall(auth.frame(key,b'4',ctx+sample,b'OK'))
        return result


def validate(record, role, lan, peer):
    hosts(lan,peer)
    check(type(record) is dict and record.get('role')==role and record.get('pqlan')==lan
          and record.get('peer')==peer and record.get('port')==PORT,
          '对时记录与本机或指定对端不一致')
    raw = [record.get(k) for k in ('a_start_ns','a_end_ns','b_ns','elapsed_ns','tick_ns')]
    result = evaluate(*raw)
    check(record == dict(**result,role=role,pqlan=lan,peer=peer,port=PORT,auth=auth.METHOD) and raw[4]>0,
          '对时记录内容不一致')
    age = time.time_ns() - (result['a_end_ns'] if role=='A' else result['b_ns'])
    if not 0 <= age < EXPIRY:
        raise MiningPaused('对时记录在未来或已满 30 分钟，请两机重新测量')
    return result


def latest(folder):
    return max([int(p.name[-12:]) for p in folder.glob('.clock-attempt-*')
                if re.fullmatch(r'\.clock-attempt-[0-9]{12}',p.name)], default=0)


def attempt(path, action):
    # Log the attempt before checking the clock. Even if the peer never
    # connects, no older success in this run directory can be reused.
    folder = path.parent
    number = latest(folder)
    if action=='measure':
        number += 1
        check(number < 10**12,'对时记录已满')
        save(folder/f'.clock-attempt-{number:012d}',dict(record=path.name))
    return number


def require_latest(path, number):
    marker = path.parent/f'.clock-attempt-{number:012d}'
    check(0<number==latest(path.parent) and marker.is_file() and not marker.is_symlink()
          and marker.stat().st_uid==os.getuid() and not marker.stat().st_mode & 0o077
          and marker.stat().st_size < 4096
          and json.loads(marker.read_text())==dict(record=path.name),
          '这不是本次对时记录，请两机重新测量')


def run(args):
    path = args.record
    private_folder(path.parent)
    number = attempt(path,args.action)
    local,peer = hosts(args.pqlan,args.peer)
    if args.action == 'check':
        check(path.is_file() and not path.is_symlink() and path.stat().st_size < 4096
              and path.stat().st_uid==os.getuid() and not path.stat().st_mode & 0o077,
              '请使用本人保存的有效对时记录，文件权限 0600')
        record = json.loads(path.read_text())
        check(type(record) is dict and record.pop('attempt',None)==number,
              '已有更新的对时尝试，请两机重新测量')
    else:
        check(not path.exists() and not path.is_symlink(), '请为本次对时指定一个新记录文件')
        exchange = server if args.role=='B' else client
        key = auth.prompt()  # No port is opened until the interactive prompt returns.
        try:
            result = exchange(local,peer,PORT,time.monotonic()+TIMEOUT,key)
        finally:
            key[:] = bytes(len(key))
        record = dict(**result,role=args.role,pqlan=args.pqlan,peer=peer,port=PORT,auth=auth.METHOD)
    result = validate(record,args.role,args.pqlan,peer)
    require_latest(path,number)
    if args.role=='B':
        confirm_closed(local,PORT)
    if args.action=='measure':
        save(path,dict(**record,attempt=number))
    if args.role=='B':
        print('B 机对时端口 39661 已确认关闭')
    print('对时通过，已验证临时报文认证，A UTC',result['a_mid_utc'],'B UTC',result['b_utc'],
          f" B 减 A {result['b_minus_a_ns']/NS:+.9f} 秒，误差界 {result['bound_ns']/NS:.9f} 秒，阈值 2 秒")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('measure','check'))
    parser.add_argument('--role',choices=('A','B'),required=True)
    parser.add_argument('--pqlan',required=True)
    parser.add_argument('--peer',required=True)
    parser.add_argument('--record',type=Path,required=True)
    args = parser.parse_args()
    try:
        run(args)
    except (TimeoutError,socket.timeout):
        parser.exit(1,'对时超时，停止起链。请两机重新测量。\n')
    except (ValueError,OSError) as exc:
        parser.exit(1,f'对时失败，停止起链。{exc}\n')


if __name__=='__main__':
    main()
