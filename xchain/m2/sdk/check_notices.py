"""Both implementations, both SDKs, local-only temporary test wallets."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess

from . import sdk
from ...m3 import sdk as records


def run(buyer, seller):
    a, b = buyer.address, seller.address
    source = dict(txid='01'*32, address=sdk.joint_address(a,b), vout=0, value=1_000_000)
    terms = dict(amount=10000, item='23'*32)
    freeze = sdk.order_message(seller,'freeze',source,a,b,**terms)
    common = dict(terms,reply=sdk.order_digest(freeze))
    messages = [freeze]
    for kind, params in [('higher',common), ('payment',terms), ('ack',common), ('split',terms),
                         ('refund-request',{}), ('device',{}), ('refund-ack',dict(reply='03'*32))]:
        messages.append(records.order_message(buyer,kind,source,a,b,device=4,**params))
    messages.append(sdk.order_message(seller,'refund-only',source,a,b))
    lab = Path(os.environ['LAB'])
    script = lab/'notices.mjs'
    subprocess.run([Path(os.environ['NODE_MODULES'])/'esbuild/bin/esbuild',Path(__file__).with_suffix('.mjs'),
                    '--bundle','--platform=node','--format=esm','--outfile='+str(script)],check=True)
    request = dict(source=source, buyer=a, seller=b, messages=messages)
    answer = json.loads(subprocess.check_output(['node',script],input=json.dumps(request).encode(),timeout=30))
    assert len(answer['replies']) == 2
    for row in answer['replies']:
        ack, coin = row['ack'], row['coin']
        for api in (sdk, records):
            assert ack['reply'] == api.order_digest(freeze)
            assert api.verify_order_message(ack,'ack',coin,row['buyer'],b)
            assert not api.verify_order_message(ack,'higher',coin,row['buyer'],b)
            assert not api.verify_order_message(dict(ack,device=True),'ack',coin,row['buyer'],b)
    assert answer['fees']==[sdk.quote(sdk.proportional(source,a,3333,r))['fee'] for r in (1000,2000)]
    print(json.dumps(dict(kinds=[m['kind'] for m in messages],implementations=['M2','M3'],
                          bothDirections=True, changedFieldsRejected=True, fees=answer['fees'], passed=True)))


if __name__ == '__main__':
    with closing(sdk.create_wallet()) as buyer, closing(sdk.create_wallet()) as seller:
        run(buyer, seller)
