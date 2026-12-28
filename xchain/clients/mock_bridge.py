"""Simulation only. Uses xchain/tx.py for wire encoding and OpenSSL to check browser signatures."""
from tx import NETWORK,GENESIS,Tx,Source,escrow,lock,p2pk,txid,sha
from pq import verify
from local_host import require


class Mock:
    def __init__(self):
        self.height=200
        self.locks={}
    def handle(self,op,p):
        if op=='status':
            item=self.locks[p['order']]
            return dict(network=NETWORK,genesis=GENESIS,height=self.height,
                        state=item.get('state','locked'),exposed=item.get('exposed',False))
        if op=='advance':
            self.height=self.locks[p['order']]['height']+(5 if p['action']=='claim' else 36)
        if op in ('info','advance'):
            return dict(network=NETWORK,genesis=GENESIS,height=self.height)
        mode=('lock','claim','refund').index(p['action'])
        unpack=lambda k: bytes.fromhex(p[k])
        buyer,seller,platform=map(unpack,('buyerKey','sellerKey','platformKey'))
        secret=unpack('secret') if mode==1 else b''
        if mode==1: require(sha(secret)==unpack('secretHash'))
        terms=escrow(unpack('order'),buyer,seller,platform,unpack('secretHash'),70000,30000,1000,unpack('fileHash'),unpack('packageHash'),unpack('payeeKey'))
        if not mode:
            source=Source(sha(b'mock'+unpack('order')).hex(),0,5000000000,p2pk(buyer))
            outputs=[(101000,lock(terms)),(4999898000,lock(p2pk(buyer)))]
            expiry=0
        else:
            row=self.locks[p['order']]
            source=Source(row['txid'],0,101000,terms)
            outputs=[(70000,lock(p2pk(unpack('payeeKey')))),(30000,lock(p2pk(platform)))] if mode==1 else [(100000,lock(p2pk(buyer)))]
            expiry=row['height']+36 if mode==1 else 0
        tx=Tx([source],outputs,expiry=expiry)
        message=tx.message(0,mode,secret)
        if op=='prepare':
            return dict({k:v for k,v in p.items() if k!='secret'},genesis=GENESIS,sourceValue=source.value,
                        sourceTxid=source.txid,sourceIndex=0,redeem=source.redeem.hex(),mode=mode,expiry=expiry,
                        digest=message.hex(),fee=1000,rawUnsigned=tx.wire().hex())
        require(op=='submit' and unpack('digest')==message and verify(unpack('publicKey'),message,unpack('signature')))
        raw=tx.wire([tx.witness(0,unpack('publicKey'),unpack('signature'),mode,secret)])
        self.height+=1
        receipt=dict(network=NETWORK,genesis=GENESIS,txid=txid(raw),height=self.height,blockHash=sha(b'mock-block'+raw).hex())
        if not mode: self.locks[p['order']]=receipt
        if mode==1:
            self.locks[p['order']].update(state='claimed',exposed=True)
            receipt['secret']=secret.hex()
        elif mode==2:
            self.locks[p['order']].update(state='refunded',exposed=False)
        return receipt
