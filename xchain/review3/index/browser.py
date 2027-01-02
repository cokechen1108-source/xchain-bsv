"""R8 browser boundary cases. Fresh test profiles, role wallets and fast nodes."""
import argparse
from pathlib import Path
from unittest.mock import patch
from xchain.m2 import sdk as pay
from xchain.m4.r8 import browser_qa as qa
from xchain.m4.r8.session import RATE, REWARD, coinbase, mine, txid, wait_tip
import accept


def exercise(root,market,seller,buyer):
    assert pay.network=='xchain-pq-fast-v4' and __debug__
    original = qa.fixture(root,2)
    audit=buyer.audit
    for n,price in enumerate((10,900001),1):
        if n==2:
            seller.plain('next',1)
        for actor in (seller,buyer):
            if n==1:
                actor.page.goto(actor.origin+'/')
            actor.sign(market,'connect',n)
        seller.sign(market,'identity',n)
        buyer.sign(market,'identity',n)
        if n==2:
            # A separate test wallet sends the exact boundary amount to the
            # browser wallet. No extraction of browser secrets or signatures.
            with market.lock:
                external = pay.create_wallet()
                try:
                    lock=bytes.fromhex(pay.lock_hex(external.address))
                    h=market.height+1
                    mine(market.primary,lock)
                    for _ in range(500):
                        tip=mine(market.primary,market.locking)
                    wait_tip((market.replica,),tip)
                    src=dict(txid=txid(coinbase(h,lock)),vout=0,address=external.address,value=REWARD)
                    plan=pay.payment(src,buyer.address,900527,RATE)
                    funding=pay.combine(plan,[pay.sign_plan(external,plan)])
                    assert market.primary('sendrawtransaction',funding['hex'])==funding['txid']
                    tip=mine(market.primary,market.locking,[bytes.fromhex(funding['hex'])])
                    wait_tip((market.replica,),tip)
                    market.observe()
                    market.sources['buyer']=market.idx.source(buyer.address,funding['txid'],0)
                    assert market.sources['buyer']['value']==900527 and not market.halted
                finally:
                    external.close()
        seller.ready('file')
        seller.page.set_input_files('#file',original)
        seller.page.fill('#title','测试边界')
        if n==1:
            seller.page.fill('#price','9')
            before=(len(seller.windows),len(market.history),market.tip)
            seller.plain('catalog',n,'error')
            assert '最低' in seller.page.inner_text('#error')
            assert before==(len(seller.windows),len(market.history),market.tip) and market.packet is None
            audit.add('price-9',windows=0,charges=0)
        seller.page.fill('#price',str(price))
        seller.sign(market,'catalog',n)
        seller.sign(market,'promise',n)
        buyer.plain('verify',n)
        if n==2:
            buyer.ready('fees')
            assert buyer.page.is_hidden('#pay') and '没有找零' in buyer.page.inner_text('#guide')
            assert buyer.pay_requests==['intent','submit']
            buyer.page.fill('#feeTx',market.sources['seller']['txid'])
            buyer.plain('fees',n,'error')
            assert '本人' in buyer.page.inner_text('#error') and buyer.page.is_hidden('#pay')
            reserve=txid(coinbase(7,market.locking))
            buyer.page.fill('#feeTx',reserve)
            buyer.plain('fees',n)
            assert market.reserve['txid']==reserve
            audit.add('choose-source',owner_checked=True,other_refused=True,no_change=True)
        buyer.sign(market,'pay',n)
        if n==2:
            assert market.sources['buyer']['txid']==reserve
            assert market.idx.lookup(market.ids['pay'],1) is None
            # Interrupt the record submission and check what the user sees.
            before=buyer.pay_requests.copy()
            buyer.page.evaluate("""()=>{
                const original=window.fetch
                window.fetch=async (url,init)=>{
                    if(url==='/api'){
                        const q=JSON.parse(init.body)
                        if(q.action==='submit' && q.step==='paid')throw Error('测试记录中断')
                    }
                    return original(url,init)
                }
            }""")
            buyer.sign(market,'paid',n,drop=True)
            assert '直付已确认' in buyer.page.inner_text('#stage')
            assert market.ids['pay'] in buyer.page.inner_text('#details')
            assert buyer.page.is_hidden('#pay') and buyer.pay_requests==before
            audit.add('record-interruption',confirmed_visible=True,repeated_payments=0)
            buyer.reload('recover-paid','recover')
            buyer.sign(market,'paid',n,button='recover')
        else:
            buyer.sign(market,'paid',n)
        buyer.ready('evidence')
        buyer.page.fill('#evidence','演示用合成异议记录')
        buyer.sign(market,'fraud',n)
        assert market.idx.get(market.ids['paid'])['details']['amount']==price
        assert buyer.pay_requests==['intent','submit']*n and not market.halted
        audit.add('boundary-complete',order=n,price=price,payments=1,receipt=True,review=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('daemon','web','extension','chrome','scratch','out'):
        parser.add_argument('--'+name,required=True,type=Path)
    # Only the synthetic block timestamps need a longer starting history.
    with patch.object(qa,'exercise',exercise), patch.object(accept,'EPOCH',accept.EPOCH-120*360):
        qa.run(parser.parse_args())
