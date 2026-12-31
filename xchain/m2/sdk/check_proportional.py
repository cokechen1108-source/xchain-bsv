"""Offline M2/M3 wallet policy checks. Only synthetic public data crosses the JS pipe."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess

from . import sdk
from ...m3 import sdk as records


def reject(fn, *args, reason=None):
    try:
        fn(*args)
    except (TypeError, ValueError) as error:
        if reason:
            assert str(error) == reason
    else:
        raise AssertionError('unexpected acceptance: ' + fn.__name__)


def check(peer, buyer):
    seller = json.loads(peer.stdout.readline())
    joint = sdk.joint_address(buyer.address, seller)
    coin = dict(address=buyer.address, value=100_000, txid='cd'*32, vout=0)
    locked = dict(coin, address=joint, txid='ab'*32)
    fee = sdk.quote(sdk.proportional(locked, buyer.address, 3500, 1000))['fee']
    assert fee == 7625
    small = dict(locked, value=fee + 100)
    orders = []
    # Include extreme safe amounts, a non-integer product and a fractional fee.
    for i, (value, bps, rate) in enumerate([
            (small['value'], 1000, 1000), (small['value'], 9000, 1000),
            (100_000, 3333, 1000), (100_000, 3333, 2000), (100_000, 3333, 1001),
            (2_100_000_000_000_000, 9999, 1000)]):
        source = dict(locked, value=value, vout=i)
        plan = sdk.proportional(source, buyer.address, bps, rate)
        price = sdk.quote(plan)
        assert price == dict(rate=rate, bytes=fee, fee=(fee*rate + 999)//1000)
        net = value - price['fee']
        amount = net*bps//10000
        assert plan['outputs'] == [dict(address=buyer.address, value=net-amount),
                                   dict(address=seller, value=amount)]
        proof = sdk.sign_plan(buyer, plan)
        assert sdk.verify_share(plan, proof)
        reject(sdk.combine, plan, [proof])
        orders.append(dict(plan=plan, proof=proof))

    first, proof = orders[0]['plan'], orders[0]['proof']
    same = sdk.proportional(small, buyer.address, 1001, 1000)
    assert same['outputs'] == first['outputs']
    altered = [same, sdk.proportional(small, buyer.address, 4000, 1000),
               sdk.proportional(small, seller, 9000, 1000),
               sdk.proportional(small, buyer.address, 5000, 1001)]
    for changed in altered:
        assert not sdk.verify_share(changed, proof)
    unsigned = dict(proof)
    unsigned.pop('approval')
    assert not sdk.verify_share(first, unsigned)
    assert not sdk.verify_share(first, dict(proof, approval=orders[1]['proof']['approval']))
    invalid = [dict(first, **change) for change in (
        dict(version=2), dict(version=3), dict(version=True), dict(sequence=1),
        dict(locktime=1), dict(rate=999), dict(buyer=seller), dict(sellerBps=9000),
        dict(outputs=first['outputs'][::-1]))]
    shifted = deepcopy(first)
    shifted['outputs'][0]['value'] -= 1
    shifted['outputs'][1]['value'] += 1
    invalid.append(shifted)
    for bad in invalid:
        reject(sdk.sign_plan, buyer, bad)
        assert not sdk.verify_share(bad, proof)

    # Direct, single-signature funding and settlement must also reject new dust
    # created by a fee change before any journal reservation.
    cases = []
    def exercise(name, args, reason=None):
        fn = getattr(sdk, name)
        if reason:
            reject(fn, *args, reason=reason)
            cases.append(dict(name=name, args=args, reason=reason))
        else:
            plan = fn(*args)
            cases.append(dict(name=name, args=args, plan=plan, quote=sdk.quote(plan)))
            return plan

    for n in range(1, 11):
        reason = 'DUST' if n < 10 else None
        for target, size in [(seller, 3885), (joint, 3922)]:
            exercise('payment', [coin, target, n, 1000], reason)
            exercise('payment', [coin, target, coin['value']-size-n, 1000], reason)
        exercise('cumulative', [locked, seller, n, 1000], reason)
        exercise('cumulative', [locked, seller, locked['value']-fee-n, 1000], reason)
        exercise('refund', [dict(locked, value=7579+n), buyer.address, 1000, 500], reason)
        for bps in (n*100, 10000-n*100):
            exercise('proportional', [small, buyer.address, bps, 1000], reason)
    for name, source, target, size in [('payment', coin, seller, 3839),
            ('payment', coin, joint, 3876), ('cumulative', locked, seller, 7579)]:
        plan = exercise(name, [source, target, source['value']-size, 1000])
        assert len(plan['outputs']) == 1 and sdk.quote(plan)['fee'] == size
        reject(sdk.quote, dict(plan, version=2))
    adjust = [coin, seller, coin['value']-3885-13]
    assert exercise('payment', [*adjust, 1000])['outputs'][1]['value'] == 13
    exercise('payment', [*adjust, 1001], 'DUST')
    bad_rates = [None, 0, -1, True, '1000', 1.5, 100000001]
    record = dict(namespace='test.wallet', type='example', ref='', content={'data': 1})
    for rate in bad_rates:
        exercise('payment', [coin, seller, 10, rate], 'FEE_RATE')
        exercise('proportional', [locked, buyer.address, 5000, rate], 'FEE_RATE')
        reject(records.build_record, buyer, coin, record, rate, reason='FEE_RATE')
    bad_bps = [None, 0, -1, 10000, 10001, True, 0.5, '1234']
    for bps in bad_bps:
        reject(sdk.proportional, locked, buyer.address, bps, 1000)
    record_fee = records.quote_record(coin, record, 1000)['fee']
    assert records.quote_record(coin, record, 2000)['fee'] == 2*record_fee
    for n in range(1, 10):
        reject(records.build_record, buyer, dict(coin, value=record_fee+n), record, 1000, reason='DUST')
    recorded = dict(coin, value=record_fee+10)
    tx = records.build_record(buyer, recorded, record, 1000)
    assert len(tx['envelope']) == 6 and tx['hex'].startswith('01000000')
    assert records.verify_transaction(recorded, tx['envelope'], 1000, tx['hex'])
    reject(records.build_record, buyer, recorded, dict(record, version=2), 1000)

    request = dict(orders=orders, altered=altered, invalid=invalid, cases=cases,
                   badRates=bad_rates, badBps=bad_bps, record=record, recorded=recorded, tx=tx)
    print(json.dumps(request), file=peer.stdin, flush=True)
    results = json.loads(peer.stdout.readline())
    assert len(results) == len(orders)
    for order, result in zip(orders, results):
        shares = [result['proof'], order['proof']]
        plan, wire = order['plan'], result['wire']
        assert wire['hex'].startswith('01000000') and sdk.combine(plan, shares) == wire
        assert sdk.verify_transaction(plan, shares, wire)
        assert not sdk.verify_transaction(plan, shares, dict(wire, fee=wire['fee']+1))
    for changed in altered:
        reject(sdk.combine, changed, [proof, results[0]['proof']])
    return dict(ok=True, offline=True, matching_proportional_transactions=len(orders),
                changed_terms_rejected=len(altered), identical_rounding_rejected=True,
                invalid_plans_per_sdk=len(invalid), constructor_cases_per_sdk=len(cases),
                dust_rejections_per_sdk=sum(c.get('reason') == 'DUST' for c in cases),
                invalid_rates_per_sdk=len(bad_rates), invalid_ratios_per_sdk=len(bad_bps),
                fees_by_rate={o['plan']['rate']: sdk.quote(o['plan'])['fee'] for o in orders},
                no_change=['payment', 'joint funding', 'cumulative'],
                record_change_checked=list(range(1, 11)), zero_value_six_field_record=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    modules = Path(os.environ['NODE_MODULES'])
    output = Path(os.environ['S']) / 'proportional.mjs'
    subprocess.run([modules/'esbuild/bin/esbuild', Path(__file__).with_suffix('.mjs'), '--bundle',
                    '--platform=node', '--format=esm', '--log-level=error', '--outfile=' + str(output)],
                   check=True, env=dict(os.environ, NODE_PATH=str(modules)), timeout=30)
    with subprocess.Popen(['node', output], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as peer:
        wallet = sdk.create_wallet()
        try:
            result = check(peer, wallet)
        finally:
            sdk.destroy_wallet(wallet)
            peer.stdin.close()
        assert peer.wait(timeout=10) == 0
    print(json.dumps(result, sort_keys=True))
