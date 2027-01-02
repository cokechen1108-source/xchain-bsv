"""Field startup and offline identity exchange. No remote RPC or consensus code."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import time

from ..round5 import identity
from ..round6.time_wait import completed
from ..round3.field.common import check, guard, light, local_args, local_node, private_folder, save

FIRST_BLOCK_WINDOW = 86400
SNAPSHOT_TTL = 1800


def check_time(stamp, height, *, sync_only=False):
    """Use the local UTC clock. This policy only gates operations, never block validity."""
    check(type(stamp) is int and 0 <= stamp <= 0xffffffff and
          type(height) is int and height >= 0, '创世时间或当前高度无效')
    age = int(time.time()) - stamp
    check(age >= 0, f'创世时间在未来，超前 {-age} 秒。请等时钟自然追上，不要改系统时间或证明内容')
    check(sync_only or height > 0 or age < FIRST_BLOCK_WINDOW,
          f'创世已过 {age} 秒，满 24 小时仍无第 1 块。请停止起链并核实，禁止启动矿池')
    return age


def read_proof(path):
    from ..round3.genesis import verify
    guard()
    check(path.is_file() and not path.is_symlink() and path.stat().st_size in (96, 97),
          '请使用原始创世证明文件')
    raw = path.read_bytes()
    check(re.fullmatch(rb'[0-9a-f]{96}\n?',raw), '创世证明格式不对')
    seal = raw[:96].decode('ascii')
    actual = verify(seal)
    check(actual == light.GENESIS,
          f'创世指纹不一致，本机证明 {actual}，独立预期 {light.GENESIS}，停止启动')
    return int(seal[:8],16), sha256(raw).hexdigest()


def preflight(data, seal, *, sync_only=False):
    private_folder(data)
    stamp, digest = read_proof(seal)
    # Never guess that a data directory proves a first block. A restarted node's
    # height is not known until local RPC is ready. The pool always checks it.
    if sync_only:
        check(not any(data.iterdir()), '加入已有链必须使用空白数据目录')
        check_time(stamp, 0, sync_only=True)
        print('加入已有链，仅允许核对与同步，不签发矿池就绪凭据。')
    elif (data/light.CHAIN).is_dir() and int(time.time()) - stamp >= FIRST_BLOCK_WINDOW:
        print('创世已满 24 小时。仅允许启动原节点核对高度，未出第 1 块时禁止启动矿池。')
    else:
        check_time(stamp, 0)
    print('独立预期与创世证明一致', light.GENESIS, '文件 SHA-256', digest)


def live_identity(rpc, *, sync_only=False):
    guard()
    actual = rpc('getblockhash', 0)
    check(actual == light.GENESIS,
          f'节点创世指纹 {actual} 与独立预期 {light.GENESIS} 不同，停止')
    header = rpc('getblockheader', actual)
    check(header['height'] == 0 and header['hash'] == actual and
          header['bits'] == f'{light.BITS:08x}', '节点创世头与预期不符')
    height = rpc('getblockcount')
    check_time(header['time'], height, sync_only=sync_only)
    return dict(network=light.CHAIN, genesis=actual, stamp=header['time'], height=height)


def snapshot(rpc, seal, role, out):
    stamp, digest = read_proof(seal)
    row = live_identity(rpc)
    check(row['stamp'] == stamp and rpc('getconnectioncount') >= 1,
          '本机时间不符或尚未连上另一节点，停止导出')
    record = identity.attach(dict(role=role, **row, seal_sha256=digest, observed=int(time.time())))
    save(out, record)
    completed()
    print(role, '节点创世指纹', row['genesis'], '文件 SHA-256', digest)
    print(role, '记录 SHA-256', record['record_sha256'])
    return record['record_sha256']


def read_snapshot(path, role):
    data = identity.verified(path,role)
    check(data['role']==role and data['network']==light.CHAIN,
          f"{role} 机身份记录格式或网络有误，预期 {role}/{light.CHAIN}，"
          f"实际 {data['role']!r}/{data['network']!r}")
    identity.fingerprint(data['genesis'],role+' 机创世指纹')
    identity.fingerprint(data['seal_sha256'],role+' 机证明文件指纹')
    now = int(time.time())
    check(type(data['observed']) is int and 0 <= now-data['observed'] < SNAPSHOT_TTL,
          f"{role} 机身份记录时间在未来或已满 30 分钟，导出 {data['observed']!r}，"
          f"本机当前 {now}，请重新核对并导出")
    return data


def compare(a, b, local, expected):
    """Never treat an exchanged file as independent evidence of network consensus."""
    guard()
    left, right = read_snapshot(a,'A'), read_snapshot(b,'B')
    check(left['genesis'] == right['genesis'] == light.GENESIS == local['genesis'],
          f"创世指纹不一致，A {left['genesis']}，B {right['genesis']}，"
          f"本机 {local['genesis']}，独立预期 {light.GENESIS}。停止联调，不得启动矿池")
    check(left['seal_sha256'] == right['seal_sha256'],
          f"证明文件指纹不同，A {left['seal_sha256']}，B {right['seal_sha256']}。停止联调")
    check(left['stamp'] == right['stamp'] == local['stamp'],
          f"创世时间不一致，A {left['stamp']!r}，B {right['stamp']!r}，本机 {local['stamp']}，停止联调")
    for row in (left,right):
        # Judge each snapshot at export. The live node may already have mined
        # block 1 since then. Its current height gates the pool independently.
        check(type(row['stamp']) is int and type(row['height']) is int and
              row['height'] >= 0 and row['observed'] >= row['stamp'] and
              (row['height'] > 0 or row['observed']-row['stamp'] < FIRST_BLOCK_WINDOW),
              '身份记录的创世时间或高度不合规，停止联调')
    final = identity.verify_pair(expected, left['record_sha256'], right['record_sha256'],
                                 left['seal_sha256'], light.GENESIS)
    print('A、B、本机节点和独立预期创世指纹一致', light.GENESIS,
          '两份证明文件 SHA-256 一致', left['seal_sha256'], '两人最终指纹核对通过', final)


def pair_args(parser):
    parser.add_argument('--identity-a', type=Path, required=True)
    parser.add_argument('--identity-b', type=Path, required=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    pre = commands.add_parser('preflight')
    pre.add_argument('--data', type=Path, required=True)
    pre.add_argument('--seal', type=Path, required=True)
    pre.add_argument('--join-existing', action='store_true', help='仅预检加入已有链的同步入口')
    snap = commands.add_parser('snapshot')
    local_args(snap)
    snap.add_argument('--seal', type=Path, required=True)
    snap.add_argument('--role', choices=('A','B'), required=True)
    snap.add_argument('--out', type=Path, required=True)
    pair = commands.add_parser('compare')
    local_args(pair)
    pair_args(pair)
    args = parser.parse_args()
    if args.action == 'preflight':
        preflight(args.data,args.seal,sync_only=args.join_existing)
    elif args.action == 'snapshot':
        snapshot(local_node(args),args.seal,args.role,args.out)
    else:
        expected = identity.prompt_pair()
        compare(args.identity_a,args.identity_b,live_identity(local_node(args)),expected)


if __name__ == '__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise SystemExit(f'现场校验未通过，停止联调。{exc}') from None
