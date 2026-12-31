"""One isolated fast-v4 order. Real extension approvals, two databases, no public site."""
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory

from xchain.m2 import sdk
from xchain.m3 import credit, sdk as records
from xchain.review1.orders.check_node import isolated
from xchain.review1.orders.seller import Seller
from xchain.review1.wallet.acceptance import (buyer_form, check, count, message, profile,
                                              qa, receipt, refused)
from xchain.review1.wallet.relay import relay
from xchain.review1.wallet.seller_console import process


def log(case, **data):
    print(json.dumps(dict(case=case, **data), ensure_ascii=False), flush=True)


def check_out(rpc, txid, pos, dest, value):
    out = rpc('gettxout', txid, pos, False)
    check(out and out['confirmations'] > 0 and out['scriptPubKey']['hex'] == sdk.lock_hex(dest)
          and Decimal(str(out['value']))*100000000 == value, 'confirmed output')


def rebuild():
    # Independent interpreter, new SQLite file, no access to buyer secrets
    # through application arguments. Send back only the logical state digest.
    from xchain.m3.local import LocalNode
    root=Path(sys.argv[2])
    rpc=LocalNode(root/'node',int(sys.argv[3]))
    expected=json.load(sys.stdin)
    fresh=root/'rebuilt.db'
    check(not fresh.exists(), 'new rebuild path')
    with records.Client(rpc,fresh) as rebuilt:
        rebuilt.sync()
        view=rebuilt.snapshot()
        check(rebuilt.get(expected['paid'])['details']==expected['details'],'paid after rescan')
    owner=Seller(root/'ledger',expected['seller'],rpc,receipt=root/'independent'/'current.json')
    status=owner.tick(expected['source'])
    check(status['state']=='PAID' and status['spentAgain'] and
          status['settlement']==expected['settlement'],'separate seller process')
    print(sha256(json.dumps(view,sort_keys=True).encode()).hexdigest())


