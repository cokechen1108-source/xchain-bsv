"""Offline interoperability and state checks adapted from the fbb1a41 review. No node, network or real assets.
Only ephemeral test wallets, synthetic inputs, fake RPC and disposable local SQLite.
Run from this checkout with XCHAIN_DEPS set to the prefix of OpenSSL >=3.5, run with -B.
"""
from contextlib import closing, redirect_stdout
from decimal import Decimal
import io, json, os, secrets, sys, tempfile
from pathlib import Path
from unittest.mock import patch

if not __debug__:
    raise SystemExit('Enable assertions')
root=Path(__file__).resolve().parents[3]
if len(sys.argv) > 2 or (len(sys.argv)==2 and Path(sys.argv[1]).resolve()!=root):
    raise SystemExit('Run against this checkout only')
if 'XCHAIN_FIELD_GENESIS' in os.environ or os.environ.get('XCHAIN_BENCH8336','0')!='0':
    raise SystemExit('Use isolated fast-v4 fixtures only')
sys.path.insert(0,str(root))
from xchain.m2 import sdk
from xchain.m2.mining.light import txid
from xchain.m3 import sdk as records, credit, chain
from xchain.m3.tests.test_index import Branch
from xchain.m3.index import Index
from xchain.review1.orders.seller import Seller
from xchain.review1.wallet.relay import relay
from xchain.m4.market import listing
from xchain.m4.r8.session import Session
from xchain.review1.orders.window import NoPaymentWindow
from xchain.round3.field import wallet
from xchain.round4 import field, backup

assert sdk.network=='xchain-pq-fast-v4'
E,L,R=508,10_000_000,1000
def hx(n): return f'{n:064x}'
def source(a,n,value=20_000_000):return dict(address=a,txid=hx(n),vout=0,value=value)
def plan_tx(plan,*owners):
    shares=[sdk.sign_plan(w,plan) for w in owners]
    tx=sdk.combine(plan,shares)
    assert sdk.verify_transaction(plan,shares,tx)
    return tx,shares
def reject(fn):
    try: fn()
    except ValueError as e: return str(e)
    raise AssertionError('expected refusal')
def credential(w,n,record):
    return bytes.fromhex(records.build_record(w,source(w.address,n),record,R)['hex'])

def index_case(amount):
    plan=sdk.cumulative(locked,seller.address,amount,R)
    wire,_=plan_tx(plan,buyer,seller)
    raw=bytes.fromhex(wire['hex'])
    bid=credential(buyer,41,credit.identity(hx(31)))
    sid=credential(seller,42,credit.identity(hx(32)))
    promise=credential(seller,43,credit.promise(buyer.address,hx(33),amount))
    paid=credential(buyer,44,credit.paid(txid(promise),wire['txid']))
    # Same history for both nominal cases, independent in-memory indexes.
    blocks=Branch().add(bid,sid).add(promise).add(bytes.fromhex(funding['hex']))
    for _ in range(5): blocks.add()
    blocks.add(raw).add(paid)
    with Index(':memory:') as ix:
        status=ix.sync(blocks)
        fact=ix.settlement(funding['txid'])
        kind='partial' if amount==6_000_000 else 'full'
        assert fact['kind']==kind and fact['seller_amount']==amount
        assert fact['buyer_amount']==L-amount-wire['fee']
        assert ix.lookup(wire['txid'],0)['value']==amount
        assert ix.get(txid(paid))['details']['amount']==amount
        assert len(ix.history(kind='paid'))==1 and status['rejected']==0
        return dict(kind=kind,seller=fact['seller_amount'],buyer=fact['buyer_amount'],outputs=[v['value'] for v in plan['outputs']],fee=wire['fee'],
            raw_only_without_lock_context=len(chain.classify(raw)[0]),seller_output_indexed=bool(ix.lookup(wire['txid'],0)),
            paid_accepted=bool(ix.get(txid(paid))),records=status['records'],rejected=status['rejected'])

