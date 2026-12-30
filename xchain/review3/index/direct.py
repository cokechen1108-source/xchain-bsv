"""Two isolated nodes and fresh SDK identities. No browser or production keys."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import tempfile
from xchain.m2 import sdk as pay
from xchain.m3 import credit, sdk
from xchain.m4.r8.session import (Session, RATE, REWARD, Notice, coinbase, txid, mine, wait_tip,
                                  ports, node, digest)


def log(case, **data):
    print(json.dumps(dict(case=case, **data), ensure_ascii=False), flush=True)


def refuses(action, *args):
    try:
        action(*args)
    except ValueError as exc:
        return str(exc)
    raise AssertionError("unexpected acceptance")


def run(daemon, scratch):
    assert pay.network == 'xchain-pq-fast-v4' and __debug__
    root = Path(tempfile.mkdtemp(dir=scratch, prefix='direct-'))
    with ExitStack() as stack:
        one,two = ports(2)
        primary = stack.enter_context(node(daemon,root/'left',one))
        replica = stack.enter_context(node(daemon,root/'right',two,one))
        market = Session(primary,replica,root/'db','a'*32)
        stack.callback(market.idx.close)
        wallets = {role:pay.create_wallet() for role in ('seller','buyer')}
        for wallet in wallets.values():
            stack.callback(wallet.close)
        buyer = wallets['buyer']

        def reward(height):
            return dict(address=buyer.address, txid=txid(coinbase(height,market.locking)),
                        value=REWARD, vout=0)

        def append(tx):
            assert primary('sendrawtransaction',tx['hex']) == tx['txid']
            tip = mine(primary, market.locking, [bytes.fromhex(tx['hex'])])
            wait_tip((replica,),tip)
            market.observe()
            assert not market.halted and not market.waiting

        def sign(role,step):
            proof = 'ab'*32 if step=='fraud' else None
            intent = market.intent(role,step,proof)
            w = wallets[role]
            src = intent['source']
            if step=='pay':
                plan = pay.payment(src,intent['to'],intent['amount'],RATE)
                share = pay.sign_plan(w,plan)
                result = dict(plan=plan, share=share, transaction=pay.combine(plan,[share]))
            else:
                result = dict(transaction=sdk.build_record(w,src,intent['record'],RATE))
            req = dict(step=step,result=result,evidence=proof)
            receipt = market.settle(role,req)
            assert receipt['txid']==result['transaction']['txid']
            return req

        def choose(src):
            return market.dispatch('buyer',dict(action='fees',order=market.order,
                                                txid=src['txid'],vout=src['vout']))

        for n,value in enumerate((900527,902123,902124,902132,902133,2_000_000)):
            if n:
                market.dispatch('seller', dict(action='next',order=market.order))
            for role,w in wallets.items():
                market.connect(role,dict(address=w.address, public=secrets.token_hex(1184)))
            sign('buyer','identity')
            sign('seller','identity')
            if not n:
                # A validly signed but unrelated credit claim rejected by M3.
                bad = sdk.build_record(buyer,reward(7),credit.paid('ab'*32,'cd'*32),RATE)
                append(bad)
                assert market.idx.rejected(bad['txid'])=='credit'
            packet = secrets.token_bytes(18)
            market.upload('seller',packet)
            meta = dict(hash='01'*32,cipher=digest(packet),size=2,title='数据样本',price=900001,
                        keyHash='ff'*32,iv='ab'*12,buyer=buyer.address,
                        recipient=market.people['buyer']['identity'])
            if not n:
                before = len(market.history),market.tip
                notice = refuses(market.metadata,'seller',dict(meta,price=9))
                assert '最低' in notice and market.listing is None and (len(market.history),market.tip)==before
                log('price-9',refused_before_signing=True,extra_fees=0)
            if n==5:
                meta.update(price=10)
            market.metadata('seller',meta)
            sign('seller','catalog')
            sign('seller','promise')
            # Seed the exact test balance from a distinct, mature test reward.
            src = reward(8+n*2)
            plan = pay.payment(src,buyer.address,value,RATE)
            funding = pay.combine(plan,[pay.sign_plan(buyer,plan)])
            if not n:
                assert primary('sendrawtransaction',funding['hex'])==funding['txid']
                assert '本人' in refuses(choose,dict(txid=funding['txid'],vout=0))
                wait_tip((replica,),mine(primary,market.locking,[bytes.fromhex(funding['hex'])]))
                market.observe()
            else:
                append(funding)
            market.sources['buyer']=market.idx.source(buyer.address,funding['txid'],0)
            assert market.sources['buyer']['value']==value
            before = len(market.history), market.tip
            quote = market.budget()
            reserve = reward(9+n*2)
            if n<4:
                assert '另选' in refuses(market.intent,'buyer','pay')
                assert before==(len(market.history),market.tip)
                assert '本人' in refuses(choose,market.sources['seller'])
                assert '本人' in refuses(choose,reward(505))
                assert '另选' in refuses(choose,market.sources['buyer'])
                choose(reserve)
            payreq = sign('buyer','pay')
            paid = market.ids['pay']
            assert market.idx.lookup(paid,0)['value']==meta['price']
            if not n:
                assert market.idx.lookup(paid,1) is None
            if n<4:
                assert market.sources['buyer']==reserve
            else:
                assert market.sources['buyer']['value']==quote['change']
            sign('buyer','paid')
            assert market.idx.get(market.ids['paid'])['details']['payment_txid']==paid
            remaining=market.sources['buyer']['value']
            if n==4:
                assert remaining==10 and '费用' in refuses(market.intent,'buyer','fraud','aa'*32)
                assert market.ids['pay']==paid and len(market.paid_attempts)==n+1
                choose(reserve)
            sign('buyer','fraud')
            assert market.idx.get(market.ids['fraud'])['details']['payment_txid']==paid
            assert market.idx.sync()['rejected']==1 and market.ids['pay']==paid
            assert sum(item['step']=='pay' for item in market.history)==n+1
            assert 'pay' in market.ids and not market.halted and market.paid_attempts==set(range(1,n+2))
            log('settled', source=value, price=meta['price'], before=quote, reserved=n<4,
                receipt_change=remaining, review=True, unrelated_rejected=1, payments_this_round=1)
        # Simulated dependency loss uses the actual rejected record ID.
        market.ids['promise']=bad['txid']
        market.observe()
        assert market.halted and not market.rollback and len(market.paid_attempts)==6
        log('rejected-dependency-injection',halted=True,repeated_payments=0)
    log('complete',passed=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--daemon',type=Path,required=True)
    parser.add_argument('--scratch',type=Path,required=True)
    args=parser.parse_args()
    run(args.daemon.resolve(),args.scratch.resolve())
