"""Local independent checkpoint, explicit v1 ledger upgrade and exclusive test backup."""
import argparse
import json
import os
from pathlib import Path

from xchain.m2 import sdk
from . import history
from .journal import MARKER, RESTORED, STOP, state
from .ledger import Ledger, _exclusive, _private, _sync, encoded, key, require
from .migrate import _verify_packets
from .network import check_domain, network_option, node_identity
from .window import DEFAULT_PAUSE, require_pause


def _external_dirs(root, receipt, journal):
    folders = [Path(item) for item in (root, receipt.parent, journal.parent)]
    for folder in folders:
        require(folder.is_absolute() and folder.resolve(strict=True) == folder, STOP)
        _private(folder, True)
    return folders


def inspect(root, receipt, journal):
    dirs = _external_dirs(root, receipt, journal)
    devices = [p.stat().st_dev for p in dirs]
    report = dict(ledger=str(root), receipt=str(receipt), journal=str(journal),
                  separate=len({(p.stat().st_dev, p.stat().st_ino) for p in dirs}) == 3 and
                  all(not any(root.samefile(q) for q in p.parents) for p in dirs[1:]),
                  sameDevice=len(set(devices)) == 1, distinctDevices=len(set(devices)),
                  consistent=False, physicalDisk='没有数据')
    try:
        Ledger(root, receipt=receipt, journal=journal)
        report['consistent'] = True
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return report


def upgrade(root, receipt, journal, owner, rpc):
    """Never infer an operator request from a missing journal. No signing or relay."""
    ledger = Ledger._open(root, receipt, journal)
    with ledger._lock():
        require(not any(os.path.lexists(p) for p in
                        (ledger.journal.path, ledger.journal.marker, ledger.journal.ack)), STOP)
        require({p.name for p in root.iterdir()} <=
                {'identity', 'orders', 'guard', '.migration-complete'}, STOP)
        require(len(sdk.members(owner)) == 1, STOP)
        start = state(ledger)
        info = node_identity(rpc)
        tip, block = info['blocks'], info['bestblockhash']
        for txid in ledger.lock_ids():
            source = ledger.source_for(txid)
            row = ledger.read(source)
            require('negotiation' not in row, STOP)  # Never a legacy order.
            require(encoded(row) == ledger._paths(source)[0].read_bytes(), STOP)
            _verify_packets(row, key(source), owner)
            require_pause(row.get('pause', DEFAULT_PAUSE))
            progress, anchor = row['progress'], row['anchor']
            require(progress['state'] != 'CHECK_REQUIRED' and 'disputed' not in row, STOP)
            if anchor:
                require(0 < anchor['height'] <= tip and
                        rpc('getblockhash', anchor['height']) == anchor['block'], STOP)
            coin = rpc('gettxout', txid, 0, False)
            if coin:
                height = history._unspent(rpc, txid, {'plan': {'outputs': [source]}}, tip, block)
                require((not anchor or anchor['height'] == height) and
                        (not row['best'] or coin['confirmations'] >= 6) and
                        not progress.get('settlement') and progress['state'] not in ('PAID', 'REFUNDED'), STOP)
            else:
                # Recompute settlement from the signed packet and active block, never trust cached flags.
                prior = progress.pop('settlement', None)
                row.pop('scan', None)
                history.observe(rpc, row, tip, block)
                require(progress['state'] in ('PAID', 'REFUNDED') and
                        (not prior or progress['settlement'] == prior), STOP)
        require(node_identity(rpc)['bestblockhash'] == block, STOP)
        ledger._verify()
        require(state(ledger) == start, STOP)
        ledger.journal.initialize('upgrade')
        return ledger.confirm()


def backup(ledger, destination):
    """Create a private, inactive backup. Never walk an operator-supplied common ancestor."""
    destination = Path(destination)
    require(destination.is_absolute() and destination.parent.resolve(strict=True) == destination.parent
            and not os.path.lexists(destination), STOP)
    _private(destination.parent, True)
    for directory in (ledger.root, ledger.receipt.parent, ledger.journal.path.parent):
        require(not any(directory.samefile(p) for p in destination.parents), STOP)
    with ledger.writer():
        allowed = {'identity', 'guard', 'orders', '.migration-complete', MARKER, '.journal-tip'}
        require({p.name for p in ledger.root.iterdir()} <= allowed | {RESTORED}, STOP)
        destination.mkdir(mode=0o700)
        _sync(destination.parent)
        # An explicit backup stays inactive even if copied over the same directory in place.
        _exclusive(destination / RESTORED, os.urandom(32))
        for path in sorted(ledger.root.iterdir()):
            if path.name == RESTORED:
                continue
            target = destination / path.name
            if path in (ledger.orders, ledger.guard):
                target.mkdir(mode=0o700)
                for item in sorted(path.iterdir()):
                    _private(item)
                    _exclusive(target / item.name, item.read_bytes())
            else:
                _private(path)
                _exclusive(target, path.read_bytes())
        _sync(destination)
        ledger.confirm()


def restore(root, receipt, journal, fingerprint):
    ledger = Ledger._open(root, receipt, journal)
    with ledger._lock():
        ledger.journal.restore(fingerprint)
        return ledger.confirm()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('root', 'receipt', 'journal'):
        parser.add_argument('--' + arg, type=Path, required=True)
    network_option(parser)
    commands = parser.add_subparsers(dest='op', required=True)
    for name in ('check', 'export', 'verify', 'restore'):
        commands.add_parser(name)
    commands.add_parser('backup').add_argument('--to', type=Path, required=True)
    cmd = commands.add_parser('upgrade')
    cmd.add_argument('--address', required=True)
    cmd.add_argument('--datadir', type=Path, required=True)
    cmd.add_argument('--port', type=int, required=True)
    cmd.add_argument('--confirmed-v1', action='store_true', required=True)
    args = parser.parse_args()
    check_domain(args.network)
    paths = args.root, args.receipt, args.journal
    _external_dirs(*paths)
    if args.op == 'check':
        report = inspect(*paths)
        print(json.dumps(report, ensure_ascii=False))
        require(report['consistent'] and report['separate'], STOP)
    elif args.op == 'upgrade':
        from .__main__ import LocalRPC
        rpc = LocalRPC(args.datadir, args.port)
        try:
            upgrade(*paths, args.address, rpc)
        finally:
            rpc.close()
        print('核链升级完成，请立即导出并离线保管新指纹。')
    elif args.op == 'restore':
        restore(*paths, input('请从独立离线介质输入最新完整指纹 '))
        print('恢复核对通过，旧副本停用，请立即导出新指纹。')
    else:
        ledger = Ledger(args.root, receipt=args.receipt, journal=args.journal)
        if args.op == 'backup':
            backup(ledger, args.to)
            print('已创建只读待核对副本，不含外置回执和防回退记录。')
        elif args.op == 'export':
            with ledger.writer():
                print(ledger.confirm())
        else:
            proof = input('请从独立离线介质输入最新完整指纹 ')
            with ledger.writer():
                require(ledger.confirm() == proof, STOP)
            print('离线指纹一致。')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('未通过，停止签字与重发，原件只读并人工核对。') from None