class Fixture:
    """RPC replies for normal transitions only. No socket or external state."""
    def __init__(self,h):
        self.height=h
        self.tip=h-1
        self.utxos={}
        self.calls=[]
        self.included={}
        self.add_coin(funds,h-20)
    def add_coin(self,src,h):
        self.utxos[(src['txid'],src['vout'])]=(src,h)
    def spend(self,src):del self.utxos[src['txid'],src['vout']]
    def __call__(self,m,*args):
        anchor=hx(self.tip)
        if m=='getblockchaininfo':return dict(chain=sdk.network,blocks=self.tip,bestblockhash=anchor)
        if m=='getbestblockhash':return anchor
        if m=='getblockhash':return hx(args[0]) if args[0] else sdk.genesis
        if m=='getblock':
            height=int(args[0],16)
            return dict(height=height, hash=hx(height), tx=self.included.get(height,[]))
        if m=='getrawmempool':return []
        if m=='gettxout':
            if args[:2] not in self.utxos:return None
            s,h=self.utxos[args[:2]]
            return dict(bestblock=anchor,confirmations=self.tip-h+1,coinbase=False,
                value=Decimal(s['value'])/100_000_000,scriptPubKey=dict(hex=sdk.lock_hex(s['address'])))
        if m=='sendrawtransaction':
            self.calls.append(txid(bytes.fromhex(args[0])))
            return self.calls[-1] # synthetic, no broadcast
        raise AssertionError(m)

def scenario(h,finish=None):
    rpc=Fixture(h)
    with tempfile.TemporaryDirectory() as tmp:
        directory=Path(tmp).resolve()/'seller'
        receipt=directory.parent/'receipt'
        Seller.initialize(directory,receipt=receipt)
        service=Seller(directory,seller,rpc,receipt=receipt)
        if h>=517:
            # A refund signed on time must not bypass the relay preflight later.
            for attempt in (lambda:service.prepare(lock,refund,refund_share),
                            lambda:relay(rpc,on_time_bundle,'lock')):
                try:
                    attempt()
                except NoPaymentWindow as exc:
                    assert '551' in str(exc)
                else:
                    raise AssertionError('accepted an expired window')
            assert not rpc.calls
            return dict(H=h,prepare_and_simulated_relay=False,eligible_tip_count=0,
                        seller_refused=True,relay_refused=True,submissions=0)
        pre=service.prepare(lock,refund,refund_share)
        bundle=dict(transaction=funding,lockShare=lock_shares[0],refund=pre,lockPlan=lock,pause=30)
        assert relay(rpc,bundle,'lock')==funding['txid'] and len(rpc.calls)==1
        if h==E and not finish:
            on_time_bundle.update(bundle)
        rpc.spend(funds)
        rpc.add_coin(locked,h)
        rpc.tip=h+5
        state=service.tick(locked)
        plan=sdk.cumulative(locked,seller.address,6_000_000,R)
        assert not state['paused'] and state['state']=='READY'
        if finish!='refund':
            assert service.accept(plan,sdk.sign_plan(buyer,plan))['highest']==6_000_000
        summary=dict(H=h,prepare_and_simulated_relay=True,tip6=rpc.tip,remaining=state['remaining'],
                     state6=state['state'],eligible_tip_count=max(0,min(h+30,E+13)-h-5+1))
        if not finish:
            count=0
            while not service.tick(locked)['paused']:
                count+=1
                assert count<=9
                rpc.tip+=1
            assert count==summary['eligible_tip_count']
            return summary
        if finish=='claim':
            service.freeze(locked)
            sent=service.checkout(locked)
            tid=sent['claimId']
            out=plan['outputs'][0]
            rpc.tip+=1
        else:
            tid=pre['transaction']['txid']
            out=refund['outputs'][0]
            rpc.tip=refund['locktime']
            assert relay(rpc,bundle,'refund')==tid
            rpc.tip+=1
        assert tid
        rpc.included[rpc.tip]=[tid]
        received=dict(out,txid=tid,vout=0)
        rpc.spend(locked)
        rpc.add_coin(received,rpc.tip)
        result=service.tick(locked)
        assert result['spentAgain'] is False
        states={'confirmed':result['state']}
        rpc.spend(received)
        service=Seller(directory,seller.address,rpc,receipt=receipt)
        for age in (1,127,128,129):
            rpc.tip=rpc.height+6+age if finish=='claim' else refund['locktime']+1+age
            result=service.tick(locked)
            assert result['spentAgain'] and result['settlement']['txid']==tid
            states[str(age)]=result['state']
        return states


