"""Executable M3 acceptance on real isolated nodes. Synthetic keys only."""
import argparse
from contextlib import ExitStack, contextmanager
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from ...m2 import sdk as pq
from .. import credit, example, sdk
from ..envelope import canonical, encode_script, parse_script, seal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/'m1'))
from accept import (FIRST_REWARD, REWARD, Key, check, coinbase, double, keylock, mine, node, ports,
                    reject, report, signed_tx, txid, wait, wait_tip)

RATE = 137
MATURITY = 500


def prefund(rpc, locks):
    """Skip unpaid bootstrap blocks and confirm all test sources before signing."""
    last = FIRST_REWARD + len(locks) - 1
    for height in range(1, last + MATURITY):
        script = locks[height-FIRST_REWARD] if FIRST_REWARD <= height <= last else locks[-1]
        mine(rpc, script)
    rewards = []
    depths = []
    for height, script in enumerate(locks, FIRST_REWARD):
        raw = coinbase(height, script)
        coin = rpc('gettxout', txid(raw), 0, True)
        check(coin and coin['coinbase'] and coin['confirmations'] >= MATURITY
              and coin['scriptPubKey']['hex'] == script.hex()
              and Decimal(str(coin['value'])) * 100_000_000 == REWARD,
              ('confirmed reward source', height))
        rewards.append(raw)
        depths.append(coin['confirmations'])
    return rewards, dict(first_height=FIRST_REWARD, last_height=last, tip=rpc('getblockcount'),
                         min_confirmations=min(depths), units_per_reward=REWARD)


def digest(text):
    return sha256(text.encode()).hexdigest()


def custom(namespace, content, ref='', kind='sample'):
    return dict(namespace=namespace, type=kind, ref=ref, content=content)


