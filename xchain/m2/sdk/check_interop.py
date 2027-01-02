"""Offline, synthetic Python/OpenSSL and JavaScript/noble interop tests."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess

if __package__:
    from . import sdk
else:
    import sdk

HERE = Path(__file__).resolve().parent
ORIGIN = 'https://example.test'
MESSAGE = 'M2 独立签名测试 ⛏️\nSign this exact message.'


def rejected(fn, *args):
    try:
        fn(*args)
    except (ValueError, TypeError):
        return
    raise AssertionError('unexpected acceptance: ' + fn.__name__)


def flip(text):
    return ('0' if text[0] != '0' else '1') + text[1:]


def build(scratch):
    scratch.mkdir(exist_ok=True, parents=True)
    output = scratch / 'sdk-peer.mjs'
    modules = Path(os.getenv('NODE_MODULES', HERE / 'node_modules')).resolve()
    subprocess.run([modules / 'esbuild/bin/esbuild', HERE / 'check_peer.mjs', '--bundle',
                    '--platform=node', '--format=esm', '--log-level=error', '--outfile=' + str(output)],
                   check=True, env=dict(os.environ, NODE_PATH=str(modules)), timeout=30)
    return output


def peer(bundle, **data):
    result = subprocess.run(['node', bundle], check=True, stdout=subprocess.PIPE,
                            input=json.dumps(data), text=True, timeout=45)
    return json.loads(result.stdout)


def check(bundle):
    a = sdk.create_wallet()
    password = secrets.token_urlsafe(24) + '🔒'
    alice = dict(address=a.address, backup=sdk.backup_wallet(a, password),
                 proof=sdk.sign_message(a, ORIGIN, MESSAGE))
    args = dict(alice=alice, origin=ORIGIN, message=MESSAGE, password=password)
    bob = peer(bundle, **args)
    b = sdk.restore_wallet(bob['backup'], password)
    assert b.address == bob['address'] == sdk.public_address(bob['proof']['publicKey'])
    assert sdk.verify_message(ORIGIN, MESSAGE, bob['proof'])
    assert not sdk.verify_message(ORIGIN + ':8443', MESSAGE, bob['proof'])
    assert not sdk.verify_message(ORIGIN, MESSAGE + '!', bob['proof'])
    for bad in ('file://', 'http://example.org', ORIGIN + '/', ORIGIN + ':443', ORIGIN + '/private'):
        rejected(sdk.sign_message, a, bad, MESSAGE)
    rejected(sdk.sign_message, a, ORIGIN, '\ud800')
    rejected(sdk.sign_message, a, ORIGIN, 'x'*16385)
    rejected(sdk.restore_wallet, bob['backup'], password + '!')
    damaged = dict(bob['backup'], ciphertext=flip(bob['backup']['ciphertext']))
    rejected(sdk.restore_wallet, damaged, password)
    rejected(sdk.restore_wallet, dict(bob['backup'], network='other'), password)

    joint = sdk.joint_address(a.address, b.address)
    assert sdk.members(joint) == sorted([a.address, b.address])
    coin = dict(txid=secrets.token_hex(32), vout=1, address=a.address, value=100000)
    fund = dict(txid=secrets.token_hex(32), vout=7, address=joint, value=50000)
    rate = 137
    direct = sdk.payment(coin, b.address, 50000, rate)
    deposit = sdk.payment(coin, joint, 50000, rate)
    exact = sdk.payment(coin, b.address, coin['value']-3839, 1000)
    release = sdk.release(fund, b.address, rate)
    split = sdk.split(fund, rate)
    plans = [direct, deposit, exact, release, split]
    cases = [dict(plan=plan, quote=sdk.quote(plan), share=sdk.sign_plan(a, plan)) for plan in plans]
    assert [test['quote']['bytes'] for test in cases] == [3885, 3922, 3839, 7579, 7625]
    assert split['outputs'][1]['value'] == 1 + split['outputs'][0]['value']
    target, change = direct['outputs']
    invalid = [
        dict(direct, network='other'), dict(direct, extra=1), dict(direct, rate=0),
        dict(direct, rate=rate+1), dict(direct, rate=100000001),
        dict(direct, source=dict(coin, txid=coin['txid'][:-1])),
        dict(direct, source=dict(coin, value=True)), dict(direct, source=dict(coin, vout=-1)),
        dict(direct, source=dict(coin, value=2100000000000001)),
        dict(direct, source=dict(coin, vout=0xffffffff)),
        dict(direct, outputs=[dict(target, value=target['value']+1), change]),
        dict(direct, outputs=[dict(target, address=flip(b.address)), change]),
        dict(direct, outputs=[target, dict(change, address=b.address)]),
        dict(direct, outputs=[target, dict(change, value=change['value']-1)]),
        dict(direct, outputs=[target, change, target]),
        dict(split, outputs=list(reversed(split['outputs']))),
    ]
    for bad in invalid:
        rejected(sdk.quote, bad)
        rejected(sdk.sign_plan, a, bad)
    rejected(sdk.joint_address, a.address, a.address)
    rejected(sdk.payment, coin, joint, coin['value'], rate)
    for amount in (True, 0, 1.5):
        rejected(sdk.payment, coin, joint, amount, rate)
    rejected(sdk.release, fund, sdk.create_wallet().address, rate)
    result = peer(bundle, **args, bob=bob, cases=cases, coin=coin, fund=fund, invalid=invalid,
                  jointLock=sdk.lock_hex(joint), lock=sdk.lock_hex(a.address))
    assert len(result['received']) == len(cases)
    for test, received in zip(cases, result['received']):
        plan, share = test['plan'], test['share']
        shares = [share]
        if 'other' in received:
            other = received['other']
            assert sdk.verify_share(plan, other)
            assert not sdk.verify_share(plan, dict(other, signature=flip(other['signature'])))
            assert not sdk.verify_share(plan, bob['proof'])
            assert not sdk.verify_message(ORIGIN, MESSAGE, other)
            assert not sdk.verify_share(dict(plan, source=dict(fund, vout=8)), other)
            rejected(sdk.combine, plan, [share])
            rejected(sdk.combine, plan, [other, other])
            shares.append(other)
        raw = sdk.combine(plan, shares)
        assert raw == received['raw']
        assert len(bytes.fromhex(raw['hex'])) == test['quote']['bytes']
        assert raw['fee'] == (raw['bytes'] * plan['rate'] + 999) // 1000
    assert not sdk.verify_share(release, result['received'][-1]['other'])
    payback = sdk.payment(dict(coin, address=b.address), a.address, 32100, rate)
    assert sdk.verify_share(payback, result['share'])
    assert sdk.combine(payback, [result['share']]) == result['raw']
    sdk.destroy_wallet(a)
    sdk.destroy_wallet(b)
    rejected(sdk.sign_message, a, ORIGIN, MESSAGE)
    rejected(sdk.sign_plan, b, payback)
    return dict(ok=True, offline=True, backup_both_ways=True, message_both_ways=True,
                matching_transactions=len(cases)+1, malformed_plans_per_sdk=len(invalid),
                quotes={name: test['quote'] for name, test in
                        zip(('direct', 'deposit', 'exact', 'release', 'split'), cases)})


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Do not disable assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scratch', type=Path, required=True)
    print(json.dumps(check(build(parser.parse_args().scratch)), sort_keys=True))
