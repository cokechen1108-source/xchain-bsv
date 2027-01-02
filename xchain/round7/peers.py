"""Replay unchanged local version frames into a fresh v4 listener per case."""
import argparse
import base64
import http.client
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import socket
import subprocess
import sys
import tempfile

from .derive import derive, double

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'm1'))
from accept import CHAIN, FIELD, GENESIS, HOST, LOAD, check, node, ports, report, wait

# Historical, immutable sources. Never substitute a v4 packet with edited magic.
OLD = {
    'm1': ('91d69a8eded55805dd82f173aeeb2d5f4bc71b68',
           '361099d0d4fce99b4dd77547f7e5a76d703fc81e0024de09906be832ee920f8c'),
    'm2': ('9345d1b5e98a0a22ce7d7b1a5a8bdbf9250c6043',
           '24cebd6749eaf4c10f2705e1be336ccf14a925dc13e0e649a5e5cec877028b19'),
    'v2': ('9301b8b2d6f5252bb212c96d5463fe62bf59b1fa',
           '762063c378992aa7727588a314bf9f3315f51f83a6bc7810589721c110b24d03'),
    'third': ('e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31',
              'f5ca3975522afb08f160010dfb7963f79efa437578e67722abc14baaaaad5847'),
    'fourth': ('91e121b0e06275af5bcf8bd5b3a6cd1af1e0a28f',
               'e49c5f91d05aa646325086c170f08ede6cf44deef09ef3afcd363589caef2267'),
    'fifth': ('ad31ba262ad5fb703cbe565367b77b1c152d2b50',
              'e49c5f91d05aa646325086c170f08ede6cf44deef09ef3afcd363589caef2267'),
    'sixth': ('21a9d37ce53ff3860c332a8b961c8dbb8f19582c',
              '6b122318793ba9c809636930c685d368e55551ff79e949210dfe8d99a32d898d'),
}
V3 = {
    'fast': ('xchain-pq-fast-v3', '91b44d63', '4bfb8c37',
             '12c005dcf35279c1142671e6d71ea8401604b4891f470848478647ed33d47f58'),
    'load': ('xchain-pq-load-v3', '835cb1f3', '8fc30274',
             '1845a3b9de88546f9de0b5a4c91d906cba9782be2eaf68f81e34c37dbc9f828f'),
}
V2 = {
    'closed': ('xchain-pq-v2', 'c3b8da62', 'ca62ad29',
               '1b19d18b39fc6a848dbfb6ce9a031b3c6f4cc58c990c961d720e9f8236b02f40'),
    'fast': ('xchain-pq-fast-v2', 'b6c2a375', 'bc95aa69',
             '08a3a3f1827b4964682be6fa46267bb84e5e1d1669ffb0ca0745bb646acc74fa'),
}
EARLY = {'local': ('xchain-pq-m1', '58de9474', '07e00a01',
                   '6401552c78cde3290c5b27569b21aa078d008a05641440f09bae40d7558a9123')}
FLAGS = {'local': [], 'closed': [], 'fast': ['-pqfast=1'], 'load': ['-pqfast=1', '-pqbench8336=1']}


def args_for(daemon, data, mode):
    return [str(daemon), '-xchainpq=1', '-datadir=' + str(data), *FLAGS[mode]]


def local(data):
    return dict(cwd=data, env={'HOME': str(data), 'PATH': os.environ['PATH']},
                stdin=subprocess.DEVNULL)


def disk_identity(data, network, disk, genesis):
    with (data/network/'blocks'/'blk00000.dat').open('rb') as f:
        header = f.read(88)
    check(len(header) == 88 and header[:4].hex() == disk, 'disk magic ' + network)
    check(double(header[8:])[::-1].hex() == genesis, 'genesis ' + network)


def stop_after_ready(proc, data, name, port, genesis):
    """Do not signal the legacy daemon while its RPC service is still warming up."""
    def query(method):
        check(proc.poll() is None, 'source exited')
        auth = base64.b64encode((data/name/'.cookie').read_bytes().strip()).decode()
        conn = http.client.HTTPConnection(HOST, port, timeout=5)
        try:
            conn.request('POST', '/', json.dumps(dict(method=method, params=[], id=1)),
                         {'Content-Type': 'application/json', 'Authorization': 'Basic ' + auth})
            return json.loads(conn.getresponse().read())
        finally:
            conn.close()

    def ready():
        try:
            info = query('getblockchaininfo')
        except (OSError, http.client.HTTPException):
            return False
        if info.get('error') and info['error']['code'] == -28:
            return False
        check(not info.get('error') and info['result']['chain'] == name and
              info['result']['bestblockhash'] == genesis, 'source identity ' + name)
        return True

    wait(ready, 'legacy initialization')
    check(not query('stop').get('error'), 'stop source')
    check(proc.wait(timeout=30) == 0, 'unclean source shutdown')


