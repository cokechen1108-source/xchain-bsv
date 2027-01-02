"""Single-session R8 demonstrator. All authority to spend stays in the two extensions."""
import argparse
from decimal import Decimal
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile
import threading

from ...m2 import sdk as pay
from ...m3 import credit, sdk
from ...m3.envelope import canonical
from ...pr1.wallet.guard import guard

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/'m1'))
from accept import node, ports, wait_tip, mine, txid, coinbase, REWARD, FIRST_REWARD

HOST = '127.0.0.1'
PORTS = {'seller':39566,'buyer':39567}
RATE = 137
MAX_FILE = 64*1024*1024
PART = 4*1024*1024


class Notice(ValueError):
    """A fixed, public message that never includes an RPC error or signed bytes."""


def require(condition):
    if not condition:
        raise ValueError('request does not match confirmed state')


def valid_hex(value, n=64):
    return type(value) is str and len(value) == n and re.fullmatch('[a-f0-9]+',value)


def digest(data):
    return sha256(data).hexdigest()


def record_for(action, party, listing, ids, price, evidence):
    if action == 'identity':
        return credit.identity(digest(bytes.fromhex(party['public'])))
    if action == 'catalog':
        return dict(namespace='r8.data',type='listing',ref=party['identity'],content=listing)
    if action == 'promise':
        return credit.promise(listing['buyer'],listing['hash'],price)
    if action == 'paid':
        return credit.paid(ids['promise'],ids['pay'])
    if action == 'deliver':
        return credit.deliver(ids['paid'],listing['hash'])
    require(action in ('honest','fraud') and valid_hex(evidence))
    if action == 'honest':
        return credit.honest(ids['deliver'],evidence)
    return credit.fraud(ids['paid'],evidence)


class View:
    """Keep the incremental index and its SQLite handle on one thread per session."""
    def __init__(self,rpc,db):
        self.worker = ThreadPoolExecutor(max_workers=1,thread_name_prefix='r8-index')
        try:
            self.client = self.worker.submit(sdk.Client,rpc,db).result()
        except BaseException:
            self.worker.shutdown()
            raise

    def close(self):
        try:
            self.worker.submit(self.client.close).result()
        finally:
            self.worker.shutdown()

    def __getattr__(self,name):
        if name not in {'sync','source','get','lookup','rejected','history','reviews','identities','snapshot'}:
            raise AttributeError(name)
        def invoke(*args,**kwargs):
            return self.worker.submit(getattr(self.client,name),*args,**kwargs).result()
        return invoke


