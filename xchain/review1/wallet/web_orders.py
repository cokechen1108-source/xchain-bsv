"""Real Chrome, existing external runtime API, in-memory test identities and one fast-v4 node."""
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

from xchain.m2 import sdk
from xchain.m2.wallet import browser_qa as qa
from xchain.review1.orders.seller import Seller
from .acceptance import count, profile, refused, receipt, message
from .relay import relay


def approve(a, request, *terms, cancel=False):
    with a.ctx.expect_page() as opened:
        a.site.evaluate("q=>{window.reply=null; request(q).then(r=>window.reply=r)}", request)
    popup = opened.value
    popup.wait_for_selector('#approve:enabled')
    text = popup.inner_text('main')
    assert popup.inner_text('#origin') == qa.ORIGIN
    for term in (sdk.network, a.address, '合计手续费', *terms):
        assert str(term) in text, 'incomplete confirmation'
    with popup.expect_event('close'):
        popup.click('#cancel' if cancel else '#approve')
    a.site.wait_for_function('!!window.reply')
    reply = a.site.evaluate('window.reply')
    if cancel:
        assert reply == dict(ok=False, code='DENIED')
    else:
        assert reply.get('ok'), reply.get('code')
        return reply['result']


def expect(a, request, code, *, markers=0):
    before = count(a.page)
    reply = a.site.evaluate('q=>request(q)', request)
    assert reply.get('code') == code and 'result' not in reply, (code, reply.get('code'))
    assert count(a.page) == before + markers


def output(rpc, txid, index, address, amount):
    coin = rpc('gettxout', txid, index, False)
    assert coin['confirmations'] > 0 and coin['scriptPubKey']['hex'] == sdk.lock_hex(address)
    assert Decimal(str(coin['value'])) * 100_000_000 == amount