def capture(daemon, data, mode, expected, has_identity):
    name, magic, disk, genesis = expected
    data.mkdir(mode=0o700)
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        listener.settimeout(20)
        listener.listen(1)
        rpc, p2p = ports(2)
        cmd = args_for(daemon, data, mode) + [
            f'-rpcport={rpc}', f'-port={p2p}', f'-connect={HOST}:{listener.getsockname()[1]}']
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, **local(data))
        try:
            link, addr = listener.accept()
            with link, link.makefile('rb') as f:
                link.settimeout(8)
                head = f.read(24)
                check(addr[0] == HOST and len(head) == 24 and head[:4].hex() == magic and
                      head[4:16] == b'version' + bytes(5), 'local version ' + name)
                size = int.from_bytes(head[16:20], 'little')
                check(80 < size < 4096, 'version length')
                body = f.read(size)
                check(len(body) == size and double(body)[:4] == head[20:24], 'version checksum')
                check((body[-32:][::-1].hex() == genesis) == has_identity, 'version identity')
                stop_after_ready(proc, data, name, rpc, genesis)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    disk_identity(data, name, disk, genesis)
    return head + body


def snapshot(data):
    rows = []
    for p in sorted(data.rglob('*')):
        check(not p.is_symlink(), 'unexpected symlink')
        info = p.stat()
        rows.append((str(p.relative_to(data)), info.st_mode, info.st_mtime_ns,
                     sha256(p.read_bytes()).hexdigest() if p.is_file() else None))
    return dict(entries=len(rows), sha256=sha256(json.dumps(rows).encode()).hexdigest())


def refused(daemon, data, mode, expected):
    before = snapshot(data)
    result = subprocess.run(args_for(daemon, data, mode), capture_output=True, text=True,
                            timeout=10, **local(data))
    after = snapshot(data)
    check(result.returncode == 1 and expected in result.stderr and before == after,
          (expected, result.returncode, result.stderr[:150], before, after))
    return dict(before=before, after=after, exit=result.returncode,
                reason=result.stderr.strip(), unchanged=True)


def closed(daemons, root):
    # Real sealed genesis is explicitly outside this local suite.
    for revision in ('third', 'fourth', 'fifth', 'sixth', 'current'):
        data = root/('unsealed-' + revision)
        data.mkdir(mode=0o700)
        result = refused(daemons[revision], data, 'closed', 'requires a mined -pqgenesis seal')
        report('closed-unsealed', revision=revision, real_handshake=None, **result)
    data = root/'old-layout'
    old = data/'xchain-pq-v3'
    old.mkdir(mode=0o700, parents=True)
    (old/'marker').write_bytes(b'synthetic directory test only')
    report('directory', mode='closed', source='synthetic old layout',
           **refused(daemons['current'], data, 'closed', 'Refusing a non-PQ data directory'))


def reject_frame(daemon, data, frame, target):
    # BSV bans the source of bad message magic. A fresh target is necessary
    # so an earlier ban cannot accidentally satisfy the next rejection test.
    port, = ports(1)
    with node(daemon, data, port, expected_genesis=GENESIS) as rpc:
        check(not rpc('listbanned') and not rpc('getpeerinfo'), 'dirty target')
        check(frame[:4].hex() != target['net'], 'unexpected magic collision')
        with socket.create_connection((HOST, port), timeout=8) as link:
            link.sendall(frame)
            try:
                check(link.recv(1) == b'', 'foreign version answered')
            except ConnectionResetError:
                pass
        wait(lambda: not rpc('getpeerinfo'), 'foreign peer')
        bans = rpc('listbanned')
        check(len(bans) == 1 and bans[0]['address'] == HOST + '/32', 'expected magic ban')
        check(rpc('getbestblockhash') == GENESIS, 'genesis changed')
    disk_identity(data, CHAIN, target['disk'], GENESIS)
    return dict(target=CHAIN, target_net=target['net'], target_disk=target['disk'],
                target_genesis=GENESIS, previously_banned=False, banned_after=True,
                disconnected=True, peers=0)


def positive(daemon, root, target):
    first, second = ports(2)
    with node(daemon, root/'a', first, expected_genesis=GENESIS) as a, \
         node(daemon, root/'b', second, first, expected_genesis=GENESIS) as b:
        def connected():
            peers = [query('getpeerinfo') for query in (a, b)]
            return all(len(rows) == 1 and rows[0]['version'] > 0 for rows in peers)
        wait(connected, 'v4 pair')
        check(a('getblockhash', 0) == b('getblockhash', 0) == GENESIS, 'v4 peer genesis')
    for d in ('a', 'b'):
        disk_identity(root/d, CHAIN, target['disk'], GENESIS)
    report('positive', network=CHAIN, genesis=GENESIS, peers_each=1, disk=target['disk'])


