"""Offline, explicit one-time migration of a complete first-round fast-chain ledger.
Never signs, retries, repairs, or alters source files. 资金、钥匙、签字需独立专家审查。
"""
import argparse
import fcntl
from getpass import getpass, GetPassWarning
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sys
import warnings

from xchain.m2 import sdk
from .ledger import (Ledger, _exclusive, _external, _initial, _next, _private,
                     _sync, encoded, key, require)
from .network import check_domain
from .seller import NOTICE, WARNING, _buyer

STOP = '旧账本、结账锁或签字不一致，停止迁移并只读核对，禁止补签'
HEX = re.compile('[0-9a-f]{64}')


def _check(value):
    require(value, STOP)


def _file(path):
    _private(path)
    _check(path.stat().st_size <= 256 * 1024)
    return path.read_bytes()


def _decode(blob):
    row = json.loads(blob)
    _check(encoded(row) == blob)
    return row


def _packet(packet, buyer):
    _check(set(packet) == {'plan', 'shares', 'transaction'})
    _check(sdk.verify_transaction(packet['plan'], packet['shares'], packet['transaction']))
    _buyer(packet['plan'], packet['shares'][0], buyer)


def _progress(row):
    p, anchor = row['progress'], row['anchor']
    required = {'state', 'tip', 'deadline', 'attempts', 'missed', 'notice'}
    _check(required <= set(p) <= required | {'paused', 'height', 'confirmations', 'remaining'})
    _check(p['notice'] in (NOTICE, WARNING, '领钱单已进块。' + NOTICE,
                            '退款已进块，停止重发领钱单。' + NOTICE,
                            '锁款已不可用，停止重发并人工核对。' + NOTICE))
    _check(type(p['missed']) is bool and type(p.get('paused', True)) is bool)
    _check(all(type(p[k]) is int and p[k] >= 0 for k in ('tip', 'attempts')))
    _check(p['state'] in ('WAIT_LOCK', 'PAUSED', 'READY', 'UNLOCK_REQUIRED', 'SENT', 'QUEUED',
                          'RETRY', 'PAID', 'REFUNDED', 'SPENT_UNKNOWN'))
    if p['state'] in ('PAID', 'SENT', 'QUEUED', 'RETRY') or p['attempts']:
        _check(row['phase'] == 'SEALED')
    if anchor is None:
        _check(p['deadline'] is None and p['state'] in ('WAIT_LOCK', 'REFUNDED')
               and not set(p).intersection({'height', 'confirmations', 'remaining'}))
    else:
        _check(set(anchor) == {'height', 'block'} and HEX.fullmatch(anchor['block']))
        _check(all(type(p[k]) is int for k in ('height', 'confirmations', 'deadline', 'remaining')))
        _check(type(anchor['height']) is int and 0 < anchor['height'] == p['height'] <= p['tip'])
        _check(p['confirmations'] > 0 and p['state'] != 'WAIT_LOCK')
        _check(p['deadline'] == min(anchor['height'] + 31, row['refund']['plan']['locktime'] - 5))


def _verify_packets(row, name, owner):
    _check(row['owner'] == owner and row['phase'] in ('OPEN', 'FROZEN', 'SEALED'))
    lock, refund = row['lock'], row['refund']['plan']
    sdk.quote(lock)
    sdk.quote(refund)
    buyer, source = refund['buyer'], refund['source']
    _check('kind' not in lock and refund['kind'] == 'refund' and key(source) == name
           and lock['source']['address'] == buyer and lock['rate'] == refund['rate']
           and lock['outputs'][0] == dict(value=source['value'], address=source['address'])
           and source['address'] == sdk.joint_address(buyer, owner))
    _packet(row['refund'], buyer)
    best, claim = row['best'], row['claim']
    if best is not None:
        _check(set(best) == {'plan', 'buyer'} and row['anchor'] is not None)
        pay = best['plan']
        _check(pay['source'] == source and pay['kind'] == 'cumulative'
               and pay['seller'] == owner and pay['rate'] == refund['rate'])
        _buyer(pay, best['buyer'], buyer)
    else:
        _check(row['phase'] == 'OPEN')
    if row['phase'] == 'SEALED':
        _check(claim['plan'] == best['plan'] and claim['shares'][0] == best['buyer'])
        _packet(claim, buyer)
    else:
        _check(claim is None)


def _order(row, name, owner):
    _check(set(row) == {'owner', 'lock', 'refund', 'best', 'anchor', 'phase', 'claim', 'progress'})
    _verify_packets(row, name, owner)
    _progress(row)