class MarketChain(Branch):
    """Synthetic funds, signed SDK transactions and immediate in-memory inclusion."""
    def __init__(self):
        super().__init__()
        self.coins={}
        self.sent=[]

    def issue(self, coin):
        self.coins[(coin['txid'],coin['vout'])]=coin
        return coin

    def __call__(self, method,*args):
        if method=='gettxout':
            coin=self.coins.get(args[:2])
            if not coin:
                return None
            return dict(bestblock=self.blocks[-1]['hash'],confirmations=1,coinbase=False,
                        value=Decimal(coin['value'])/100_000_000,
                        scriptPubKey=dict(hex=sdk.lock_hex(coin['address'])))
        if method=='sendrawtransaction':
            raw=bytes.fromhex(args[0])
            self.sent.append(txid(raw))
            self.add(raw)
            return self.sent[-1]
        if method=='getrawmempool':
            return []
        return super().__call__(method,*args)


def direct():
    # Reuse only in-memory bookkeeping for the payment and receipt regressions.
    rpc=MarketChain()
    dry=Session(rpc,rpc,':memory:','offline')
    with closing(dry.idx):
        bid=credential(buyer,101,credit.identity(hx(31)))
        sid=credential(seller,102,credit.identity(hx(32)))
        rpc.add(bid,sid)
        dry.ready=True
        dry.people={'buyer':dict(address=buyer.address,identity=txid(bid)),
                    'seller':dict(address=seller.address,identity=txid(sid))}
        def coin(n):
            return source(buyer.address,205,n)
        dry.sources['buyer']=rpc.issue(coin(900527))
        def offer(price):
            return listing(description='Sample', price=price, fingerprint=hx(2), path='store://sample')
        assert '最低收款额' in reject(lambda:offer(9))
        assert dry.listing is None and not rpc.sent
        # A low-level amount declaration does not override the market's minimum.
        assert credit.promise(buyer.address,hx(2),9)['content']['amount']==9
        dust=reject(lambda:sdk.payment(coin(900527),seller.address,9,137))
        assert dust=='DUST'
        content=offer(900001)['content']
        # Session expects a non-None packet at the payment step. Use an empty
        # sentinel only. Buyer details belong to the local promise, never the listing.
        dry.packet=b''
        dry.listing=dict(buyer=buyer.address,hash=content['fingerprint'],price=content['price'])
        promise=credential(seller,103,credit.promise(buyer.address,content['fingerprint'],content['price']))
        rpc.add(promise)
        dry.ids['promise']=txid(promise)
        payment=credit.paid(hx(51),hx(52))
        def cost(n):
            value=sdk.payment(coin(n),seller.address,900001,137)['outputs'][1]['value']
            return records.quote_record(coin(value),payment,137)
        amounts=[902123,902124,902132]
        for n in amounts:
            assert reject(lambda:cost(n))
        limit=cost(902133)
        assert limit['change']==10
        budgets=[]
        for i,n in enumerate(amounts+[902133,900527]):
            dry.sources['buyer']=rpc.issue(source(buyer.address,210+i,n))
            quote=dry.budget()
            budgets.append(dict(source=n,change=quote['change'],need=quote['need']))
            if n==902133:
                assert dry.intent('buyer','pay')['amount']==900001
            else:
                assert '另选' in reject(lambda:dry.intent('buyer','pay'))
            assert not rpc.sent
        assert [r['change'] for r in budgets]==[1589,1590,1598,1599,0]
        assert all(r['need']==1599 for r in budgets)
        reserve=rpc.issue(source(buyer.address,215,20000))
        dry.select_fees('buyer',reserve['txid'],0)
        intent=dry.intent('buyer','pay')
        exact=sdk.payment(intent['source'],intent['to'],intent['amount'],intent['rate'])
        tx,sh=plan_tx(exact,buyer)
        assert len(exact['outputs'])==1 and tx['fee']==526
        result=dry.settle('buyer',dict(step='pay',result=dict(transaction=tx,share=sh[0],plan=exact)))
        assert result['txid']==tx['txid'] and dry.sources['buyer']==reserve
        assert rpc.sent==[tx['txid']] and reject(lambda:dry.intent('buyer','pay'))
        rec=dry.intent('buyer','paid')
        receipt=records.build_record(buyer,rec['source'],rec['record'],rec['rate'])
        dry.settle('buyer',dict(step='paid',result=dict(transaction=receipt)))
        assert dry.ids['paid']==receipt['txid'] and rpc.sent==[tx['txid'],receipt['txid']]
        assert dry.packet==b'' and dry.wrapped is None
        return dict(price9_market_rejected=True,price9_M2_payment=dust,
                    price9_record_builder_only=True,paid_underfunded=amounts,
                    first_paid_with_10_change=limit['change'],budgets=budgets,
                    exact_payment=dict(fee=tx['fee'],change=0,payments=1,receipt_from_reserve=True))


