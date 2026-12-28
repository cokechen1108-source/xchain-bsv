import json,os,tempfile
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from browser_bridge import Bridge
from tx import NETWORK,sha
from pq import Key
import localnet as net
from light import Headers
def run():
    result=[]
    with Bridge(os.environ['XCHAIN_DAEMON'],tempfile.mkdtemp()) as b:
        for idx,settle in enumerate(('refund','claim')):
            amount,part=[(100000,30000),(10001,300)][idx]
            buyer,seller,payee,platform=(Key() for _ in range(4))
            order=sha(os.urandom(32)).hex()
            secret=os.urandom(32)
            p=dict(order=order,network=NETWORK,buyerKey=buyer.public.hex(),sellerKey=seller.public.hex(),
                platformKey=platform.public.hex(),payeeKey=payee.public.hex(),fileHash=sha(b'file').hex(),
                packageHash=sha(b'package').hex(),secretHash=sha(secret).hex(),payouts=[amount-part,part],amount=amount)
            for action in ('lock',settle):
                key=seller if action=='claim' else buyer
                q=dict(p,action=action,publicKey=key.public.hex())
                if action!='lock': b.handle('advance',q)
                if action=='claim': q['secret']=secret.hex()
                if idx==0 and action=='lock':
                    # Two independent synthetic quotes compete for the same lab
                    # clock. At most one can mine the 100 funding blocks.
                    other=sha(os.urandom(32)).hex()
                    def compete(oid):
                        try: return (oid,b.handle('prepare',dict(q,order=oid))['digest'])
                        except ValueError as exc:
                            assert 'other order' in str(exc)
                            return (oid,None)
                    with ThreadPoolExecutor(max_workers=2) as workers:
                        outcomes=list(workers.map(compete,[order,other]))
                    wins=[pair for pair in outcomes if pair[1]]
                    assert len(wins)==1 and b.height()==100 and len(b.funding)==1
                    order,d=wins[0]
                    p.update(order=order)
                    q.update(order=order)
                    print('concurrent orders: one reservation, height 100, no duplicate funding')
                else:
                    d=b.handle('prepare',q)['digest']
                second=dict(p,order=sha(os.urandom(32)).hex(),action='lock',publicKey=buyer.public.hex())
                def blocked():
                    height=b.height()
                    for op,payload in [('prepare',second),('advance',dict(second,action='refund'))]:
                        try:
                            b.handle(op,payload)
                            raise AssertionError('cross-order clock advance')
                        except ValueError as exc:
                            assert 'other order' in str(exc) or 'review required' in str(exc)
                        assert b.height()==height
                blocked()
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
                if action=='lock': blocked()
                vals=[amount+1000,5000000000-amount-2000] if action=='lock' else ([amount] if action=='refund' else p['payouts'])
                for node in (b.node,b.peer):
                    for i,value in enumerate(vals):
                        assert Decimal(str(node('gettxout',rec['txid'],i)['value']))*100000000==value
                print(action,rec['height'],rec['txid'],vals,flush=True)
            if settle=='claim':
                # The other node builds a longer branch without the now public disclosure.
                b.peer('invalidateblock',rec['blockHash'])
                new_headers=b.headers.chain[:-1]
                for _ in range(2):
                    _,raw=net.mine(b.peer,b.reward,tag=b'reorg')
                    new_headers.append(bytes.fromhex(raw[:160]))
                net.wait_tip(b.node,b.peer('getbestblockhash'))
                b.headers.prefer(new_headers)
                review=b.handle('status',dict(order=order))
                assert review['state']=='disclosed-review' and review['exposed']
                try:
                    b.handle('prepare',q)
                    raise AssertionError('replayed after rollback')
                except ValueError: pass
                blocked()
                result.append(review)
                print('withdrawn disclosure, review required and replay stopped')
    return result
if __name__=='__main__': print(json.dumps(run()))
