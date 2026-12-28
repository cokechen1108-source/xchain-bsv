"""Recompute the two browser orders from both local, linear, test-only block files.
Only data in a QA run directory is read. No key material or witnesses are exported.
"""
import json
from pathlib import Path
import sys
from light import Headers,require
from tx import txid,GENESIS,NETWORK,lock
from r8_terms import FEE,validate_price
from identity import parse_block

def straight_chain(path):
    headers=Headers()
    rows={}
    prev='00'*32
    unspent={}
    with path.open('rb') as f:
        while True:
            frame=f.read(8)
            if not frame or frame==bytes(8): break
            require(frame[:4]==bytes.fromhex('3ee1216b'),'local v2 frames only')
            length=int.from_bytes(frame[4:],'little')
            require(80<length<=33_000_000,'block length')
            body=f.read(length)
            headers.add(body[:80])
            digest=txid(body[:80])
            parent,txs=parse_block(body,digest)
            require(parent==prev,'expected a single straight chain')
            prev=digest
            for tx in txs:
                tid=tx['txid']
                require(tid not in rows,'duplicate')
                for ref in tx['inputs']: require(unspent.pop(ref,None),'missing or repeated input')
                for i,out in enumerate(tx['outputs']):
                    if out[0]: unspent[tid+':'+str(i)]=out
                rows[tid]=(len(headers.chain)-1,digest,tx)
    return rows,unspent,prev

def payment(keyhash):
    return lock(bytes([1])+bytes.fromhex(keyhash)).hex()

def run(directory):
    report=json.loads((directory/'report.json').read_text())
    require(report['passed'] and report['mode']=='node' and report['genesis']==GENESIS,'expected a verified run')
    snapshots=[straight_chain(path) for path in sorted(directory.glob('dual-*/*/'+NETWORK+'/blocks/blk00000.dat'))]
    require(len(snapshots)==2 and snapshots[0]==snapshots[1],'independent ledger mismatch')
    rows,unspent,tip=snapshots[0]
    receipts=[r for r in report['events'] if r['phase']=='receipt']
    require(len(receipts)==4 and len(report['proofs'])==2,'two orders required')
    result=[]
    for proof in report['proofs']:
        funding,settlement=[r for r in receipts if r['order']==proof['order']]
        require(proof['lock']==funding['txid'] and settlement['action']==proof['outcome'],'order binding')
        for r in (funding,settlement):
            require(rows[r['txid']][:2]==(r['height'],r['blockHash']),'receipt mismatch')
        ft,st=[rows[r['txid']][2] for r in (funding,settlement)]
        buyer=payment(proof['buyer'])
        seller=payment(proof['sellerIncome'])
        amount,seller_net,commission=validate_price(proof)
        platform=payment(proof['platform'])
        require(len({seller,platform,buyer,payment(proof['sellerClaim'])})==4,'key separation')
        require(len(ft['inputs'])==1 and ft['inputs'][0].endswith(':0'),'funding source')
        origin=rows[ft['inputs'][0].split(':')[0]][2]
        change=5000000000-amount-2*FEE
        require(origin['outputs']==[[5000000000,buyer]] and len(ft['outputs'])==3 and ft['outputs'][0][0]==amount+FEE and
                unspent[ft['txid']+':1']==[change,buyer],'funding balance')
        require(st['inputs']==[ft['txid']+':0'] and ft['txid']+':0' not in unspent,'wrong spend')
        age=settlement['height']-funding['height']
        final=[unspent[st['txid']+':'+str(i)] for i in range(len(st['outputs'])-1)]
        claim=proof['outcome']=='claim'
        if claim:
            require(6<=age<=36 and len(final)==2 and final==[[seller_net,seller],[commission,platform]],'split')
        else:
            require(age>=37 and final==[[amount,buyer]],'refund')
        delta=change+(0 if claim else amount)-5000000000
        require(delta+(amount if claim else 0)+2*FEE==0,'unbalanced')
        result.append(dict(outcome=proof['outcome'],lock=funding['height'],settled=settlement['height'],
                           buyer_delta=delta,amount=amount,seller_delta=seller_net if claim else 0,
                           platform_delta=commission if claim else 0,fees=2*FEE))
    return dict(nodes=len(snapshots),tip=tip,transactions=len(rows),orders=result)
if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1])),indent=2))