def moving():
    with Index(':memory:') as ix:
        b=Branch()
        for _ in range(111):
            b.add()
        def rpc(m,*a):
            if m=='getbestblockhash':
                b.add()
            return b(m,*a)
        first=ix.sync(rpc)
        assert first['height']==111 and first['tip']==b.blocks[111]['hash']
        second=ix.sync(b)
        assert second['height']==112 and second['removed']==0
        with Index(':memory:') as other:
            other.sync(b)
            assert other.snapshot()==ix.snapshot()
    left,right=Branch(),Branch()
    sess=Session(left,right,':memory:','offline')
    with closing(sess.idx):
        sess.ready=True
        for _ in range(110):
            left.add()
            right.add()
        sess.observe()
        assert not sess.halted and sess.height==110
        left.add()
        sess.observe()
        assert sess.waiting and not sess.halted
        right.add()
        sess.observe()
        assert sess.height==111 and not (sess.waiting or sess.halted or sess.rollback)
        return dict(initial=110,lag_wait=True,caught_up=sess.height,R8_halted=sess.halted,
                    R8_rollback=sess.rollback,committed_while_growing=first['height'],
                    next_sync=second['height'],fresh_equal=True)


def field_check():
    # Preflight and initial backup only. No daemon, host clock changes or restart test.
    with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()), \
            patch.object(field,'read_proof',return_value=(1000000,'a'*64)), \
            patch.object(field.time,'time',return_value=1086400), \
            patch.object(field.light,'CHAIN','xchain-pq-v4'):
        data=Path(td).resolve()
        err=reject(lambda:field.preflight(data,None))
        assert '禁止启动矿池' in err
        field.preflight(data,None,sync_only=True)
        (data/field.light.CHAIN).mkdir(mode=0o700)
        field.preflight(data,None)
    with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()), \
            patch.object(wallet,'getpass',return_value=secrets.token_hex(20)) as password, \
            patch.object(wallet.history,'registry',return_value=Path(td).resolve()/'registry'):
        base=Path(td).resolve()
        path=base/'initial'
        wallet.create(base/'new')
        wallet.export_full(base/'new',path)
        state=backup.read(path,password.return_value,'export')
        assert state['records']=={} and json.loads(path.read_text())['version']==4
        assert reject(lambda:backup.seal({'records':{}},password.return_value,'export'))
        wallet.restore_full(base/'copy',path)
        assert '只读' in reject(lambda:wallet.open_vault(base/'copy'))
        return dict(fresh24h_refused=True,join_sync_only=True,existing24h='check only',
                    unauthenticated_empty_refused=True,verified_empty_export=True,
                    restored_read_only=True,real_field='没有数据')


def earlier_sample():
    path=root/'doc/xchain/PR1-第八轮-20261229/evidence/r8/browser.json'
    events={r['event']:r for r in json.loads(path.read_text())}
    rows=[r for r in events['final']['transactions'] if r['round']==1]
    size=sum(row['bytes'] for row in rows)
    assert size==85314 and len(rows)==8
    return dict(bytes=size,fee=sum(r['fee'] for r in rows),whole_orders_if_one_template=7998999//size,
                ideal_orders_per_second=min(1024/8,7998999/size)/120,estimate_only=True)


def report(name, result):
    print(json.dumps(dict(section=name,passed=True,result=result),ensure_ascii=False), flush=True)


