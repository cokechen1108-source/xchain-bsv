"""Independent M1 startup checks. All endpoints and synthetic paths are local."""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import tempfile

from accept import BITS, CHAIN, GENESIS, HOST, check, double, node, ports, report


def guards(daemon, work):
    data = work / 'empty'
    data.mkdir(mode=0o700)
    home = work / 'home'
    home.mkdir(mode=0o700)
    other = work / 'other'
    other.mkdir(mode=0o700)
    # A harmless sentinel, not a real data directory.
    sentinel = other / 'occupied'
    sentinel.write_bytes(b'keep')
    link = work / 'link'
    link.symlink_to(data, target_is_directory=True)
    rpc, p2p, peer = ports(3)
    for option in ('-pqfast=1', '-pqlan=127.0.0.1/24'):
        result = subprocess.run([str(daemon), option], cwd=home, env={'HOME': str(home)},
                                capture_output=True, text=True, timeout=5)
        check(result.returncode == 1 and '-xchainpq=1 is required' in result.stderr,
              'missing PQ flag')
        report('missing-chain', option=option, rejected=True)
    cases = (
        ('chronicle-override', data, ['-pqfast=1','-chronicleactivationheight=15000'], 'Unsupported -xchainpq argument'),
        ('no-seal', data, [], 'requires a mined'),
        ('missing-expected', data, ['-pqgenesis='+'0'*96], '预期创世指纹'),
        ('bad-expected', data, ['-pqgenesis='+'0'*96, '-pqexpected='+'A'*64], '预期创世指纹'),
        ('bad-seal', data, ['-pqgenesis='+'0'*96, '-pqexpected='+'0'*64], 'Invalid PQ genesis'),
        ('no-closed-logging', data, ['-debug=bench'], 'requires -pqfast=1'),
        ('bench-closed', data, ['-pqbench8336=1'], 'requires loopback'),
        ('bench-lan', data, ['-pqbench8336=1','-pqfast=1',f'-port={p2p}','-pqlan=127.0.0.1/24'], 'requires loopback'),
        ('no-seal-override', data, ['-pqfast=1','-pqgenesis='+'0'*96], 'Regression genesis'),
        ('subnet-first', data, [f'-port={p2p}', '-pqlan=10.2.4.0/24'], '网段首地址'),
        ('subnet-last', data, [f'-port={p2p}', '-pqlan=10.2.4.255/24'], '广播地址'),
        ('narrow-first', data, [f'-port={p2p}', '-pqlan=192.168.0.12/30'], '网段首地址'),
        ('narrow-last', data, [f'-port={p2p}', '-pqlan=192.168.0.15/30'], '广播地址'),
        ('peer-reserved', data, [f'-port={p2p}', '-pqlan=192.168.0.13/30',
                                 f'-connect=192.168.0.15:{peer}'], '广播地址'),
        ('missing-dir', None, [], 'dedicated absolute'),
        ('occupied-dir', other, [], 'non-PQ data'),
        ('linked-dir', link, [], 'dedicated absolute'),
        ('network-mix', data, ['-regtest=1'], 'Unsupported'),
        ('magic-override', data, ['-magicbytes=01020304'], 'Unsupported'),
        ('rpc-override', data, ['-rpcbind=127.0.0.1'], 'Unsupported'),
        ('port-collision', data, [f'-port={rpc}'], 'distinct unprivileged'),
        ('peer-without-opt-in', data, [f'-connect={HOST}:{peer}'], 'PQ peer outside permitted subnet'),
        ('no-malformed-prefix', data, [f'-port={p2p}', '-pqlan=127.0.0.1/2a'], 'Use -pqlan'),
        ('no-wildcard', data, [f'-port={p2p}', '-pqlan=0.0.0.0/24'], 'Use -pqlan'),
        ('no-global', data, [f'-port={p2p}', '-pqlan=192.0.2.10/24'], 'Use -pqlan'),
        ('no-wide-cidr', data, [f'-port={p2p}', '-pqlan=10.8.0.1/8'], 'Use -pqlan'),
        ('no-fast-lan', data, [f'-port={p2p}', '-pqlan=127.0.0.1/24', '-pqfast=1'], 'Use -pqlan'),
        ('outside-cidr', data, [f'-port={p2p}', '-pqlan=127.0.0.1/24',
                                f'-connect=127.0.1.1:{peer}'], 'PQ peer outside permitted subnet'),
        # A second loopback address exercises exact address matching without external traffic.
        ('other-loopback', data, [f'-port={p2p}', f'-connect=127.0.0.2:{peer}'], 'PQ peer outside permitted subnet'),
    )
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'TMPDIR', 'LD_LIBRARY_PATH') if k in os.environ}
    env['HOME'] = str(home)
    for case, root, extra, reason in cases:
        args = [str(daemon), '-xchainpq=1', f'-rpcport={rpc}']
        if root:
            args.append(f'-datadir={root}')
        result = subprocess.run(args + extra, cwd=work, env=env, timeout=10, text=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE)
        check(result.returncode == 1 and 'PQ startup rejected:' in result.stderr and
              reason in result.stderr, (case, 'unexpected startup result', result.returncode))
        check(not any(home.iterdir()) and not any(data.iterdir()) and
              list(other.iterdir()) == [sentinel] and sentinel.read_bytes() == b'keep',
              (case, 'startup touched an unrelated data path'))
        report(case, rejected=True, reason=reason, untouched=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    daemon = args.daemon.resolve(strict=True)
    args.scratch.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='isolation-', dir=args.scratch)).resolve()
    guards(daemon, work)
    data = work / 'pq'
    with node(daemon, data) as rpc:
        net = rpc('getnetworkinfo')
        check(not net['networkactive'] and not net['connections'] and not rpc('getpeerinfo'),
              'P2P must default to off')
        check(list(data.iterdir()) == [data / CHAIN], 'wrong chain directory')
        header = bytes.fromhex(rpc('getblockheader', GENESIS, False))
        check(len(header) == 80 and double(header)[::-1].hex() == GENESIS and
              int.from_bytes(header[72:76], 'little') == BITS and
              int(GENESIS, 16) <= ((BITS & 0x007fffff) << (8 * ((BITS >> 24) - 3))),
              'genesis header, SHA-256d or work')
        report('default-isolation', chain=CHAIN, genesis=GENESIS, bytes=len(header),
               bits=hex(BITS), p2p=net['networkactive'], peers=net['connections'])
        for name, params in [('addnode', (f'{HOST}:1', 'onetry')), ('setnetworkactive', (True,)),
                             ('verifyscript', ()), ('signrawtransaction', ()),
                             ('createrawtransaction', ()), ('validateaddress', ())]:
            error = rpc(name, *params, reject=True)
            check(error['code'] == -32601 and 'isolated PQ network' in error['message'], name)
            report('restricted-rpc', method=name, code=error['code'])
    with (data / CHAIN / 'blocks' / 'blk00000.dat').open('rb') as stream:
        disk = stream.read(4)
    check(disk.hex() == '4bfb8c37', 'disk magic')
    # Capture only the message prefix from the daemon's explicit local outbound peer.
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        listener.listen(1)
        listener.settimeout(15)
        with node(daemon, data, ports(1)[0], listener.getsockname()[1]) as rpc:
            check(rpc('getblockcount') == 0, 'wrong tip on restart')
            conn, addr = listener.accept()
            with conn:
                conn.settimeout(10)
                with conn.makefile('rb') as stream:
                    magic = stream.read(4)
            check(addr[0] == HOST and magic.hex() == '91b44d63' and magic != disk, 'network magic')
            report('local-restart', disk_magic=disk.hex(), net_magic=magic.hex(), peer=addr[0])
    report('isolation-complete', passed=True)


if __name__ == '__main__':
    main()