@contextmanager
def javascript(root, db):
    target = root/'peer.mjs'
    subprocess.run(['node', '-e', """
const p = process.env.NODE_MODULES
require(p ? p+'/esbuild' : 'esbuild').buildSync({
  entryPoints:[process.argv[1]], outfile:process.argv[2], platform:'node',
  bundle:true, format:'esm', target:'node22', nodePaths:p?[p]:[]
})
""", str(HERE/'js_peer.mjs'), str(target)], check=True)
    with subprocess.Popen(['node', str(target)], env=dict(os.environ, XCAI_DB=str(db)),
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        def call(op, rpc=None, **args):
            payload = dict(op=op, **args)
            for _ in range(5):
                print(json.dumps(payload), file=proc.stdin, flush=True)
                result = json.loads(proc.stdout.readline())
                if type(result) is not dict or 'rpc' not in result:
                    check(type(result) is not dict or 'error' not in result, 'JS ' + op)
                    return result
                method = result['rpc']
                check(op == 'publish' and method in ('getblockchaininfo', 'getblockhash',
                      'gettxout', 'sendrawtransaction'), 'unexpected method')
                payload = dict(result=rpc(method, *result['params']))
            raise AssertionError('unexpected JS RPC count')
        try:
            yield json.loads(proc.stdout.readline())['address'], call
        finally:
            proc.stdin.close()
            check(proc.wait(timeout=15) == 0, 'JS exit')


class Branch:
    def __init__(self, node_rpc, lock, funds):
        self.rpc, self.lock, self.funds = node_rpc, lock, funds.copy()

    def confirm(self, tx):
        raw = bytes.fromhex(tx['hex'])
        check(txid(raw) == tx['txid'] and tx['txid'] in self.rpc('getrawmempool'), 'in pool')
        check(self.rpc('getrawtransaction', tx['txid'], False) == tx['hex'], 'node wire')
        if self.rpc('getconnectioncount') > 0:
            wait(lambda: any(t['txid'] == tx['txid'] for t in
                             self.rpc('getblocktemplate')['transactions']), 'candidate template')
        mine(self.rpc, self.lock, [raw])

    def event(self, w, record):
        src = self.funds[w.address]
        quote = sdk.quote_record(src, record, RATE)
        signed = sdk.publish(self.rpc, w, src, record, RATE)
        check(signed['bytes'] == quote['bytes'] and signed['fee'] == quote['fee'] and
              sdk.verify_transaction(src, signed['envelope'], RATE, signed['hex']), 'publish')
        self.confirm(signed)
        self.funds[w.address] = dict(src, txid=signed['txid'], vout=0, value=quote['change'])
        return signed['txid']

    def pay(self, buyer, seller, value):
        src = self.funds[buyer.address]
        plan = pq.payment(src, seller.address, value, RATE)
        payment = pq.combine(plan, [pq.sign_plan(buyer, plan)])
        check(self.rpc('sendrawtransaction', payment['hex']) == payment['txid'], 'payment')
        self.confirm(payment)
        self.funds[buyer.address] = dict(src, txid=payment['txid'], vout=1, value=plan['outputs'][1]['value'])
        return payment['txid']


def interop(branch, alice, js_address, js, client):
    src = branch.funds[alice.address]
    data = custom('demo.local', {'text':'测试汉字与表情 🧪','nested':[{'z':2,'a':-1}, 'v1']})
    settings = dict(source=src, record=data, rate=RATE)
    price = sdk.quote_record(src, data, RATE)
    check(js('quote', **settings) == price, 'same quote')
    signed = client.publish(alice, src, data, RATE)
    env = signed['envelope']
    check(js('check', source=src, hex=signed['hex'], envelope=env, rate=RATE)['valid'],
          'JS verified native and envelope signatures')
    check(js('decode', source=src, script=encode_script(env).hex()) == env, 'JS decode')
    check(not js('verify', source=dict(src, vout=2), envelope=env)['valid'], 'replay')
    check(not js('verify', source=src, envelope=dict(env, namespace='other'))['valid'], 'tamper')
    client.sync()
    check(client.get(signed['txid']) is None, 'mempool not confirmed')
    branch.confirm(signed)
    branch.funds[alice.address] = dict(src, txid=signed['txid'], value=price['change'])
    source = branch.funds[js_address]
    data = custom('independent.example', {'sha256':digest('sample')}, signed['txid'], 'digest')
    got = js('publish', rpc=branch.rpc, source=source, record=data, rate=RATE)
    check(sdk.verify_transaction(source, got['envelope'], RATE, got['hex']), 'Python verifies JS')
    check(parse_script(encode_script(got['envelope']), source['txid'], source['vout'], source['address']) ==
          got['envelope'], 'decoded')
    branch.confirm(got)
    client.sync()
    query = dict(namespace=data['namespace'], ref=signed['txid'])
    check(client.history(**query) == js('query', filters=query) == [client.get(got['txid'])],
          'custom ref query')
    check(client.get(got['txid'])['author'] == js_address, 'JS author')
    # Native signature commits to the memo too. Tamper after both signatures.
    src = branch.funds[alice.address]
    signed_bad = sdk.build_record(alice, src, custom('demo.local', {'a':'x'}), RATE)
    forged = bytearray.fromhex(signed_bad['hex'])
    forged[-6] ^= 1
    reject(branch.rpc, branch.lock, bytes(forged), 'edited-memo-after-signing', 'pq-signature')
    large = custom('demo.large', {'a':'x'*8184})
    quote = sdk.quote_record(src,large,RATE)
    tid = branch.event(alice,large)
    client.sync()
    check(client.get(tid)['content'] == large['content'], 'large body indexed')
    report('cross-language', python=signed['txid'], js=got['txid'], python_bytes=signed['bytes'],
           js_bytes=got['bytes'], custom_filters_match=True, pending_excluded=True,
           max_content_bytes=len(canonical(large['content'])), max_tx_bytes=quote['bytes'],
           max_fee=quote['fee'], rate=RATE, wallet_and_node=True)


def malformed(branch, key, alice, client, rewards):
    """Correct native spend, but invalid or wrong-author memo. Consensus ignores its meaning."""
    lock = keylock(key)
    cases = {}
    raws = []
    for n, reason in enumerate(('envelope', 'author', 'envelope', 'shape')):
        prev = rewards[n]
        src = dict(txid=txid(prev), vout=0, address=alice.address, value=REWARD)
        env = seal(alice, src, custom('counterfeit', {'a':'text'}))
        script = encode_script(env)
        if n == 0:
            script = encode_script(dict(env, content={'a':'edit'}))
        if n == 2:
            # Neither a prefixed height nor a trailing field is part of version 1.
            script = script[:3] + (len(script)-1).to_bytes(2,'little') + script[5:9] + bytes(4) + script[9:]
        outputs = [(REWARD-10_000, lock), (0,script)]
        if n == 3:
            outputs.reverse()
        raw = signed_tx(key, [(double(prev),0,REWARD)], outputs)
        cases[txid(raw)] = reason
        raws.append(raw)
    mine(branch.rpc, lock, raws)
    client.sync()
    caught = {x['txid']:x['reason'] for x in client.snapshot()['rejected']}
    check(all(caught.get(t) == r and client.get(t) is None for t,r in cases.items()),
          'invalid records must not be promoted')
    report('valid-spends-invalid-memos', confirmed=len(raws), filtered=cases)


def refund_case(branch, seller, buyer, stranger, client):
    """Pre-sign a test-only return. Mine to its first legal height, then record a dispute."""
    b, s = buyer.address, seller.address
    src = branch.funds[b]
    plan = pq.payment(src, pq.joint_address(b, s), 2_000_000, RATE)
    funding = pq.combine(plan, [pq.sign_plan(buyer, plan)])
    coin = dict(plan['outputs'][0], txid=funding['txid'], vout=0)
    refund = pq.refund(coin, b, RATE, branch.rpc('getblockcount') + 1, margin=0)
    signed = pq.combine(refund, [pq.sign_plan(w, refund) for w in (buyer, seller)])
    check(branch.rpc('sendrawtransaction', funding['hex']) == funding['txid'], 'joint lock')
    branch.confirm(funding)
    branch.funds[b] = dict(plan['outputs'][1], txid=funding['txid'], vout=1)
    while branch.rpc('getblockcount') < refund['locktime']:
        mine(branch.rpc, branch.lock)
    check(branch.rpc('sendrawtransaction', signed['hex']) == signed['txid'], 'mature return')
    branch.confirm(signed)
    claim = credit.refund_dispute(signed['txid'], digest('test refund evidence'))
    valid = branch.event(buyer, claim)
    invalid = [branch.event(stranger, claim), branch.event(buyer, claim),
               branch.event(seller, credit.honest(signed['txid'], digest('not a sale')))]
    client.sync()
    fact = client.settlement(funding['txid'])
    check(fact['kind'] == 'refund' and fact['refund_height'] == fact['height'] and
          client.lookup(signed['txid'], 0) is None, 'refund is not a payment')
    check([e['txid'] for e in client.disputes(b)] == [valid] and
          client.disputes(b) == client.disputes(s) and not client.disputes(stranger.address),
          'dispute linked to refund signers')
    check(all(client.get(t) is None for t in invalid), 'unauthorized or duplicate dispute')
    report('refund-dispute', lock=funding['txid'], refund=signed['txid'],
           height=fact['height'], accepted=valid, rejected=invalid, counted_as_sale=False)
    return invalid


def commerce(branch, seller, buyer, stranger, client):
    post = branch.event
    s, b = seller.address, buyer.address
    old = post(seller, credit.identity(digest('test profile 1')))
    post(buyer, credit.identity(digest('test profile 2')))
    post(stranger, credit.identity(digest('test profile 3')))
    new = post(seller, credit.identity(digest('test profile 1, updated')))
    request = post(seller, credit.link(b))
    invalid = [post(stranger, credit.accept_link(request))]
    accept = post(buyer, credit.accept_link(request))
    check(client.sync()['height'] == branch.rpc('getblockcount'), 'identity sync')
    check([e['txid'] for e in client.identities(s)] == [old,new,request,accept], 'identity history')
    check(client.get(accept)['details']['confirmed'], 'bilateral association')
    report('identity-history', seller=s, buyer=b, retained=[old,new], request=request, accepted=accept)

    def order(i):
        amount = 500_000+i
        fingerprint = digest('synthetic data '+str(i))
        promise = post(seller, credit.promise(b, fingerprint, amount))
        payment = branch.pay(buyer,seller,amount)
        if i == 1:
            invalid.append(post(buyer,credit.paid(promise,payment,1)))
            invalid.append(post(stranger,credit.paid(promise,payment)))
        paid = post(buyer, credit.paid(promise,payment))
        if i == 1:
            invalid.append(post(buyer,credit.paid(promise,payment)))
        client.sync()
        details = client.get(paid)['details']
        check(details['data_hash'] == fingerprint and details['amount'] == amount and
              details['seller'] == s and details['buyer'] == b and details['payment_txid']==payment,
              'signed promise -> actual payment')
        report('paid', order=i, data_hash=fingerprint, promise=promise, payment=payment,
               output=0, amount=amount, paid=paid)
        return paid, fingerprint

    first, content = order(1)
    invalid.append(post(seller,credit.deliver(first,digest('wrong hash'))))
    delivered = post(seller,credit.deliver(first,content))
    invalid.append(post(seller,credit.honest(delivered,digest('self'))))
    positive = post(buyer,credit.honest(delivered,digest('confirmed by test buyer')))
    invalid.append(post(buyer,credit.fraud(first,digest('duplicate review'))))
    second, _ = order(2)
    invalid.append(post(stranger,credit.fraud(second,digest('third party'))))
    exposure = post(buyer,credit.fraud(second,digest('buyer allegation 2')))
    reverse = post(seller,credit.honest(second,digest('seller review without delivery')))
    invalid.append(post(seller,credit.fraud(second,digest('duplicate seller review'))))
    invalid.extend(refund_case(branch, seller, buyer, stranger, client))
    # Same type name in another namespace cannot create a credit review.
    unrelated = post(stranger,custom('user.chosen', {'subject':s},second,'honest'))
    client.sync()
    check(client.get(unrelated)['namespace'] == 'user.chosen', 'unrelated data')
    check([e['txid'] for e in client.reviews(s)] == [positive,exposure], 'two signed claims')
    check([e['txid'] for e in client.reviews(b)] == [reverse] and
          client.get(reverse)['details']['payment_txid'] == client.get(exposure)['details']['payment_txid'],
          'mutual reviews on one payment without delivery')
    check(client.get(positive)['details']['payment_txid'] == client.get(first)['details']['payment_txid'],
          'history linkage')
    blocked = {e['txid'] for e in client.snapshot()['rejected'] if e['reason']=='credit'}
    check(set(invalid) == blocked, 'no invalid credit')
    report('reviews', delivery=delivered, honest=positive, allegation=exposure,
           seller_review=reverse, mutual_without_delivery=True,
           invalid_credit=len(blocked), other_namespace=unrelated, isolation=True)
    return order(3)


def views(client, seller, buyer):
    return [client.history(), client.identities(seller),client.identities(buyer),
            client.history(address=seller), client.history(address=buyer),
            client.reviews(seller), client.reviews(seller,'honest'),client.reviews(seller,'fraud'),
            client.history(namespace='demo.local'), client.history(namespace='independent.example'),
            client.reviews(buyer), client.disputes(buyer), client.disputes(seller)]


def external(daemon, root, port, active, owner, subject):
    """A separate, temporary client node for the public SDK example. No borrowed RPC callback."""
    data = root/'external'
    data.mkdir(mode=0o700)
    db = root/'external.sqlite'
    p2p,rpc_port = ports(2)
    args = [str(daemon.resolve()), '-xchainpq=1', '-pqfast=1', f'-datadir={data}', f'-port={p2p}',
            f'-rpcport={rpc_port}', f'-connect=127.0.0.1:{port}']
    rpc = sdk.LocalNode(data,rpc_port)
    env = {k:os.environ[k] for k in ('PATH','LANG','TMPDIR','LD_LIBRARY_PATH') if k in os.environ}
    env['HOME'] = str(data)
    proc = subprocess.Popen(args, cwd=data, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        def ready():
            check(proc.poll() is None, 'external node exited')
            try:
                return rpc('getbestblockhash') == active.rpc('getbestblockhash')
            except OSError:
                return False
        wait(ready, 'public client node caught up')
        src = active.funds[owner.address]
        inputs = (data,rpc_port,db,owner,src['txid'],src['vout'],'outside.app','SDK 公开样例',RATE)
        check(example.publish_sample(*inputs, lambda *_:False) is None, 'user cancelled')
        def approve(namespace, text, tx, vout, fee, change):
            return (namespace == 'outside.app' and text == 'SDK 公开样例' and
                    tx == src['txid'] and vout == src['vout'] and
                    fee+change == src['value'] and 0 < fee < 5000)
        sent = example.publish_sample(*inputs,approve)
        check(sent, 'approval')
        wait(lambda:sent in active.rpc('getrawmempool'),'propagated SDK transaction')
        raw = bytes.fromhex(active.rpc('getrawtransaction',sent,False))
        mine(active.rpc,active.lock,[raw])
        wait(ready,'external confirmation')
        result = example.read_after_confirmation(data,rpc_port,db,subject,'outside.app')
        check([r['txid'] for r in result['custom']] == [sent] and
              result['tip'] == active.rpc('getbestblockhash') and
              [len(result[k]) for k in ('identity','honest','allegations')] == [4,1,1],
              'external SDK results')
        report('sdk-only', published=sent, peer_received=True, cancelled_before_signing=True,
               identities=4, honest=1, allegations=1, same_tip=result['tip']==active.rpc('getbestblockhash'))
    finally:
        if proc.poll() is None:
            proc.terminate()
        check(proc.wait(timeout=45)==0,'external node shutdown')


def consistency(a, b, db, root, former, orphaned, winner, seller, buyer, js):
    """Force failure after one new block, verify atomic rollback, then replay."""
    before = former
    requests = []
    def interrupted(method, *args):
        if method == 'getblock':
            requests.append(args[0])
            if len(requests) == 2:
                raise ConnectionError('simulated read interruption')
        return a(method,*args)
    with sdk.Client(interrupted,db) as client:
        try:
            client.sync()
            raise AssertionError('missing interruption')
        except ConnectionError:
            check(len(requests)==2 and client.snapshot()==before, 'rollback after disconnect')
    report('interrupted-sync', rolled_back=True, after_one_new_block=True)
    with sdk.Client(a,db) as client:
        result = client.sync()
        check(result['removed']==2 and result['added']==3, 'fork depth')
        state = client.snapshot()
        check(not any(client.get(t) for t in orphaned), 'orphan records')
        check(not any(row['txid'] in orphaned for row in state['payments']), 'orphan payments')
        check(client.get(winner)['type']=='fraud', 'active record')
        queries = views(client,seller,buyer)
        check(len(queries[6])==1 and len(queries[7])==2, 'correct subject after reorg')
        check(client.sync()['added']==0 and client.snapshot()==state,'idempotence')
        report('reorg', **result, old_tip=before['tip'], gone=orphaned, winner=winner,
               previous_honest=2, previous_allegations=1, honest=1, allegations=2)
    with sdk.Client(None,db) as reopened:
        check(reopened.snapshot()==state and views(reopened,seller,buyer)==queries,'restart')
    # Rebuild through a separate full node, with a completely new SQLite file.
    fresh = root/'fresh.sqlite'
    check(not fresh.exists(), 'fresh database')
    with sdk.Client(b,fresh) as rebuilt:
        check(rebuilt.snapshot()['height']==-1, 'empty index')
        info = rebuilt.sync()
        snapshot = rebuilt.snapshot()
        check(info['added']==info['height']+1 and snapshot==state, 'all logical rows')
        check(views(rebuilt,seller,buyer)==queries, 'query equivalence')
    with sdk.Client(None,db) as reader:
        for kind in ('identity','honest','fraud','refund_dispute'):
            f = dict(address=seller, namespace=credit.NAMESPACE,kind=kind)
            rows = reader.history(**f)
            check(rows and js('query',filters=f)==rows, 'JS subject filter '+kind)
    left,right = canonical(state),canonical(snapshot)
    check(left == right,'different logical bytes')
    for name, buf in [('recovered',left),('rebuilt',right)]:
        (root/(name+'.json')).write_bytes(buf)
    tables = ('blocks','records','payments','participants','rejected')
    counts = {k:len(snapshot[k]) for k in tables}
    hashes = {k:sha256(canonical(snapshot[k])).hexdigest() for k in tables}
    report('replay', tables=counts, table_hashes=hashes, recovered=sha256(left).hexdigest(),
           rebuilt=sha256(right).hexdigest(), logical_bytes=len(left), equal=True,
           fresh_node=True, query_groups=len(queries),
           js_query_types=['identity','honest','fraud','refund_dispute'])


def run(daemon,root):
    one,two,three = ports(3)
    db = root/'active.sqlite'
    with ExitStack() as stack:
        seller,buyer,other = (sdk.create_wallet() for _ in range(3))
        for w in (seller,buyer,other):
            stack.callback(w.close)
        key = Key()
        stack.callback(key.close)
        addr,js = stack.enter_context(javascript(root, db))
        accounts = [seller.address,buyer.address,other.address,addr]
        lock = bytes.fromhex(pq.lock_hex(seller.address))
        with node(daemon,root/'a',one) as a:
            scripts = [bytes.fromhex(pq.lock_hex(address)) for address in accounts]
            rewards, proof = prefund(a, scripts + [keylock(key)]*4)
            report('mature-rewards', **proof)
            funds = {address:dict(txid=txid(raw), vout=0, value=REWARD, address=address)
                     for address, raw in zip(accounts, rewards)}
            base = a('getbestblockhash')
            with node(daemon,root/'b',two,one) as b, node(daemon,root/'c',three,two) as c:
                wait_tip((b,c),base)
                check([n('getconnectioncount') for n in (a,b,c)]==[1,2,1],'loopback topology')
                active = Branch(a,lock,funds)
                with sdk.Client(a,db) as client:
                    interop(active,seller,addr,js,client)
                    malformed(active,key,seller,client,rewards[len(accounts):])
                    paid,data_hash = commerce(active,seller,buyer,other,client)
                    external(daemon,root,one,active,other,seller.address)
                    client.sync()
                    fork = a('getblockcount')
                    split_state = active.funds.copy()
                    wait_tip((a,b,c),a('getbestblockhash'))
                    report('common-tip', height=fork, peers=3, third_paid=paid)
        with node(daemon,root/'a',one) as a, sdk.Client(a,db) as client:
            loser = Branch(a,lock,split_state)
            delivered = loser.event(seller,credit.deliver(paid,data_hash))
            old = loser.event(buyer,credit.honest(delivered,digest('old signed opinion')))
            client.sync()
            former = client.snapshot()
            check([len(client.reviews(seller.address,k)) for k in ('honest','fraud')]==[2,1],
                  'losing branch')
            (root/'before.json').write_bytes(canonical(former))
        with node(daemon,root/'c',three) as c:
            longer = Branch(c,lock,split_state)
            # Both sides spend the same sources differently. The orphaned records
            # cannot simply re-enter the pool and be confirmed later.
            winner = longer.event(buyer,credit.fraud(paid,digest('new signed statement')))
            longer.event(seller,custom('demo.local',{'text':'alternate branch'},paid))
            latest = mine(c,lock,tag=b'new tip')
            with node(daemon,root/'b',two,three) as b:
                wait_tip((b,),latest)
                with node(daemon,root/'a',one,two) as a:
                    wait_tip((a,b,c),latest)
                    check(a('getblockcount') == fork+3 and a('getblockhash',fork) ==
                          former['blocks'][fork]['hash'],'fork point')
                    consistency(a,b,db,root,former,[delivered,old],winner,
                                seller.address,buyer.address,js)
        with node(daemon,root/'a') as a, sdk.Client(a,db) as last:
            check(last.sync()['added']==0 and a('getbestblockhash')==latest and
                  canonical(last.snapshot())==(root/'rebuilt.json').read_bytes(),'offline restart')
        report('restart',same_tip=True, read_only_reopen=True, same_all_tables=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--daemon', required=True, type=Path)
    cli.add_argument('--scratch', required=True, type=Path)
    opt = cli.parse_args()
    folder = Path(tempfile.mkdtemp(prefix='xcai-',dir=opt.scratch))
    report('start',run=folder.name,daemon=sha256(opt.daemon.read_bytes()).hexdigest())
    run(opt.daemon,folder)
    report('complete',passed=True)