def check_previous():
    d=root/'doc/xchain/PR1-第三轮十五项修复-20261230/evidence'
    checks=[]
    old=json.loads((d/'wallet/quotes.json').read_text())
    assert old['exampleGapTested']==len(missing)
    assert old['cases'][0]['quote']['gap']==[missing[0],missing[-1]]
    checks.append('7')
    rows=[json.loads(r) for r in (d/'seller/verified/history-latest.jsonl').read_text().splitlines()]
    windows={r['candidate']:r for r in rows if r['event']=='window'}
    for row in delays:
        was=windows[row['H']]
        assert row['prepare_and_simulated_relay']==was['relaySent']==was['sellerSigned']
        assert row['eligible_tip_count']==was['allowedHeights']
    checks.append('4')
    for tag,decision in [('claim','PAID'),('refund','REFUNDED')]:
        proofs=[r for r in rows if r['event']=='history' and r['state']==decision and r['spentAgain']]
        assert {r['elapsed'] for r in proofs}=={127,128,129}
        for proof in proofs:
            assert history[tag][str(proof['elapsed'])]==proof['state']
    checks.append('6')
    known=[json.loads(r[r.index('{"kind"'):]) for r in (d/'index/projection.log').read_text().splitlines()
           if '{"kind"' in r]
    for row in cases:
        was,=[r for r in known if r['kind']==row['kind']]
        assert (row['seller'],row['buyer'],int(row['paid_accepted']))==(
            was['seller'],was['buyer'],was['paid_records'])
    checks.append('5')
    prior=[json.loads(r) for r in (d/'index/direct.log').read_text().splitlines() if r.startswith('{')]
    assert any(r['case']=='price-9' and r['refused_before_signing'] for r in prior)
    for row in check_direct['budgets']:
        was,=[r for r in prior if r.get('source')==row['source']]
        assert (row['change'],row['need'])==(was['before']['change'],was['before']['need'])
        assert was['payments_this_round']==1
    checks.extend(['10','11','12'])
    prior,=[json.loads(r) for r in (d/'index/heads-real.log').read_text().splitlines() if r.startswith('{')]
    for name in ('initial','lag_wait','caught_up','committed_while_growing','next_sync','fresh_equal'):
        assert extension[name]==prior[name]
    checks.append('13')
    field_log=(d/'root/field-final.txt').read_text()
    assert 'OK' in field_log.splitlines() and 'test_existing_chain_sync_without_pool' in field_log
    assert '"verifiedEmpty": true' in field_log and '"newProfileReadonly": true' in field_log
    checks.extend(['8','9'])
    return dict(round3=sorted(map(int,checks)),field_daemon='没有数据')


if __name__=='__main__':
    with patch('socket.socket',side_effect=AssertionError('offline only')), \
            closing(sdk.create_wallet()) as buyer,closing(sdk.create_wallet()) as seller:
        funds=source(buyer.address,40)
        lock=sdk.payment(funds,sdk.joint_address(buyer.address,seller.address),L,R)
        funding,lock_shares=plan_tx(lock,buyer)
        locked=dict(lock['outputs'][0],txid=funding['txid'],vout=0)
        refund=sdk.refund(locked,buyer.address,R,E)
        refund_share=sdk.sign_plan(buyer,refund)
        on_time_bundle={}
        assert refund['locktime']+1==551
        report('offline',dict(network=sdk.network,real_node=False,assumed_height=E,
                              earliest_refund=551,lock_amount=L,rate_per_kB=R,lock_fee=funding['fee']))
        cases=[index_case(6_000_000),index_case(9_992_421)]
        assert all(x['seller_output_indexed'] and x['paid_accepted'] for x in cases)
        report('M3_index',cases)
        def allowed(n):
            try:
                sdk.cumulative(locked,seller.address,n,R)
            except ValueError:
                return False
            return True
        missing=[i for i in range(9_992_365,9_992_422) if not allowed(i)]
        assert missing==list(range(9_992_366,9_992_421))
        report('not_quotable',[missing[0],missing[-1],len(missing)])
        delays=[scenario(h) for h in range(508,523)]
        assert [d['eligible_tip_count'] for d in delays]==list(range(9,0,-1))+[0]*6
        report('windows',delays)
        history={k:scenario(E,k) for k in ('claim','refund')}
        assert set(history['claim'].values())=={'PAID'}
        assert set(history['refund'].values())=={'REFUNDED'}
        report('receipt_history',history)
        check_direct=direct()
        report('direct',check_direct)
        extension=moving()
        report('natural_extension',extension)
        report('operator',field_check())
        report('complete',check_previous())