def run(root, browser, ext, rpc, owner):
    buyer_password = secrets.token_hex(22)
    seller = owner.address
    ledger = root/'ledger'
    ticket = root/'separate-receipt'
    Seller.initialize(ledger, receipt=ticket)
    service = Seller(ledger, owner, rpc, receipt=ticket)
    assert not rpc('getconnectioncount') and rpc('getblockhash', 0) == sdk.genesis
    rate = int(Decimal(str(rpc('getsettings')['minminingtxfee'])) * 100_000_000)
    assert rate == 1000
    with profile(browser, root/'buyer', ext) as a, qa.guard(rpc, a.ext):
        buyer = a.setup(buyer_password)
        lock = bytes.fromhex(sdk.lock_hex(buyer))
        for _ in range(qa.FIRST_REWARD+505):
            qa.mine(rpc, lock)
        def reward(i):
            txid = qa.txid(qa.coinbase(qa.FIRST_REWARD+i, lock))
            return dict(address=buyer, value=qa.REWARD, txid=txid, vout=0)

        direct = dict(op='pay', source=reward(3), amount=10, to=seller, rate=rate, version=1)
        for v in (2, 0, -1, '1', True):
            expect(a, dict(direct, version=v), 'VERSION')
        for invalid in (None, 0, 999):
            expect(a, dict(direct, rate=invalid), 'FEE_RATE')
        expect(a, {k:v for k,v in direct.items() if k!='rate'}, 'FEE_RATE')
        fee = sdk.quote(sdk.payment(reward(3), seller, 10, rate))['fee']
        for n in (1,9):
            for amount in (n, qa.REWARD-fee-n):
                expect(a, dict(direct, amount=amount), 'DUST')
        # Increasing the configured fee leaves just nine units. Never burn the dust.
        expect(a, dict(direct, rate=2000, amount=qa.REWARD-2*fee-9), 'DUST')
        ten = approve(a, direct, seller)
        assert ten['transaction']['fee'] == ten['transaction']['bytes'] == fee
        expect(a, direct, 'ALREADY_SIGNED')
        # Use the single-signature size for full payment, calculated by the SDK.
        full = fee - (9 + len(bytes.fromhex(sdk.lock_hex(buyer))))
        exact = approve(a, dict(direct, source=reward(4), amount=qa.REWARD-full), seller)
        assert len(exact['plan']['outputs']) == 1 and exact['transaction']['fee'] == full
        for part in (ten,exact):
            assert rpc('sendrawtransaction',part['transaction']['hex']) == part['transaction']['txid']
        qa.mine(rpc, lock, [bytes.fromhex(t['transaction']['hex']) for t in (ten,exact)])
        output(rpc, ten['transaction']['txid'], 0, seller, 10)
        h = rpc('getblockcount')+1
        req = dict(op='pair',source=reward(0),seller=seller,amount=10_000_001,
                   rate=rate,expectedHeight=h,margin=6,pause=30)
        a.origin('http://127.0.0.1:39569')
        expect(a, req, 'INVALID')
        a.origin(qa.ORIGIN)
        expect(a, dict(req, version=2), 'VERSION')
        for n in (1, 9):
            expect(a, dict(req, amount=n), 'DUST')
        approve(a, req, seller, '退款手续费', h+43, cancel=True)
        assert count(a.page)==2
        bundles = []
        for i in (0,1,2,5,6):
            request = dict(req,source=reward(i))
            offer = approve(a, request, seller, '退款手续费', h+43, '10,000,001')
            assert set(offer) == {'buyerRefundShare','refundPlan','lockPlan','pause'}
            refused(lambda:relay(rpc,offer,'lock'))
            assert not rpc('getrawmempool')
            if i==0:
                assert approve(a,request,'仅交出退款请求') == offer
                expect(a,dict(request,rate=2000),'ALREADY_SIGNED')
                expect(a,dict(request,amount=req['amount']+1),'ALREADY_SIGNED')
            response = service.prepare(offer['lockPlan'],offer['refundPlan'],offer['buyerRefundShare'])
            seal = dict(op='sealRefund',response=response)
            if i==0:
                a.origin(qa.OTHER)
                expect(a,seal,'MISSING')
                a.origin(qa.ORIGIN)
                for k,v in [('version',2),('sequence',0xffffffff),('locktime',0),('rate',2000)]:
                    bad = dict(response,plan=dict(response['plan'],**{k:v}))
                    expect(a,dict(seal,response=bad),'REFUND')
            package = approve(a,seal,seller,'完整订单包')
            assert package['refund']==response and not rpc('getrawmempool')
            assert package['transaction']['hex'].startswith('01000000')
            assert package['transaction']['fee']==package['transaction']['bytes']
            bundles.append(package)
        assert count(a.page)==2+8*len(bundles)
        archive,proof=receipt(a)
        a.page.click('#lock')

    recovery=dict(op='recover',step='pair',source=req['source'])
    with profile(browser, root/'replacement', ext) as a, qa.guard(rpc, a.ext):
        assert a.setup(buyer_password,backup=archive)==buyer
        assert message(a.page,'state')['result']['readonly']
        assert not message(a.page,'confirmLatest',serial=proof['serial'],acknowledged=True)['ok']
        a.page.fill('#serial',proof['serial'])
        a.page.fill('#fingerprint',proof['fingerprint'])
        a.page.check('#acknowledged')
        a.page.click('#enable')
        a.page.wait_for_selector('#payments')
        assert approve(a, recovery,'完整订单包') == bundles[0]
        assert approve(a, req,'完整订单包') == bundles[0] and count(a.page)==2+8*len(bundles)
        a.origin(qa.OTHER)
        expect(a,recovery,'MISSING')
        a.origin(qa.ORIGIN)
        assert not rpc('getrawmempool')
        sources=[b['refund']['plan']['source'] for b in bundles]
        pay=dict(op='cumulative',source=sources[0],amount=20_000,rate=rate,seller=seller)
        prop=dict(op='proportional',source=sources[1],sellerBps=3333,rate=rate,seller=seller)
        for bundle in bundles:
            assert relay(rpc,bundle,'lock')==bundle['transaction']['txid']
        expect(a,pay,'UNCONFIRMED')
        qa.mine(rpc,lock,[bytes.fromhex(b['transaction']['hex']) for b in bundles])
        assert rpc('getblockcount')==h
        for _ in range(4):
            qa.mine(rpc,lock)
        expect(a,pay,'UNCONFIRMED')
        expect(a,prop,'UNCONFIRMED')
        qa.mine(rpc,lock)
        assert rpc('gettxout',sources[0]['txid'],0,True)['confirmations']==6
        def state(i):
            return a.immediate(dict(op='orderStatus',lockId=sources[i]['txid']))
        dev=a.immediate(dict(op='device',lockId=sources[0]['txid']))
        assert service.register_device(sources[0],dev['message'])['device']==1
        page=a.page
        page.click('#settlement summary')
        page.wait_for_selector('#chosenOrder option',state='attached')
        assert len(page.locator('#chosenOrder option').all())==len(bundles)
        assert '钱包撤不回来' in page.inner_text('#settlement')
        page.click('#settlement summary')
        for amt in (20_000,50_000):
            half = approve(a,dict(pay,amount=amt),seller,format(amt,','),'钱包撤不回来')
            assert half['transaction'] is None
            if amt==20_000:  # final payment is still in transit
                assert service.accept(half['plan'],half['share'],half['message'])['highest']==amt
            assert not rpc('getrawmempool')
        assert approve(a,dict(op='recover',step='cumulative',amount=50000,source=sources[0]),
                       '取回原买家签字')==half
        expect(a,pay,'AMOUNT')
        expect(a,dict(pay,amount=50000),'AMOUNT')
        expect(a,dict(prop,version=2),'VERSION')
        expect(a,dict(prop,sellerBps=0),'INVALID')
        approve(a,prop,seller,'余数归买家','不会删除原退款单',cancel=True)
        split=approve(a,prop,seller,'3333 / 10000','余数归买家','不会删除原退款单')
        assert split['transaction'] is None and not rpc('getrawmempool') and state(1)['state']=='split'
        assert approve(a,dict(op='resumeSplit',lockId=sources[1]['txid']),'交接原单')==split
        assert approve(a,dict(op='resumePayment',lockId=sources[0]['txid']),'交接原单')==half
        plan,share=split['plan'],split['share']
        assert approve(a,dict(op='recover',step='proportional',source=sources[1],sellerBps=3333,
                              rate=rate),'取回原买家签字')==split
        expect(a,prop,'ALREADY_SIGNED')
        expect(a,dict(prop,sellerBps=3334),'FROZEN')
        refused(lambda:sdk.combine(plan,[share]))
        for changed in (sdk.proportional(sources[1],buyer,3334,rate),
                        sdk.proportional(sources[1],buyer,3333,2000),dict(plan,version=2)):
            refused(lambda:service.preview_split(changed,share,frozen=split['message']))
        refused(lambda:service.preview_split(plan,share))
        preview=service.preview_split(plan,share,frozen=split['message'])
        refused(lambda:service.split(plan,share,confirmation='',frozen=split['message']))
        page=a.page
        page.select_option('#mode','proportional')
        assert page.input_value('#bps')==''
        for field,value in dict(txid=sources[2]['txid'],vout=0,value=req['amount'],
                                other=seller,rate=rate,bps=4000).items():
            page.fill('#'+field,str(value))
        local=a.approve(dict(source=sources[2]),dashboard=True)
        assert local['transaction'] is None and local['plan']['sellerBps']==4000
        refused(lambda:service.preview_split(local['plan'],share,frozen=local['message']))
        refused(lambda:service.split(local['plan'],local['share'],confirmation=None,frozen=local['message']))
        only=service.preview_refund_only(sources[2])
        pending=service.refund_only(sources[2],confirmation=only['confirmation'])
        assert pending['state']=='REFUND_ONLY' and not pending['refundAgreed']
        assert not service.tick(sources[2])['refundAgreed']
        refused(lambda:service.checkout(sources[2]))
        seller_note=service.refund_message(sources[2])
        assert Seller(ledger,seller,rpc,receipt=ticket).refund_message(sources[2])==seller_note
        decision=approve(a,dict(op='refundOnly',notice=seller_note),'钱包撤不回来')
        assert service.confirm_refund(sources[2],decision['message'])['refundAgreed']
        refused(lambda:service.preview_split(local['plan'],local['share'],frozen=local['message']))
        assert state(2)['state']=='agreed'
        for i in (3,4):
            bid=approve(a,dict(pay,source=sources[i]),'钱包撤不回来')
            service.accept(bid['plan'],bid['share'],bid['message'])
        # Switch while the seller waits for a freeze reply.
        service.freeze(sources[3])
        old=a.immediate(dict(op='freeze',notice=service.freeze_request(sources[3])))
        ask=approve(a,dict(op='refundRequest',lockId=sources[3]['txid']),'钱包撤不回来')
        assert state(3)['state']=='requested'
        expect(a,dict(pay,source=sources[3],amount=60000),'FROZEN')
        only=service.preview_refund_only(sources[3])
        assert service.refund_only(sources[3],confirmation=only['confirmation'],
                                   request=ask['message'])['refundAgreed']
        refused(lambda:service.acknowledge(sources[3],**old))
        refused(lambda:service.checkout(sources[3]))
        back=approve(a,dict(op='refundOnly',notice=service.refund_message(sources[3])),'钱包撤不回来')
        assert service.confirm_refund(sources[3],**back)['refundAgreed']
        assert state(3)['state']=='agreed'
        service.freeze(sources[0])
        initial=service.freeze_request(sources[0])
        assert initial['amount']==20000 and not service.tick(sources[0])['claimId']
        refused(lambda:service.checkout(sources[0]))
        for bad in (dict(initial,network='wrong'),dict(initial,genesis='00'*32),
                    dict(initial,lockId=sources[1]['txid']),dict(initial,amount=50000),
                    dict(initial,kind='payment')):
            expect(a,dict(op='freeze',notice=bad),'ORDER')
        # The active approval must not race a valid incoming freeze.
        with a.ctx.expect_page() as win:
            a.site.evaluate('q=>{window.pendingBid=null;request(q).then(r=>window.pendingBid=r)}',dict(pay,amount=60000))
        win.value.wait_for_selector('#approve:enabled')
        higher=a.site.evaluate('q=>request(q)',dict(op='freeze',notice=initial))['result']
        a.site.wait_for_function('!!window.pendingBid')
        assert a.site.evaluate('window.pendingBid.code')=='FROZEN'
        assert higher['higher']==half and state(0)['state']=='higher'
        assert service.acknowledge(sources[0],**higher)['highest']==50000
        final=service.freeze_request(sources[0])
        assert final['amount']==50000 and final!=initial
        ack=a.immediate(dict(op='freeze',notice=final))
        serial=count(page)
        assert a.immediate(dict(op='freeze',notice=final))==ack and count(page)==serial
        assert state(0)['state']=='ack' and state(0).get('claimId') is None
        assert not Seller(ledger,owner,rpc,receipt=ticket).tick(sources[0])['claimId']
        expect(a,dict(pay,amount=60000),'FROZEN')
        check_form=message(page,'request',request=dict(pay,network=sdk.network,id=secrets.token_hex(12),amount=60000))
        assert check_form.get('code')=='FROZEN'
        history,latest=receipt(a)
        assert latest['fingerprint'].encode() not in history and not rpc('getrawmempool')
        with profile(browser,root/'snapshot',ext) as copy:
            assert copy.setup(buyer_password,backup=history)==buyer
            assert count(copy.page)==serial and message(copy.page,'state')['result']['readonly']
            assert [row['state'] for row in message(copy.page,'orders')['result']]==[
                'ack','split','agreed','agreed','open']
            assert count(copy.page)==serial and not rpc('getrawmempool')
        assert service.acknowledge(sources[0],**ack)['state']=='ACKED'
        # Interrupt before the first send. The persisted seller notice must
        # block the buyer even though the node still sees an unspent input.
        def disconnected(method,*args):
            if method=='sendrawtransaction':
                raise TimeoutError()
            return rpc(method,*args)
        first=Seller(ledger,owner,disconnected,receipt=ticket)
        assert first.freeze_request(sources[0])==final
        paid=first.checkout(sources[0])
        assert paid['state']=='RETRY' and not rpc('getrawmempool')
        settled=service.split(plan,share,confirmation=preview['confirmation'],frozen=split['message'])
        refused(lambda:service.checkout(sources[0]))
        refused(lambda:service.split(plan,share,confirmation=preview['confirmation'],frozen=split['message']))
        refused(lambda:service.preview_refund_only(sources[0]))
        assert service.status(sources[0])['claimId']==paid['claimId']
        expect(a,dict(pay,amount=60000),'FROZEN')
        note=service.closure(sources[0])
        expect(a,dict(op='closure',notice=dict(note,claimId='00'*32)),'ORDER')
        assert a.immediate(dict(op='closure',notice=note))=={'closed':True}
        assert rpc('gettxout',sources[0]['txid'],0,True)
        expect(a,dict(pay,amount=60000),'SETTLED')
        replay=Seller(ledger,seller,rpc,receipt=ticket).tick(sources[0])
        assert replay['claimId']==paid['claimId'] and replay['state']=='SENT'
        expect(a,dict(prop,sellerBps=3334),'FROZEN')
        a.immediate(dict(op='closure',notice=service.closure(sources[1])))
        ids=[paid['claimId'],settled['claimId']]
        assert set(ids)==set(rpc('getrawmempool'))
        wires=[bytes.fromhex(rpc('getrawtransaction',txid,False)) for txid in ids]
        assert all(wire[:4]==bytes.fromhex('01000000') for wire in wires)
        qa.mine(rpc,lock,wires)
        output(rpc,ids[0],0,seller,50000)
        net=req['amount']-len(wires[1])
        part=net*3333//10000
        assert preview['fee']==len(wires[1])
        output(rpc,ids[1],0,buyer,net-part)
        output(rpc,ids[1],1,seller,part)
        assert [service.tick(s)['state'] for s in sources[:2]]==['PAID','SPLIT']
        expect(a,dict(prop,sellerBps=6000),'SETTLED')
        a.page.click('#lock')
        assert a.setup(buyer_password,unlock=True)==buyer
        expect(a,dict(pay,amount=60001),'SETTLED')
        expect(a,dict(prop,sellerBps=6001),'SETTLED')
        saved=approve(a,dict(op='recover',step='sealed',source=sources[2]),'完整退款单')
        assert saved==bundles[2]['refund']
        refused(lambda:relay(rpc,saved,'refund'))
        assert not message(page,'inspectRefund',receipt=saved)['ok']
        while rpc('getblockcount')<h+26:
            qa.mine(rpc,lock)
        assert service.tick(sources[4])['phase']=='FROZEN'
        assert state(4)['state']=='paused' and state(4)['deadline']==h+31
        expect(a,dict(prop,source=sources[4],sellerBps=4500),'PAUSED')
        assert service.freeze_request(sources[4])['amount']==20000
        assert state(2)['state']==state(3)['state']=='agreed'
        expect(a,dict(prop,source=sources[2],sellerBps=4001),'FROZEN')
        while rpc('getblockcount')<h+31:
            qa.mine(rpc,lock)
        assert service.tick(sources[4])['claimId'] is None
        refused(lambda:service.checkout(sources[4]))
        expect(a,dict(prop,source=sources[4],sellerBps=4001),'PAUSED')
        while rpc('getblockcount')<h+42:
            qa.mine(rpc,lock)
        for bundle in bundles[:2]:
            refused(lambda:relay(rpc,bundle,'refund'))
        records=[service.refund_copy(s) for s in sources[2:]]
        assert saved==records[0]
        invalid=dict(saved,plan=dict(saved['plan'],buyer=seller))
        assert not message(page,'inspectRefund',receipt=invalid)['ok']
        # A separate device has no signing authority. Only the original child can leave.
        with profile(browser,root/'readonly',ext) as lost:
            assert lost.setup(buyer_password,backup=history)==buyer
            assert message(lost.page,'state')['result']['readonly']
            before=count(lost.page)
            lost.page.get_by_text('只取回退款（只读也可用）',exact=True).click()
            lost.page.set_input_files('#originalRefund',dict(name='original.json',mimeType='application/json',
                                        buffer=json.dumps(saved).encode()))
            assert json.loads(lost.download('#takeRefund'))==saved
            assert not message(lost.page,'inspectRefund',receipt=invalid)['ok']
            for rec in records:
                assert message(lost.page,'inspectRefund',receipt=rec)['result']['txid']==rec['transaction']['txid']
            assert count(lost.page)==before and not rpc('getrawmempool')
        refused(lambda:relay(rpc,saved,'refund',expected_buyer=seller))
        refunds=[relay(rpc,r,'refund',expected_buyer=buyer) for r in records]
        refund=refunds[0]
        qa.mine(rpc,lock,[bytes.fromhex(r['transaction']['hex']) for r in records])
        assert rpc('getblockcount')==h+43
        for s,txid,rec in zip(sources[2:],refunds,records):
            assert service.tick(s)['state']=='REFUNDED'
            output(rpc,txid,0,buyer,req['amount']-rec['transaction']['fee'])
            refused(lambda:relay(rpc,rec,'refund'))
        assert not rpc('getconnectioncount') and not rpc('getrawmempool')
        return dict(network=sdk.network,genesis=sdk.genesis,peers=0,ratePerKB=rate,chrome=a.ctx.browser.version,
                    workerSha256=sha256((Path(ext)/'worker.js').read_bytes()).hexdigest(),
                    direct=dict(tenConfirmed=True, exactNoChange=True, refusedDust=[1,9], higherFeeDustRejected=True),
                    blocked=['wrong origin','other authorized origin','missing rate','version 2','tampered refund',
                             'low or equal bid','changed split','one signature','duplicate checkout','past deadline'],
                    restoredOriginal=True,locks=[s['txid'] for s in sources],H=h,deadline=h+31,F=h+43,
                    blockedConfirmations=[0,5],approvedConfirmations=6,
                    payment=dict(txid=ids[0],highest=50000),split=dict(txid=ids[1],sellerBps=3333,
                    seller=part,buyer=net-part,fee=len(wires[1]),locked=req['amount']),
                    refusedSplitRefund=dict(txid=refund,buyer=req['amount']-saved['transaction']['fee']),
                    refundTxids=dict(seller=refunds[0],buyer=refunds[1],noAck=refunds[2]),
                    refundOnlyDashboard=True,verifiedDevice=dev['message']['device'],savedStates=['ack','split','agreed','agreed','open'],
                    higherReconciled=[initial['amount'],final['amount']],duplicateAckNoWrite=True,
                    preemptedOpenApproval=True,automaticFreeze=h+26,readonlyRefunds=len(records),
                    noCheckoutWithoutAck=True,lateAckAfterRefundBlocked=True,conflictsStopped=True,sellerNoticeBeforePool=True,simulatedFirstSendTimeout=True,
                    restartedWithoutSigningKey=True,manualSplitNoDefault=True,explicitRefundOnly=True)


if __name__=='__main__':
    assert sdk.network=='xchain-pq-fast-v4'
    ext = str(Path(os.environ['EXTENSION']).resolve(strict=True))
    daemon = Path(os.environ['DAEMON']).resolve(strict=True)
    key = sdk.create_wallet()
    try:
        with TemporaryDirectory(dir=os.environ['TMPDIR']) as tmp, qa.sync_playwright() as browser:
            root=Path(tmp).resolve()
            with qa.node(daemon,root/'node',minfee='0.00001000') as rpc:
                result=run(root,browser,ext,rpc,key)
    finally:
        sdk.destroy_wallet(key)
    print(json.dumps(dict(result, passed=True,stopped=True,
                          daemonSha256=sha256(daemon.read_bytes()).hexdigest()),indent=2))
