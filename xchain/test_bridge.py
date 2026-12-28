import json,os,tempfile
from browser_bridge import Bridge
from tx import NETWORK,sha
from pq import Key
import localnet as net
from light import Headers
def run():
    result=[]
    with Bridge(os.environ['XCHAIN_DAEMON'],tempfile.mkdtemp()) as b:
        for idx,settle in enumerate(('claim','refund')):
            buyer,seller,payee,platform=(Key() for _ in range(4))
            order=sha(os.urandom(32)).hex()
            secret=os.urandom(32)
            p=dict(order=order,network=NETWORK,buyerKey=buyer.public.hex(),sellerKey=seller.public.hex(),
                platformKey=platform.public.hex(),payeeKey=payee.public.hex(),fileHash=sha(b'file').hex(),
                packageHash=sha(b'package').hex(),secretHash=sha(secret).hex(),payouts=[70000,30000],amount=100000)
            for action in ('lock',settle):
                key=seller if action=='claim' else buyer
                q=dict(p,action=action,publicKey=key.public.hex())
                if action!='lock': b.handle('advance',q)
                if action=='claim': q['secret']=secret.hex()
                d=b.handle('prepare',q)['digest']
                args=dict(q,digest=d,signature=key.sign(bytes.fromhex(d)).hex())
                rec=b.handle('submit',args)
                if action=='claim': assert rec.pop('secret')==secret.hex()
                try:
                    b.handle('submit',args)
                    raise AssertionError('replayed')
                except ValueError: pass
                info=b.handle('status',dict(order=order))
                assert info['state']=={'lock':'locked','claim':'claimed','refund':'refunded'}[action]
                result.append(dict(rec,action=action))
                print(action,rec['height'],rec['txid'],flush=True)
            if settle=='claim':
                # The other node builds a longer branch without the now public disclosure.
                b.peer('invalidateblock',rec['blockHash'])
                new_headers=b.headers.chain[:-1]
                for _ in range(2):
                    _,raw=net.mine(b.peer,b.reward,tag=b'reorg')
                    new_headers.append(bytes.fromhex(raw[:160]))
                net.relay(b.peer,b.node)
                b.headers.prefer(new_headers)
                review=b.handle('status',dict(order=order))
                assert review['state']=='disclosed-review' and review['exposed']
                try:
                    b.handle('prepare',q)
                    raise AssertionError('replayed after rollback')
                except ValueError: pass
                result.append(review)
                print('withdrawn disclosure, review required and replay stopped')
    return result
if __name__=='__main__': print(json.dumps(run()))