class Session:
    def __init__(self, primary, replica, db, extension):
        self.primary, self.replica = primary,replica
        self.extension = extension
        self.people, self.sources, self.ids, self.history = {},{},{},[]
        self.listing, self.packet, self.wrapped = None,None,None
        self.lock = threading.Lock()
        self.halted = False
        self.paid_attempts = set()
        self.ready = False
        self.round = 1
        self.tip = primary('getbestblockhash')
        self.genesis = primary('getblockhash',0)
        self.order = secrets.token_hex(16)
        self.rollback = self.waiting = False
        self.reserve = self.submitting = self.pending = None
        self.height = 0
        self.idx = View(replica,db)

    def _dependencies(self):
        """Only our own records (including both identities) gate this session."""
        for role, person in self.people.items():
            if 'identity' in person:
                row = self.idx.get(person['identity'])
                if not row or row['author'] != person['address'] or row['type'] != 'identity':
                    return False
        for step, tid in self.ids.items():
            if step == 'pay':
                out = self.idx.lookup(tid, 0)
                if not out or (out['payer'], out['payee'], out['value']) != (
                        self.people['buyer']['address'], self.people['seller']['address'], self.listing['price']):
                    return False
                continue
            row = self.idx.get(tid)
            role = 'seller' if step in ('catalog', 'promise', 'deliver') else 'buyer'
            if not row or row['author'] != self.people[role]['address']:
                return False
            expected = record_for(step, self.people[role], self.listing, self.ids,
                                  self.listing['price'], row['content'].get('evidence_hash'))
            if canonical({k:row[k] for k in expected}) != canonical(expected):
                return False
        return True

    def observe(self):
        """An extension may be in flight. A detached confirmed prefix is terminal."""
        if not self.ready or self.halted:
            return
        self.waiting = True
        tips = []
        for rpc in (self.primary, self.replica):
            info = rpc('getblockchaininfo')
            if info['chain'] != pay.network or rpc('getblockhash', 0) != self.genesis:
                self.halted = True
                return
            if info['blocks'] < self.height or rpc('getblockhash', self.height) != self.tip:
                self.rollback = self.halted = True
                self.idx.sync()
                return
            tips.append((info['blocks'], info['bestblockhash']))
        if tips[0] != tips[1]:
            return
        if tips[0] != (self.height, self.tip):
            try:
                synced = self.idx.sync()
            except ValueError:
                # A branch switch between the two observations is checked
                # against the old anchor on the next poll. No send in between.
                if self.replica('getbestblockhash') != tips[0][1]:
                    return
                raise
            if synced['removed']:
                self.rollback = self.halted = True
                return
            if (synced['height'], synced['tip']) != tips[0] or any(
                    rpc('getbestblockhash') != synced['tip'] for rpc in (self.primary, self.replica)):
                return
            self.height, self.tip = tips[0]
        if not self._dependencies():
            self.halted = True
        self.waiting = False
        if self.pending and not self.halted:
            self._finish()

    def _active(self):
        self.observe()
        if self.waiting and not self.halted:
            raise Notice('双节点正在同步，请稍后核对。没有重新发送付款。')
        require(not self.halted)

    def connect(self, role, req):
        require(role not in self.people and len(pay.members(req['address']))==1)
        require(valid_hex(req['public'],2368))
        if self.sources:
            require(req['address']==self.sources[role]['address'])
        require(not any(p['address']==req['address'] or p['public']==req['public']
                        for p in self.people.values()))
        self.people[role] = dict(address=req['address'],public=req['public'])
        if len(self.people) == 2 and not self.ready:
            for _ in range(1,FIRST_REWARD):
                mine(self.primary,bytes.fromhex(pay.lock_hex(self.people['seller']['address'])))
            for n, who in enumerate(('seller','buyer'),FIRST_REWARD):
                address = self.people[who]['address']
                lock = bytes.fromhex(pay.lock_hex(address))
                mine(self.primary,lock)
                self.sources[who] = dict(txid=txid(coinbase(n,lock)),vout=0,address=address,value=REWARD)
            self.locking = lock
            for _ in range(500):
                self.tip = mine(self.primary,lock)
            wait_tip((self.replica,),self.tip)
            self.height = self.idx.sync()['height']
            for rpc in (self.primary,self.replica):
                for src in self.sources.values():
                    coin=rpc('gettxout',src['txid'],src['vout'],False)
                    require(coin and coin['confirmations']>=501)
            self.ready = True

    def allow(self, role, action):
        self._active()
        require(self.ready)
        if action == 'identity':
            require('identity' not in self.people[role])
            return
        require(len(self.people)==2 and all('identity' in p for p in self.people.values()))
        if action == 'next':
            require(role=='seller' and ('honest' in self.ids or 'fraud' in self.ids))
            return
        require('fraud' not in self.ids and 'honest' not in self.ids and action not in self.ids)
        allowed = {'upload':('seller',None), 'catalog':('seller',None), 'promise':('seller','catalog'),
                   'pay':('buyer','promise'), 'paid':('buyer','pay'), 'deliver':('seller','paid'),
                   'honest':('buyer','deliver'), 'fraud':('buyer','paid')}
        actor, previous = allowed[action]
        require(actor==role and (not previous or previous in self.ids))
        if action=='upload':
            require(self.packet is None)
        elif action=='catalog':
            require(self.packet is not None)
        else:
            require(self.packet is not None and self.listing is not None)

    def upload(self,role,data):
        self.allow(role,'upload')
        require(16 < len(data) <= MAX_FILE+16*16)
        self.packet=data
        return {'cipher':digest(data)}

    def metadata(self,role,meta):
        self.allow(role,'catalog')
        require(self.listing is None and type(meta) is dict and set(meta)=={
            'hash','cipher','size','title','price','keyHash','iv','buyer','recipient'})
        require(all(valid_hex(meta[k]) for k in ('hash','cipher','keyHash','recipient'))
                and valid_hex(meta['iv'],24))
        require(type(meta['title']) is str and re.fullmatch(r'[\w .()\-]{1,72}',meta['title'])
                and meta['title'].strip()==meta['title'])
        require(type(meta['size']) is int and 0<meta['size']<=MAX_FILE)
        self._price(meta['price'])
        require(meta['buyer']==self.people['buyer']['address']
                and meta['recipient']==self.people['buyer']['identity'])
        require(meta['cipher']==digest(self.packet)
                and len(self.packet)==meta['size']+16*((meta['size']+PART-1)//PART))
        self.listing = meta

    def _price(self, price):
        if type(price) is not int or not 10 <= price <= 10_000_000:
            raise Notice('价格须为 10 到 10,000,000 的整数，最低收款额为 10。')
        # Check the wallet's actual output rules independently of the buyer's
        # available balance. That balance is checked when preparing payment.
        sample = dict(self.sources['buyer'], value=price+100_000)
        pay.quote(pay.payment(sample, self.people['seller']['address'], price, RATE))

    def _payment(self):
        price = self.listing['price']
        self._price(price)
        try:
            return pay.payment(self.sources['buyer'], self.people['seller']['address'], price, RATE)
        except ValueError as exc:
            raise Notice('余额不够支付货款和手续费，或找零低于最低额。请停止本次付款。') from exc

    def budget(self):
        """Quote exact fixed-width v1 records, including both possible reviews."""
        src = self.sources['buyer']
        sample = dict(src, value=1_000_000)
        placeholder = '00'*32
        def fee(record):
            return sdk.quote_record(sample, record, RATE)['fee']
        receipt = fee(credit.paid(self.ids['promise'], placeholder))
        review = max(fee(credit.fraud(placeholder, placeholder)), fee(credit.honest(placeholder, placeholder)))
        if 'pay' in self.ids:
            return dict(receipt=receipt, review=review, need=(
                review if 'paid' in self.ids else receipt)+10, available=src['value'])
        plan = self._payment()
        change = plan['outputs'][1]['value'] if len(plan['outputs']) == 2 else 0
        available = self.reserve['value'] if self.reserve else change
        return dict(payment=pay.quote(plan)['fee'], change=change, receipt=receipt,
                    review=review, need=receipt+10, available=available)

    def _confirmed(self, tid, n):
        if valid_hex(tid) and type(n) is int and 0 <= n < 0xffffffff:
            owner = self.people['buyer']['address']
            try:
                src = self.idx.source(owner, tid, n)
            except ValueError:
                src = None
            if src:
                for rpc in (self.primary, self.replica):
                    coin = rpc('gettxout', tid, n, True)
                    if (not coin or coin['bestblock'] != self.tip or
                            coin['confirmations'] < (500 if coin['coinbase'] else 1) or
                            coin['scriptPubKey']['hex'] != pay.lock_hex(owner) or
                            Decimal(str(coin['value'])) * 100_000_000 != src['value']):
                        break
                else:
                    return src
        raise Notice('请另选买方本人已确认、已成熟、尚未花费的测试币。')

    def select_fees(self, role, tid, n):
        self._active()
        require(role == 'buyer' and 'promise' in self.ids and
                not {'honest', 'fraud'} & self.ids.keys())
        src = self._confirmed(tid, n)
        if src == self.sources['buyer']:
            raise Notice('请另选一笔已确认的测试币，不能重复使用同一笔资金。')
        if src['value'] < self.budget()['need']:
            raise Notice('所选资金不足以写下一条记录并留足最低找零。')
        if 'pay' in self.ids:
            self.sources['buyer'] = src
        else:
            self.reserve = src

    def _check_budget(self):
        quote = self.budget()
        if self.reserve and self._confirmed(self.reserve['txid'], self.reserve['vout']) != self.reserve:
            raise Notice('记录资金已变化，请先核账。')
        if quote['available'] < quote['need']:
            raise Notice(('付款没有找零。' if not quote.get('change') else '付款找零不足。') +
                         '请另选本人已确认的测试币支付记录费，或放弃付款。')

    def intent(self,role,step,evidence=None):
        self.allow(role,step)
        if step=='catalog':
            require(self.listing is not None)
        s = self.sources[role]
        require(self.idx.source(s['address'],s['txid'],s['vout'])==s)
        price = self.listing['price'] if self.listing else None
        if step in ('catalog', 'promise'):
            self._price(price)
        if step=='pay':
            self._check_budget()
            require(self.round not in self.paid_attempts)
            return dict(op='pay',source=s,to=self.people['seller']['address'],amount=price,rate=RATE)
        rec = record_for(step,self.people[role],self.listing,self.ids,price,evidence)
        try:
            sdk.quote_record(s, rec, RATE)
        except ValueError as exc:
            raise Notice('记录费用或找零不足，请核对资金。已确认的付款无需再付。') from exc
        return dict(op='record',source=s,record=rec,rate=RATE)

    def settle(self,role,request):
        step = request['step']
        intent = self.intent(role,step,request.get('evidence'))
        src = intent['source']
        signed = request['result']
        raw = signed['transaction']['hex']
        if step=='pay':
            plan = pay.payment(src,intent['to'],intent['amount'],RATE)
            if raw.startswith('02000000'):
                require(pay.verify_archived_payment(plan, signed['plan'], signed['share'], signed['transaction']))
            else:
                expected = pay.combine(plan,[signed['share']])
                require(expected['hex']==raw and signed['plan']==plan)
            change = plan['outputs'][1]['value'] if len(plan['outputs']) == 2 else 0
        else:
            rec = intent['record']
            env = signed['transaction']['envelope']
            require(canonical({k:env[k] for k in rec})==canonical(rec))
            require(sdk.verify_transaction(src,env,RATE,raw))
            change = sdk.quote_record(src,rec,RATE)['change']
        if step=='deliver':
            wrap = request['wrap']
            require(set(wrap)=={'kem','iv','cipher'} and valid_hex(wrap['kem'],2176) and
                    valid_hex(wrap['iv'],24) and valid_hex(wrap['cipher'],96))
        wire = bytes.fromhex(raw)
        tid = txid(wire)
        require(tid==signed['transaction']['txid'])
        # From this point any ambiguous failure stops this session. No implicit retry.
        self.halted = True
        self.submitting = dict(step=step, txid=tid)
        if step=='pay':
            self.paid_attempts.add(self.round)
        require(self.primary('sendrawtransaction',raw)==tid)
        if tid in self.primary('getrawmempool'):
            mine(self.primary,self.locking,[wire])
        # Only poll after sending. Never repeat the send, even when peers lag.
        self.pending = dict(role=role, step=step, tid=tid, src=src, intent=intent,
                            wrap=request.get('wrap'), size=len(wire), change=change)
        self.halted = False
        for _ in range(100):
            self.observe()
            if self.halted or not self.pending:
                break
            time.sleep(0.05)
        if self.pending:
            raise Notice('提交结果待核实。请等待双节点核账，不要重新付款。')
        return {'txid':tid}

    def _finish(self):
        """Resolve an existing send only from indexed history on the agreed branch."""
        pending = self.pending
        tid, step, intent = pending['tid'], pending['step'], pending['intent']
        role, src, change = pending['role'], pending['src'], pending['change']
        out = self.idx.lookup(tid, 0)
        if not out:
            if self.idx.rejected(tid):
                self.halted = True
            else:
                self.waiting = True
            return
        self.halted = True
        if step=='pay':
            require((out['payer'], out['payee'], out['value']) ==
                    (src['address'], intent['to'], intent['amount']))
            if change:
                back = self.idx.lookup(tid, 1)
                require(back and back['payee']==src['address'] and back['value']==change)
            next_source = self.reserve or dict(src, txid=tid, vout=1, value=change)
            require(next_source['value'] > 0)
            self.reserve = None
        else:
            rec = intent['record']
            indexed = self.idx.get(tid)
            if not indexed or indexed['author'] != src['address'] or (
                    canonical({k:indexed[k] for k in rec}) != canonical(rec)):
                return
            require(out['payee']==src['address'] and out['value']==change)
            next_source = dict(src, txid=tid, vout=0, value=change)
        self.sources[role] = next_source
        if step=='identity':
            self.people[role]['identity']=tid
            self.people[role]['profile_hash']=indexed['content']['profile_hash']
        else:
            self.ids[step] = tid
        if step=='deliver':
            self.wrapped = pending['wrap']
        self.history.append(dict(step=step,role=role,txid=tid,height=out['position'][0],round=self.round,
                                 bytes=pending['size'],fee=src['value']-change-intent.get('amount',0)))
        self.submitting = self.pending = None
        self.halted = False

    def state(self,role):
        self.observe()
        public = dict(role=role,people=self.people,listing=self.listing if 'catalog' in self.ids else None,
                      history=self.history,ids=self.ids,height=self.height,tip=self.tip,round=self.round,
                      order=self.order,genesis=self.genesis,rollback=self.rollback,
                      ready=self.ready,halted=self.halted,extension=self.extension,
                      waiting=self.waiting,submitting=self.submitting)
        if role == 'buyer' and 'promise' in self.ids and not self.halted:
            public['reserve'] = self.reserve
            try:
                public['budget'] = self.budget()
            except Notice as exc:
                public['funding_error'] = str(exc)
        if self.ready:
            public['source']=self.sources[role]
        if not self.halted and not self.waiting and role=='buyer' and self.wrapped is not None:
            public['wrap']=self.wrapped
        return public

    def dispatch(self,role,q):
        action=q['action']
        if action=='state':
            return self.state(role)
        self._active()
        require(q['order']==self.order)
        if action=='connect':
            self.connect(role,q)
        elif action=='fees':
            self.select_fees(role, q['txid'], q['vout'])
        elif action=='intent':
            if q['step']=='catalog' and self.listing is None:
                self.metadata(role,q['listing'])
            return self.intent(role,q['step'],q.get('evidence'))
        elif action=='submit':
            return self.settle(role,q)
        elif action=='next':
            self.allow(role,'next')
            self.round += 1
            self.order = secrets.token_hex(16)
            self.people = {}
            self.listing,self.packet,self.wrapped = None,None,None
            self.ids = {}
            self.reserve = None
        else:
            raise ValueError('unsupported')
        return self.state(role)


def handler(session, role, web):
    authority=f'{HOST}:{PORTS[role]}'
    pages={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript'),
           '/style.css':('style.css','text/css')}

    class Local(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def respond(self,code,body,mime='application/json'):
            self.send_response(code)
            self.send_header('Content-Type',mime)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Cross-Origin-Resource-Policy','same-origin')
            self.send_header('Content-Security-Policy',
                             "default-src 'self'; connect-src 'self'; object-src 'none'; "
                             "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get('Host')!=authority or self.path not in pages:
                self.respond(404,b'{}')
                return
            name,kind=pages[self.path]
            self.respond(200,(web/name).read_bytes(),kind)

        def do_POST(self):
            try:
                self.connection.settimeout(60)
                require(self.headers.get('Host')==authority and self.headers.get('Origin')=='http://'+authority
                        and self.headers.get('X-R8')=='local' and not self.headers.get('Transfer-Encoding'))
                length = int(self.headers['Content-Length'])
                packet = self.path=='/cipher' and role=='seller'
                require(0<length<=(MAX_FILE+256 if packet else 150000))
                expected='application/octet-stream' if packet else 'application/json'
                require(self.headers.get_content_type()==expected)
                data=self.rfile.read(length)
                require(len(data)==length)
                with session.lock:
                    if packet:
                        require(self.headers.get('X-R8-Order')==session.order)
                        reply=session.upload(role,data)
                    elif self.path=='/download' and role=='buyer':
                        session._active()
                        query=json.loads(data)
                        require(not session.halted and query['order']==session.order and
                                'promise' in session.ids and query['txid']==session.ids['catalog'])
                        reply=session.packet
                    else:
                        require(self.path=='/api')
                        reply=session.dispatch(role,json.loads(data))
                    buf=reply if isinstance(reply,bytes) else canonical(reply)
            except Notice as error:
                self.respond(400,canonical({'notice':str(error),'waiting':session.waiting and not session.halted}))
                return
            except (ValueError,TypeError,KeyError,ArithmeticError,IndexError,OverflowError,RecursionError):
                self.respond(400,b'{"error":"check failed"}')
                return
            except Exception as error:
                print('Local session stopped:',type(error).__name__,flush=True)
                session.halted=True
                self.respond(503,b'{"error":"stopped"}')
                return
            self.respond(200,buf,'application/octet-stream' if isinstance(reply,bytes) else 'application/json')
    return Local


def pairing_pipe(fd):
    """Return a one-shot writer for the trusted local launcher's anonymous pipe."""
    if fd < 3:
        raise ValueError('禁止向控制台发送查账令牌')
    info = os.fstat(fd)
    # Linux anonymous pipes have a link count of one. Reject named FIFOs too.
    anonymous = (os.readlink(f'/proc/self/fd/{fd}') == f'pipe:[{info.st_ino}]'
                 if sys.platform.startswith('linux') else info.st_nlink == 0)
    if not stat.S_ISFIFO(info.st_mode) or info.st_uid != os.getuid() or not anonymous:
        raise ValueError('查账令牌只能通过本机专用匿名管道传递')

    def pair(token):
        with os.fdopen(fd, 'wb') as pipe:
            pipe.write(token.encode('ascii'))
    return pair


@contextmanager
def start(daemon, root, web, extension, *, pair):
    require(re.fullmatch('[a-p]{32}',extension))
    one,two=ports(2)
    with ExitStack() as stack:
        left=stack.enter_context(node(daemon,root/'left',one))
        right=stack.enter_context(node(daemon,root/'right',two,one))
        pair(stack.enter_context(guard(left,extension)))
        market=Session(left,right,root/'r8.sqlite',extension)
        stack.callback(market.idx.close)
        for who,port in PORTS.items():
            http=ThreadingHTTPServer((HOST,port),handler(market,who,web))
            stack.callback(http.server_close)
            t=threading.Thread(target=http.serve_forever,daemon=True)
            t.start()
            stack.callback(t.join)
            stack.callback(http.shutdown)
        yield market


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('daemon','scratch','web'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--extension-id',required=True)
    parser.add_argument('--guard-pipe-fd',required=True,type=int,
                        help='受信启动器传入专用匿名管道的写端编号。仅把令牌交给本机钱包扩展，禁止落盘、记录或交给网页')
    args=parser.parse_args()
    pair = pairing_pipe(args.guard_pipe_fd)
    folder=Path(tempfile.mkdtemp(prefix='market-',dir=args.scratch.resolve()))
    with start(args.daemon.resolve(),folder,args.web.resolve(),args.extension_id,pair=pair):
        print(f'本地演示固定费率 {RATE}，低于节点新默认每千字节 1000，普通矿工可能不打包。',flush=True)
        print('Seller http://127.0.0.1:39566/   Buyer http://127.0.0.1:39567/',flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