def _snapshot(root, owner, password):
    # Fail closed on missing files, extra files (including interrupted writes),
    # orphan witnesses, links, noncanonical data and cross-order substitutions.
    _check({p.name for p in root.iterdir()} == {'identity', 'guard', 'orders'})
    _check(_file(root/'identity') == encoded([sdk.network, sdk.genesis]))
    orders, guard = root/'orders', root/'guard'
    files, closed, summary = {}, [], []
    if os.path.lexists(guard/'seller.vault'):
        blob = _file(guard/'seller.vault')
        vault = _decode(blob)
        account = sdk.restore_wallet(vault, password() if callable(password) else password)
        try:
            _check(account.address == owner)
        finally:
            sdk.destroy_wallet(account)
        files['guard/seller.vault'] = blob
    for path in sorted(orders.iterdir()):
        _check(re.fullmatch('[0-9a-f]{64}-0[.]json', path.name))
        name = path.stem
        data = _file(path)
        files['orders/' + path.name] = data
        head = _file(guard/(name + '.head'))
        _check(head == sha256(data).digest())
        files['guard/' + name + '.head'] = head
        row = _decode(data)
        _order(row, name, owner)
        if row['phase'] == 'SEALED':
            stamp = _file(guard/(name + '.sealed'))
            _check(stamp == Ledger._stamp(row))
            closed.append((name[:64], stamp))
            files['guard/' + name + '.sealed'] = stamp
        summary.append(dict(lockId=name[:64], phase=row['phase'],
                            highest=row['best']['plan']['outputs'][0]['value'] if row['best'] else 0,
                            claimId=row['claim']['transaction']['txid'] if row['claim'] else None))
    _check({'guard/' + p.name for p in guard.iterdir()} ==
           {p for p in files if p.startswith('guard/')})
    manifest = [(name, sha256(data).hexdigest()) for name, data in sorted(files.items())]
    digest = sha256(encoded([sdk.network, sdk.genesis, owner, manifest])).hexdigest()
    return files, closed, dict(digest=digest, orders=summary, closedCount=len(closed),
                               hasVault='guard/seller.vault' in files)


def migrate(legacy, address, *, password=None, root=None, receipt=None, confirm=None):
    """Without a digest, inspect only. Confirm the exact inventory against independent records."""
    check_domain('xchain-pq-fast-v4')
    legacy = Path(legacy)
    _check(legacy.is_absolute() and legacy.resolve(strict=True) == legacy)
    _check(len(sdk.members(address)) == 1)
    for path in (legacy, legacy/'guard', legacy/'orders'):
        _private(path, True)
    identity = legacy/'identity'
    _private(identity)
    marker = legacy.with_name('.' + legacy.name + '.migration')
    with identity.open('rb') as old:
        fcntl.flock(old, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _check(os.path.samestat(os.fstat(old.fileno()), identity.lstat()))
        _check(not os.path.lexists(marker))
        files, closed, report = _snapshot(legacy, address, password)
        if confirm is None:
            _check(root is None and receipt is None)
            return report
        _check(confirm == report['digest'] and root and receipt)
        root = _external(legacy, root)
        receipt = _external(legacy, receipt)
        _check(root != receipt and marker not in (root, receipt))
        _check(not os.path.lexists(root) and not os.path.lexists(receipt))
        # A permanent external reservation prevents a second activation even after
        # an interrupted copy. Never initialize a signable empty target first.
        domain = dict(network=sdk.network, genesis=sdk.genesis, ledgerId=secrets.token_hex(32))
        _exclusive(marker, encoded(dict(digest=confirm, ledgerId=domain['ledgerId'])))
        root.mkdir(mode=0o700)
        _sync(root.parent)
        pending = root/'.migration-pending'
        _exclusive(pending, encoded(dict(digest=confirm, ledgerId=domain['ledgerId'])))
        for directory in (root/'orders', root/'guard'):
            directory.mkdir(mode=0o700)
        latest = _initial(domain)
        # v1 has no chronological sequence. Use canonical lock-id order, never mtimes.
        for number, (txid, stamp) in enumerate(closed, 1):
            files['guard/' + txid + '-0.sealed'] = number.to_bytes(8, 'big') + stamp
            latest = _next(latest, txid, stamp)
        for name, data in files.items():
            _exclusive(root/name, data)
        _exclusive(root/'identity', encoded(domain))
        _sync(root)
        # Recheck original bytes under the legacy writer lock before activating.
        _check(_file(identity) == encoded([sdk.network, sdk.genesis]))
        _check({str(p.relative_to(legacy)) for folder in ('guard', 'orders')
                for p in (legacy/folder).iterdir()} == set(files))
        for name, data in files.items():
            _check(_file(legacy/name) == (data[8:] if name.endswith('.sealed') else data))
            _check(_file(root/name) == data)
        # A receipt can already be visible when fsync/read-back fails. Keep
        # the target blocked until the independent write actually returns.
        _exclusive(receipt, encoded(latest))
        _check(_file(receipt) == encoded(latest))
        _check(not os.path.lexists(root/'.migration-complete'))
        os.rename(pending, root/'.migration-complete')
        _sync(root)
        # Stage v1 only. No live writer until the operator has separately verified the chain.
        ledger = Ledger.__new__(Ledger)
        ledger._load(root, receipt)
        with ledger._lock():
            _check(ledger.lock_ids() == [r['lockId'] for r in report['orders']])
            for item in report['orders']:
                ledger.read(ledger.source_for(item['lockId']))
        return dict(report, migrated=True, journalUpgradeRequired=True)


def main():
    os.umask(0o077)
    warnings.simplefilter('error', GetPassWarning)
    parser = argparse.ArgumentParser(description='停用第一轮卖家后台，离线核对后一次性迁移。')
    parser.add_argument('--legacy', required=True, type=Path)
    parser.add_argument('--address', required=True)
    parser.add_argument('--confirm', help='卖家独立核对后的清单指纹')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--receipt', type=Path)
    args = parser.parse_args()

    def prompt():
        _check(sys.stdin.isatty())
        return getpass('本机旧卖家测试口令，仅用于核对原地址 ')

    print(json.dumps(migrate(**vars(args), password=prompt), ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit(STOP + '。如已有迁移标记或新目录，保留现场，禁止再次运行。') from None
