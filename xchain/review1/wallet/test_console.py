"""Run the actual command handlers with simulated password prompts and a private node."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.review1.orders import check_messages as msgs
from xchain.m3.local import LocalNode
from xchain.review1.orders.check_node import advance, isolated, lab
from . import seller_console as console
from .relay import relay


def execute(root, buyer, binary):
    store, data = root/'seller', root/'node'
    external = root/'independent'/'current.json'
    external.parent.mkdir(mode=0o700)
    pwd = secrets.token_urlsafe(32)

    def invoke(mode, *rest):
        cmd = ['console','--root',str(store),'--receipt',str(external),mode]
        if mode != 'init':
            cmd.extend(['--data',str(data),'--port',str(port)])
        cmd.extend(map(str,rest))
        with patch.object(sys,'argv',cmd), patch.object(sys.stdin,'isatty',return_value=True), \
                patch.object(console,'getpass',return_value=pwd), redirect_stdout(StringIO()) as output:
            console.main()
        text = output.getvalue()
        lab.check(all(t not in text for t in [pwd, 'signature', 'publicKey', '"hex"', 'ciphertext']),
                  'public status only')
        return text.split()[-1] if mode=='init' else json.loads(text)

    address=invoke('init')
    lab.check((store/'guard'/'seller.vault').stat().st_mode & 0o777 == 0o600, 'private seller wallet')
    with isolated(binary,data) as (rpc,port):
        script=bytes.fromhex(sdk.lock_hex(buyer.address))
        advance(rpc,lab.FIRST_REWARD+499,script)
        source=dict(address=buyer.address,txid=lab.txid(lab.coinbase(lab.FIRST_REWARD,script)),
                    vout=0,value=lab.REWARD)
        plan=sdk.payment(source,sdk.joint_address(buyer.address,address),1000000,1000)
        share=sdk.sign_plan(buyer,plan)
        tx=sdk.combine(plan,[share])
        child=dict(plan['outputs'][0],txid=tx['txid'],vout=0)
        refund=sdk.refund(child,buyer.address,1000,rpc('getblockcount')+1)
        request=root/'request.json'
        response=root/'response.json'
        offer = dict(lockPlan=plan, refundPlan=refund, buyerRefundShare=sdk.sign_plan(buyer, refund),
                     pause=31)
        request.write_text(json.dumps(offer))
        lab.check(invoke('prepare','--pause',20,'--input',request,'--output',response)['refundSaved'],
                  'seller reply')
        for changed in (dict(offer, pause=30), {k:v for k,v in offer.items() if k != 'pause'}):
            request.write_text(json.dumps(changed))
            try:
                invoke('prepare','--input',request,'--output',root/'changed')
            except ValueError as error:
                lab.check('暂停线' in str(error) and not (root/'changed').exists(),'no changed reply')
            else:
                raise AssertionError('changed or stripped pause allowed')
        packet=dict(lockPlan=plan,lockShare=share,transaction=tx,pause=31,refund=json.loads(response.read_bytes()))
        lab.check(relay(LocalNode(data,port),packet,'lock')==tx['txid'],'local broadcast')
        lab.mine(rpc,script,[bytes.fromhex(tx['hex'])])
        advance(rpc,rpc('getblockcount')+5,script)
        for amount in (20000,50000):
            pay=sdk.cumulative(child,address,amount,1000)
            path=root/str(amount)
            share = sdk.sign_plan(buyer,pay)
            path.write_text(json.dumps(dict(plan=pay,share=share,transaction=None,message=msgs.offer(buyer,pay,share))))
            status = invoke('accept','--input',path)
            lab.check(status['highest']==amount and status['pause']==31,'accept buyer')
        freeze = root/'freeze.json'
        assert invoke('freeze','--input',root/'20000','--output',freeze)['state'] == 'WAIT_ACK'
        request = json.loads(freeze.read_bytes())
        reply = root/'ack.json'
        reply.write_text(json.dumps(msgs.message(buyer, pay, share, 'ack', sdk.order_digest(request))))
        assert invoke('acknowledge','--input',reply)['state'] == 'ACKED'
        result=invoke('checkout','--input',root/'20000')
        lab.check(result['highest']==50000 and result['claimId'] in rpc('getrawmempool'),'highest only')
        raw=rpc('getrawtransaction',result['claimId'])
        lab.mine(rpc,script,[bytes.fromhex(raw)])
        coin=rpc('gettxout',result['claimId'],0,False)
        lab.check(coin['scriptPubKey']['hex']==sdk.lock_hex(address) and
                  round(coin['value']*100000000)==50000,'paid winner')
        try:
            invoke('checkout','--input',root/'50000')
        except ValueError:
            pass
        else:
            raise AssertionError('second checkout permitted')
        return dict(passAll=True, simulated='terminal prompts',peers=rpc('getconnectioncount'),
                    vault='0600',lowestFileSelected=20000,credited=50000,claim=result['claimId'],
                    statusRedacted=True,repeatRefused=True,orderPause=31,preparePauseArg=20,
                    changedOrStrippedPauseRejected=True,binary=sha256(binary.read_bytes()).hexdigest())


if __name__=='__main__':
    owner=sdk.create_wallet()
    try:
        with TemporaryDirectory() as folder:
            print(json.dumps(execute(Path(folder).resolve(),owner,Path(os.environ['DAEMON']))))
    finally:
        sdk.destroy_wallet(owner)
