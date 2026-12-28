"""Ephemeral, local-only browser/BSV integration test harness. Not a payment service."""
from contextlib import ExitStack
from pathlib import Path
from threading import RLock
import tempfile
import re

import localnet as net
from tx import NETWORK,GENESIS,Tx,Source,escrow,lock,p2pk,txid,sha,hash256
from pq import Key,verify
from light import Headers,proof,require

class Bridge:
    def __init__(self,daemon,work):
        self.daemon=Path(daemon)
        self.work=Path(work)
        self.stack=ExitStack()
        self.guard=RLock()
        self.funding={}
        self.orders={}
        self.headers=Headers()
        self.reward=lock(p2pk(Key().public))

    def __enter__(self):
        self.work.mkdir(parents=True,exist_ok=True)
        root=Path(tempfile.mkdtemp(dir=self.work,prefix="dual-"))
        try:
            self.node,self.peer=[self.stack.enter_context(net.running(self.daemon,root/id)) for id in ('miner','receiver')]
            self.headers.add(bytes.fromhex(self.peer('getblockheader',GENESIS,False)))
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self,*args): return self.stack.__exit__(*args)

    def height(self):
        height=self.node('getblockcount')
        require(height==len(self.headers.chain)-1 and
                self.peer('getbestblockhash')==self.node('getbestblockhash')==hash256(self.headers.chain[-1])[::-1].hex(),
                'chain diverged')
        return height

    def mine(self,recipient=None,tx=None):
        recipient=recipient or self.reward
        digest,raw=net.mine(self.node,recipient,[tx] if tx else [])
        require(self.peer('submitblock',raw) is None,'receiver rejected')
        block_id=digest[::-1].hex()
        self.headers.add(bytes.fromhex(self.peer('getblockheader',block_id,False)))
        if tx:
            body=bytes.fromhex(self.peer('getblock',block_id,0))
            height=len(self.headers.chain)-1
            cb=net.coinbase(height,recipient)
            require(body[80:81]==b'\x02' and body[81:81+len(cb)]==cb and body[81+len(cb):]==tx,'block body')
            return body[81+len(cb):],proof([txid(cb),txid(tx)],1)

    def fund(self,order,buyer):
        if order not in self.funding:
            n=self.height()+1
            r=p2pk(buyer)
            self.mine(lock(r))
            for _ in range(99): self.mine()
            self.funding[order]=Source(txid(net.coinbase(n,lock(r))),0,5000000000,r)
        source=self.funding[order]
        require(source.redeem==p2pk(buyer),'changed buyer')
        return source

    def handle(self,op,payload):
        with self.guard:
            return self._handle(op,payload)

    def _handle(self,op,p):
        require(op in ('info','advance','prepare','submit','status'),'invalid method')
        if op=='info': return dict(network=NETWORK,genesis=GENESIS,height=self.height())
        def unpack(k,n=32):
            require(isinstance(p.get(k),str) and re.fullmatch('[0-9a-f]{%d}'%(n*2),p[k]),'invalid '+k)
            return bytes.fromhex(p[k])
        order=unpack('order')
        row=self.orders.get(order)
        if op=='status':
            require(row,'unknown order')
            height=self.height()
            receipt=row.get('settlement',row)
            for check in (row,receipt):
                if height<check['height'] or check['blockHash']!=self.peer('getblockhash',check['height']):
                    row['review']=True
            if not row['spent'] and self.peer('gettxout',row['txid'],0) is None:
                row['review']=True
            state=row.get('state','locked')
            if row.get('review'):
                state='disclosed-review' if row.get('exposed') else 'reorg-review'
            return dict(network=NETWORK,genesis=GENESIS,height=height,state=state,exposed=row.get('exposed',False))
        action=p['action']
        require(action in ('lock','claim','refund'),'bad action')
        require(not row or not row.get('review'),'review required')
        require(not row or not row.get('spent'),'closed order')
        if op=='advance':
            require(row and action!='lock','no lock')
            goal=row['height']+(5 if action=='claim' else 36)
            while self.height()<goal: self.mine()
            return self._handle('info',{})
        require(p['network']==NETWORK and p['amount']==100000 and p['payouts']==[70000,30000],'wrong terms')
        mode=('lock','claim','refund').index(action)
        buyer,seller,platform,payee,public=[unpack(k,1312) for k in ('buyerKey','sellerKey','platformKey','payeeKey','publicKey')]
        require(public==(seller if mode==1 else buyer),'signer')
        secret=unpack('secret') if mode==1 else b''
        if mode==1: require(sha(secret)==unpack('secretHash'),'secret fingerprint')
        terms=escrow(order,buyer,seller,platform,unpack('secretHash'),70000,30000,1000,unpack('fileHash'),unpack('packageHash'),payee)
        expiry=0
        if mode==0:
            require(not row and (op=='prepare' or order in self.funding),'duplicate lock')
            source=self.fund(order,buyer)
            outputs=[(101000,lock(terms)),(4999898000,lock(p2pk(buyer)))]
        else:
            require(row and row['lock']==terms and self.peer('getblockhash',row['height'])==row['blockHash'],'wrong order')
            age=self.height()+1-row['height']
            require(6<=age<=36 if mode==1 else age>=37,'outside settlement window')
            source=Source(row['txid'],0,101000,terms)
            outputs=[(70000,lock(p2pk(payee))),(30000,lock(p2pk(platform)))] if mode==1 else [(100000,lock(p2pk(buyer)))]
            if mode==1: expiry=row['height']+36
        tx=Tx([source],outputs,expiry)
        msg=tx.message(0,mode,secret)
        if op=='prepare':
            return dict({k:v for k,v in p.items() if k!='secret'},genesis=GENESIS,sourceValue=source.value,
                        sourceTxid=source.txid,sourceIndex=0,redeem=source.redeem.hex(),mode=mode,expiry=expiry,
                        digest=msg.hex(),fee=1000,rawUnsigned=tx.wire().hex())
        sig=unpack('signature',2420)
        require(unpack('digest',len(msg))==msg and verify(public,msg,sig),'wallet signature')
        wire=tx.wire([tx.witness(0,public,sig,mode,secret)])
        expected=txid(wire)
        # Disclosure starts at broadcast, even when submission is interrupted.
        if mode==1:
            row.update(exposed=True,review=True)
        require(self.node('sendrawtransaction',wire.hex())==expected and expected in self.node('getrawmempool'),'pool reject')
        received,path=self.mine(tx=wire)
        h=self.height()
        for i,(amount,script) in enumerate(outputs):
            self.headers.receipt(received,h,1,2,path,i,amount,script)
            require(self.peer('gettxout',expected,i)['scriptPubKey']['hex']==script.hex(),'wrong lock')
        require(self.peer('gettxout',source.txid,0) is None,'source still spendable')
        result=dict(network=NETWORK,genesis=GENESIS,txid=expected,height=h,blockHash=self.peer('getbestblockhash'))
        if mode==0:
            self.orders[order]=dict(result,lock=terms,spent=False)
        else:
            row.update(spent=True,settlement=dict(result),state='claimed' if mode==1 else 'refunded',review=False)
            if mode==1:
                end=41+(1 if received[41]<253 else 3)+len(tx.witness(0,public,sig,mode,secret))
                require(received[end-32:end]==secret,'missing disclosure')
                result['secret']=received[end-32:end].hex()
        return result
