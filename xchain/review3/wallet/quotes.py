"""Cross-check quotes against real synthetic joint plans, fees and signatures."""
import json
from pathlib import Path
import os
import subprocess

from xchain.m2 import sdk


def run(owner, recipient):
    joint = sdk.joint_address(owner.address, recipient.address)
    cases = []
    for value, rate in [(10_000_000, 1000), (8000, 1000), (7589, 1000), (7588, 1000),
                        (7599, 1000), (800, 1), (500_000, 137), (500_000, 3200),
                        (2_100_000_000_000_000, 100_000_000)]:
        quote = sdk.cumulative_quote(value, rate)
        if (value,rate) == (10_000_000,1000):
            assert quote == dict(withChange=[10,9992365], full=9992421, gap=[9992366,9992420])
        # Independent serialized sizes for the current two-party spend.
        full = value - (7579*rate+999)//1000
        high = value - (7625*rate+999)//1000 - 10
        assert quote['full'] == (full if full>=10 else None)
        assert quote['withChange'] == ([10,high] if high>=10 else None)
        assert quote['gap'] == ([max(high+1,10),full-1] if max(high+1,10)<full else None)
        probes = {1, 9, 10, 11, value, value//2, (high+full)//2}
        for endpoint in [high, full]:
            probes.update(range(endpoint-2,endpoint+3))
        if 0 < full-high <= 200:
            probes.update(range(high,full+1))
        probes = sorted(x for x in probes if 0 < x <= value)
        results = []
        for n, amount in enumerate(probes):
            source = dict(txid=f'{len(cases)*1000+n+1:064x}', vout=0, address=joint, value=value)
            expected = 10 <= amount <= high or amount == quote['full']
            try:
                plan = sdk.cumulative(source,recipient.address,amount,rate)
            except ValueError:
                assert not expected
                results.append(False)
                continue
            assert expected and plan['outputs'][0]['value'] == amount
            shares = [sdk.sign_plan(w,plan) for w in (owner, recipient)]
            tx = sdk.combine(plan,shares)
            assert sdk.verify_transaction(plan,shares,tx)
            assert sum(x['value'] for x in plan['outputs']) + tx['fee'] == value
            results.append(True)
        cases.append(dict(value=value,rate=rate,quote=quote,probes=probes,results=results))

    js = Path(os.environ['LAB']) / 'quotes.mjs'
    subprocess.run([Path(os.environ['NODE_MODULES'])/'esbuild/bin/esbuild',
                    Path(__file__).with_suffix('.mjs'), '--bundle', '--platform=node',
                    '--format=esm','--log-level=error','--outfile='+str(js)], check=True)
    summary = json.loads(subprocess.check_output(['node',js],input=json.dumps(cases).encode()))
    assert summary['probes'] == sum(len(c['probes']) for c in cases)
    for case in cases:
        case['accepted'] = sum(case.pop('results'))
        case['tested'] = len(case.pop('probes'))
    return dict(passed=True, network=sdk.network, realNode=False, submitted=0, pythonAndJS=summary,
                exampleGapTested=55, cases=cases)


if __name__ == '__main__':
    buyer, seller = sdk.create_wallet(), sdk.create_wallet()
    try:
        print(json.dumps(run(buyer,seller), indent=2))
    finally:
        sdk.destroy_wallet(buyer)
        sdk.destroy_wallet(seller)