def unique_fields(pairs):
    fields = dict(pairs)
    check(len(fields) == len(pairs), 'duplicate field in build manifest')
    return fields


def fingerprints(manifest, paths):
    """Read trusted build records independently of the files under test."""
    if manifest is None:
        print('fingerprint_source=mac-archive', file=sys.stderr, flush=True)
        return {key: digest for key, (_, digest) in OLD.items()}

    raw = manifest.read_bytes()
    print('fingerprint_source=platform-build manifest_sha256=' + sha256(raw).hexdigest(),
          file=sys.stderr, flush=True)
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_fields)
    check(isinstance(data, dict) and data.keys() == {'platform', 'machine', 'binaries'},
          'build manifest fields')
    check(data['platform'] == sys.platform and data['machine'] == platform.machine(),
          'build manifest platform or machine')
    rows = data['binaries']
    check(isinstance(rows, dict) and rows.keys() == OLD.keys(), 'build manifest revisions')
    check(len({paths[key] for key in OLD}) == len(OLD), 'duplicate historical program path')
    expected = {}
    for key, (commit, _) in OLD.items():
        row = rows[key]
        check(isinstance(row, dict) and row.keys() == {'commit', 'path', 'sha256'},
              'build manifest fields ' + key)
        check(row['commit'] == commit, 'build manifest commit ' + key)
        check(isinstance(row['path'], str) and Path(row['path']).is_absolute() and
              Path(row['path']).resolve(strict=True) == paths[key], 'build manifest path ' + key)
        check(isinstance(row['sha256'], str) and re.fullmatch('[0-9a-f]{64}', row['sha256']),
              'build manifest sha256 ' + key)
        expected[key] = row['sha256']
    return expected


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in (*OLD, 'daemon', 'scratch'):
        cli.add_argument('--' + key, type=Path, required=True)
    cli.add_argument('--build-manifest', type=Path,
                     help='trusted build records for this platform (default: Mac archive)')
    args = cli.parse_args()
    networks = derive()
    mode = 'load' if LOAD == '1' else 'fast'
    target = networks[mode]
    check(not FIELD and target['network'] == CHAIN and target['genesis'] == GENESIS,
          'only real v4 loopback fast and load targets')
    daemons = {'current': args.daemon.resolve(strict=True)}
    daemons.update({key: getattr(args, key).resolve(strict=True) for key in OLD})
    expected = fingerprints(args.build_manifest, daemons)
    for key, (commit, _) in OLD.items():
        actual = sha256(daemons[key].read_bytes()).hexdigest()
        check(actual == expected[key], 'old binary ' + key)
        report('binary', revision=key, commit=commit[:7], sha256=actual)
    daemon = daemons['current']
    digest = sha256(daemon.read_bytes()).hexdigest()
    report('binary', revision='current', sha256=digest)
    other = 'fast' if mode == 'load' else 'load'
    cross = {other: tuple(networks[other][k] for k in ('network', 'net', 'disk', 'genesis'))}
    count = 0
    with tempfile.TemporaryDirectory(dir=args.scratch.resolve(strict=True)) as tmp:
        root = Path(tmp)
        if mode == 'fast':
            closed(daemons, root)
        positive(daemon, root, target)
        for revision, old in daemons.items():
            group = dict(m1=EARLY, m2=EARLY, v2=V2, current=cross).get(revision, V3)
            for kind, expected in group.items():
                tag = revision + '-' + kind
                data = root/tag
                identity = revision in ('fourth', 'fifth', 'sixth', 'current')
                frame = capture(old, data, kind, expected, identity)
                result = reject_frame(daemon, root/('sink-' + tag), frame, target)
                report('foreign', revision=revision, source=expected[0],
                       source_net=expected[1], source_disk=expected[2], source_genesis=expected[3],
                       genesis_in_version=identity, bytes=len(frame),
                       frame_sha256=sha256(frame).hexdigest(), **result)
                count += 1
                if revision == 'sixth' and kind == mode:
                    report('directory', mode=mode, source='stopped sixth-round node',
                           **refused(daemon, data, kind, 'Refusing a non-PQ data directory'))
    check(count == 13, 'incomplete matrix')
    report('complete', daemon=digest, network=CHAIN, foreign_rejected=count, passed=True)


if __name__ == '__main__':
    main()