def exercise(root, browser, ext, rpc, port, seller, control):
    private, external = root/'ledger', root/'independent'/'current.json'
    external.parent.mkdir(mode=0o700)
    Seller.initialize(private, receipt=external)
    service = Seller(private, seller, rpc, receipt=external)
    password = secrets.token_hex(24)
    first, second = root/'one.db', root/'two.db'
    with profile(browser, root/'buyer', ext) as a, qa.guard(rpc,a.ext), \
            records.Client(rpc,first) as left, records.Client(rpc,second) as right:
        buyer = a.setup(password)
        log('buyer', browser=a.ctx.browser.version, worker=sha256((Path(ext)/'worker.js').read_bytes()).hexdigest())
        owners = [buyer]*3 + [seller.address]*2 + [control.address]*2
        sources = []
        miner = bytes.fromhex(sdk.lock_hex(buyer))
        for height in range(1,qa.FIRST_REWARD+len(owners)+500):
            i = height - qa.FIRST_REWARD
            script = miner
            if 0 <= i < len(owners):
                script = bytes.fromhex(sdk.lock_hex(owners[i]))
                sources.append(dict(txid=qa.txid(qa.coinbase(height,script)),vout=0,
                                    value=qa.REWARD,address=owners[i]))
            qa.mine(rpc,script)

        def confirm(tx, submitted=False):
            if not submitted:
                check(rpc('sendrawtransaction',tx['hex']) == tx['txid'], 'submission')
            check(tx['txid'] in rpc('getrawmempool'), 'mempool')
            qa.mine(rpc,miner,[bytes.fromhex(tx['hex'])])
            check(tx['txid'] not in rpc('getrawmempool'), 'block')

        def sync():
            left.sync()
            right.sync()
            check(left.snapshot() == right.snapshot(), 'two independent indexes')
            check(not left.snapshot()['rejected'], 'record rejected')

        def buyer_record(source, record):
            result = a.approve(dict(op='record',source=source,rate=1000,record=record))
            tx = result['transaction']
            check(records.verify_transaction(source,tx['envelope'],1000,tx['hex']), 'record signature')
            confirm(tx)
            return tx['txid']

        buyer_record(sources[0],credit.identity('a1'*32))
        confirm(records.build_record(seller,sources[3],credit.identity('a2'*32),1000))
        promise = records.build_record(seller,sources[4],credit.promise(buyer,'a3'*32,50000),1000)
        confirm(promise)
        sync()
        check(left.get(promise['txid'])['details']['amount']==50000,'promise accepted')
        log('registered', promise=promise['txid'], identities=2)
        # Pairing is available on the authorized site. Dashboard history and
        # approvals are private, including recovery of a dashboard-only order.
        a.origin('http://127.0.0.1:39569')
        a.immediate(dict(op='pair',source=sources[1],seller=seller.address,amount=10000000,
                         rate=1000,expectedHeight=rpc('getblockcount')+1,margin=6,pause=30),'INVALID')
        a.origin(qa.ORIGIN)
        for op in ('retrieve','approve','backup','pairContinue','confirmLatest'):
            a.immediate(dict(op=op),'INVALID')
        before = count(a.page)
        a.approve(dict(op='pay',source=sources[1],to=seller.address,amount=100000,rate=1000),
                  decision='cancel')
        check(count(a.page)==before and not rpc('getrawmempool'), 'cancelled payment')
        h = rpc('getblockcount')+1
        req = buyer_form(a,'pair',sources[1],seller.address,10000000,h)
        check(set(req)=={'lockPlan','refundPlan','buyerRefundShare','pause'},'refund request fields')
        incoming, answer = root/'request',root/'answer'
        incoming.write_text(json.dumps(req))
        process(service,'prepare',incoming,answer)
        response = json.loads(answer.read_bytes())
        page = a.page
        page.click('#sellerReply summary')
        page.set_input_files('#refundFile',str(answer))
        page.click('#seal')
        page.wait_for_selector('#result')
        bundle = json.loads(a.download('#download'))
        check(bundle['refund']==response,'identical refund')
        src = response['plan']['source']
        lock = src['txid']
        a.immediate(dict(op='recover',source=sources[1],step='pay'),'MISSING')
        check(not rpc('getrawmempool'), 'no implicit broadcast')
        a.immediate(dict(op='recover',source=sources[1],step='pair'),'MISSING')
        log('permissions',dashboardOnlyDenied=5,untrustedOriginDenied=True, cancelledWithoutSignature=True, webCouldRecoverParent=False)
        check(relay(rpc,bundle,'lock') == lock, 'guarded lock')
        confirm(bundle['transaction'], True)
        for _ in range(5):
            qa.mine(rpc,miner)
        sync()
        confirmations=rpc('gettxout',lock,0,False)['confirmations']
        check(confirmations==6, 'first payment height')
        check(not left.settlement(lock) and not right.settlement(lock) and
              not left.history(kind='paid'), 'no credit on lock')
        for amount in (20000,50000):
            item=buyer_form(a,'cumulative',src,seller.address,amount)
            check(item['transaction'] is None and
                  service.accept(item['plan'],item['share'],item['message'])['highest']==amount,'bid')
            check(not rpc('getrawmempool'), 'not signed by seller during delivery')
        check(service.freeze(src)['highest']==50000,'frozen')
        reply=message(a.page,'freeze',network=sdk.network,id=secrets.token_hex(12),
                      notice=service.freeze_request(src))
        service.acknowledge(src,**reply['result'])
        status=service.checkout(src)
        refused(lambda: service.checkout(src))
        with service.store.writer():
            tx=service.store.read(src)['claim']['transaction']
        check(status['claimId']==tx['txid'] and rpc('getrawmempool')==[tx['txid']], 'one claim')
        confirm(tx,True)
        settlement=service.tick(src)
        check(settlement['state']=='PAID' and not settlement['spentAgain'],'received')
        back=src['value']-tx['fee']-50000
        check_out(rpc,tx['txid'],0,seller.address,50000)
        check_out(rpc,tx['txid'],1,buyer,back)
        paid=buyer_record(sources[2],credit.paid(promise['txid'],tx['txid']))
        sync()
        fact=left.settlement(lock)
        check(fact['kind']=='partial' and fact['txid']==tx['txid'] and
              (fact['seller_amount'],fact['buyer_amount'])==(50000,back), 'partial')
        details=left.get(paid)['details']
        check(details['amount']==50000 and details['lock_txid']==lock and not details['amount_mismatch'],
              'paid statement')
        log('partial', lock=lock, height=h, confirmedAtBid=confirmations, bids=[20000,50000], onLockNoCredit=True,
            beforeCheckoutBroadcasts=0, repeatedCheckoutRejected=True, claim=tx['txid'],
            paidRecord=paid, indexes=2, principal=src['value'], fee=tx['fee'], buyer=back, seller=50000)
        archive,proof=receipt(a)
        page.click('#lock')
        spend=dict(txid=tx['txid'],vout=0,value=50000,address=seller.address)
        plan=sdk.payment(spend,control.address,10000,1000)
        spent=sdk.combine(plan,[sdk.sign_plan(seller,plan)])
        confirm(spent)
        spent_height=rpc('getblockcount')
        check(not rpc('gettxout',tx['txid'],0,False),'spent')

        # Separate SDK-only control identities, both with a pre-signed refund.
        expected={lock:'partial'}
        for i,kind in enumerate(('split','refund'),5):
            start=rpc('getblockcount')+1
            joint=sdk.joint_address(control.address,seller.address)
            parent=sdk.payment(sources[i],joint,10000000,1000)
            share=sdk.sign_plan(control,parent)
            raw=sdk.combine(parent,[share])
            coin=dict(parent['outputs'][0],txid=raw['txid'],vout=0)
            plan=sdk.refund(coin,control.address,1000,start)
            child=service.prepare(parent,plan,sdk.sign_plan(control,plan),pause=30)
            packet=dict(lockPlan=parent,lockShare=share,transaction=raw,refund=child,pause=30)
            check(relay(rpc,packet,'lock')==raw['txid'],'control lock')
            confirm(raw,True)
            for _ in range(5):
                qa.mine(rpc,miner)
            if kind=='split':
                plan=sdk.split(coin,1000)
                final=sdk.combine(plan,[sdk.sign_plan(w,plan) for w in (control,seller)])
                confirm(final)
            else:
                refused(lambda: relay(rpc,child,'refund'))
                while rpc('getblockcount') < plan['locktime']:
                    qa.mine(rpc,miner)
                final=child['transaction']
                check(relay(rpc,child,'refund')==final['txid'],'original refund')
                confirm(final,True)
                check(rpc('getblockcount')==plan['locktime']+1 and
                      service.tick(coin)['state']=='REFUNDED','refund height')
            expected[coin['txid']]=kind
            for pos,out in enumerate(plan['outputs']):
                check_out(rpc,final['txid'],pos,out['address'],out['value'])
            sync()
            view=left.settlement(coin['txid'])
            check(view['kind']==kind and view['txid']==final['txid'] and
                  view['buyer_amount']+view['seller_amount']+final['fee']==coin['value'],'control amounts')
            check(view['seller_amount']==0 if kind=='refund' else
                  abs(view['seller_amount']-view['buyer_amount'])<=1,'control recipients')
            check(not rpc('gettxout',coin['txid'],0,False),'unique spend')
            log(kind,lock=coin['txid'],txid=final['txid'],principal=coin['value'],fee=final['fee'],
                seller=view['seller_amount'],buyer=view['buyer_amount'],height=rpc('getblockcount'))
        while rpc('getblockcount')<spent_height+129:
            qa.mine(rpc,miner)
        del service
        restarted=Seller(private,seller.address,rpc,receipt=external)
        status=restarted.tick(src)
        check(status['state']=='PAID' and status['spentAgain'] and
              status['settlement']==settlement['settlement'],'durable paid')
        sync()
        snapshot=left.snapshot()
        check(len(snapshot['settlements'])==3 and
              {r['lock_txid']:r['kind'] for r in snapshot['settlements']}==expected and
              len(left.history(kind='paid'))==1 and left.settlement(lock)==fact,'unique results')
        log('after-spend', lock=lock, spent=spent['txid'], extraBlocks=rpc('getblockcount')-spent_height,
            restarted=status['state'],spentAgain=status['spentAgain'],historyCount=1)
    # Close both original indexes and the original browser before recovery.
    del restarted
    expected=dict(paid=paid,details=details,seller=seller.address,source=src,
                  settlement=settlement['settlement'])
    output=subprocess.check_output([sys.executable,'-B','-m','xchain.review3.joint.order',
                                    'rebuild',str(root),str(port)],text=True,
                                   input=json.dumps(expected),timeout=120).strip()
    check(output==sha256(json.dumps(snapshot,sort_keys=True).encode()).hexdigest(),'full rescan')
    with profile(browser,root/'restore',ext) as other, qa.guard(rpc,other.ext):
        check(other.setup(password,backup=archive)==buyer,'buyer after restore')
        p=other.page
        p.wait_for_selector('#readonly')
        p.fill('#serial',proof['serial'])
        p.fill('#fingerprint',proof['fingerprint'])
        p.check('#acknowledged')
        p.click('#enable')
        p.wait_for_selector('#payments')
        rows=message(p,'list')['result']['items']
        order=[r for r in rows if r['txid']==lock]
        check([r['amount'] for r in order if r['op']=='cumulative']==[20000,50000] and
              sum(r['op']=='sealed' for r in order)==1,'recovered exact order')
        check(not rpc('getrawmempool') and not rpc('getconnectioncount'),'no replay or peers')
        log('recovery', lock=lock, sameAddress=True, matchingOrder=True, newProfile=True,
            receiptVerified=True, originalIndexesClosed=True, emptyRebuildIdentical=True,
            independentProcess=True, snapshotSha256=output,
            peers=0, automaticBroadcasts=0)


def main():
    daemon=Path(os.environ['DAEMON']).resolve(strict=True)
    ext=str(Path(os.environ['EXTENSION']).resolve(strict=True))
    check(sdk.network=='xchain-pq-fast-v4','fast test only')
    with TemporaryDirectory(dir=os.environ['TMPDIR']) as folder, closing(sdk.create_wallet()) as seller, \
            closing(sdk.create_wallet()) as control, qa.sync_playwright() as browser:
        root=Path(folder).resolve()
        with isolated(daemon,root/'node') as (rpc,port):
            check(not rpc('getconnectioncount') and rpc('getblockhash',0)==sdk.genesis,'local identity')
            exercise(root,browser,ext,rpc,port,seller,control)
    log('complete',passed=True,daemon=sha256(daemon.read_bytes()).hexdigest(),
        network=sdk.network,field='没有数据',nodeStopped=True)


if __name__=='__main__':
    if len(sys.argv)==4 and sys.argv[1]=='rebuild':
        rebuild()
    else:
        main()
