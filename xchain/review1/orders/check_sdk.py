"""Cross-language order checks. No network, no keys or raw signatures in reports."""
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import subprocess

from xchain.m2 import sdk


def denied(fn, *args, message=None):
    try:
        fn(*args)
    except (TypeError, ValueError) as error:
        if message:
            assert str(error) == message
    else:
        raise AssertionError('unexpected acceptance: ' + fn.__name__)


def check(buyer, peer, seller):
    address = sdk.joint_address(buyer.address, seller)
    source = dict(address=address, value=1000000, txid=secrets.token_hex(32), vout=0)
    refund = sdk.refund(source, buyer.address, 1000, 520)
    assert refund['margin'] == 6 and refund['locktime'] == 562
    good = []
    for name, params in [('refund', [buyer.address, 1000, 520]),
                         ('refund', [buyer.address, 1000, 520, 0]),
                         ('refund', [buyer.address, 1000, 520, 1]),
                         ('cumulative', [seller, 123456, 1000]),
                         ('cumulative', [seller, 1000000 - 7579, 1000])]:
        args = [source, *params]
        plan = getattr(sdk, name)(*args)
        good.append(dict(name=name, args=args, plan=plan, buyer=sdk.sign_plan(buyer, plan)))
    bad = [dict(refund, **change) for change in (
        dict(locktime=0), dict(sequence=0xffffffff), dict(sequence=1),
        dict(version=2), dict(version=True), dict(expectedHeight=519),
        dict(margin=0), dict(kind='other'), dict(locktime=563), dict(buyer=seller),
        dict(rate=1001), dict(expectedHeight=500000000, locktime=500000042),
        dict(margin=-1, locktime=555))]
    for key in ('sequence', 'locktime', 'version', 'expectedHeight', 'margin', 'kind'):
        case = deepcopy(refund)
        del case[key]
        bad.append(case)
    cumulative = good[-2]['plan']
    for change in (dict(seller=buyer.address), dict(version=2), dict(locktime=5),
                   dict(sequence=0xfffffffe), dict(outputs=list(reversed(cumulative['outputs'])))):
        bad.append(dict(cumulative, **change))
    for plan in bad:
        denied(sdk.quote, plan)
        denied(sdk.sign_plan, buyer, plan)
        assert not sdk.verify_share(plan, good[0]['buyer'])
    dust = []
    for small in range(1, 10):
        single = dict(source, address=buyer.address)
        for name, args in [
                ('payment', [single, seller, small, 1000]),
                ('payment', [single, seller, single['value'] - 3885 - small, 1000]),
                ('release', [dict(source, value=7579 + small), buyer.address, 1000]),
                ('split', [dict(source, value=7625 + small * 2), 1000]),
                ('refund', [dict(source, value=7579 + small), buyer.address, 1000, 520]),
                ('cumulative', [source, seller, small, 1000]),
                ('cumulative', [source, seller, source['value'] - 7625 - small, 1000])]:
            denied(getattr(sdk, name), *args, message='DUST')
            dust.append(dict(name=name, args=args))
    timing = []
    for height, pause in [(520, 30), (533, 30), (534, 30), (534, 29), (563, 1), (569, 30)]:
        result = sdk.refund_window(refund, height, pause)
        assert result == dict(earliest=563, remaining=563-height, paused=563-height < pause)
        timing.append(dict(plan=refund, height=height, pause=pause, result=result))
    print(json.dumps(dict(good=good, bad=bad, dust=dust, timing=timing)), file=peer.stdin, flush=True)
    result = json.loads(peer.stdout.readline())
    assert len(good) == len(result)
    for case, entry in zip(good, result):
        plan, tx = case['plan'], entry['tx']
        shares = [case['buyer'], entry['seller']]
        assert sdk.quote(plan) == entry['quote'] and sdk.combine(plan, shares) == tx
        assert sdk.verify_transaction(plan, shares, tx)
        assert not sdk.verify_transaction(plan, shares, dict(tx, hex=tx['hex'][:-2]))
    shares = [good[0]['buyer'], result[0]['seller']]
    for plan in bad:
        denied(sdk.combine, plan, shares)
        assert not sdk.verify_transaction(plan, shares, result[0]['tx'])
    return dict(ok=True, identical_orders=len(good), invalid_plans_per_sdk=len(bad),
                checks=['quote', 'sign', 'verify', 'combine', 'readback'],
                dust_rejections_per_sdk=len(dust), windows=[r['result'] for r in timing])


def main():
    modules = Path(os.environ['NODE_MODULES'])
    output = Path(os.environ['S']) / 'orders-check.mjs'
    subprocess.run([modules/'esbuild/bin/esbuild', Path(__file__).with_suffix('.mjs'), '--bundle',
                    '--platform=node', '--format=esm', '--log-level=error', '--outfile=' + str(output)],
                   check=True, env=dict(os.environ, NODE_PATH=str(modules)), timeout=30)
    with subprocess.Popen(['node', output], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as peer:
        buyer = sdk.create_wallet()
        try:
            report = check(buyer, peer, json.loads(peer.stdout.readline()))
        finally:
            sdk.destroy_wallet(buyer)
            peer.stdin.close()
        assert peer.wait(timeout=10) == 0
    print(json.dumps(report))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    main()
