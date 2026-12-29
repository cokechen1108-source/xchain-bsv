"""Single-session R8 demonstrator. All authority to spend stays in the two extensions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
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
        if name not in {'sync','source','get','history','reviews','identities','snapshot'}:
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
        self.rollback = False
        self.height = 0
        self.idx = View(replica,db)

    def observe(self):
        """Pause permanently if either node no longer confirms the recorded branch."""
        if not self.ready or self.halted:
            return
        for rpc in (self.primary,self.replica):
            if rpc('getbestblockhash')!=self.tip:
                self.rollback = (rpc('getblockcount')<self.height or
                                 rpc('getblockhash',self.height)!=self.tip)
                # No automatic advance with external blocks, unsynchronised peers or a fork.
                self.halted = True
                if self.rollback:
                    break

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
        self.observe()
        require(not self.halted and self.ready)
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
        require(type(meta['price']) is int and 1<=meta['price']<=10_000_000)
        require(meta['buyer']==self.people['buyer']['address']
                and meta['recipient']==self.people['buyer']['identity'])
        require(meta['cipher']==digest(self.packet)
                and len(self.packet)==meta['size']+16*((meta['size']+PART-1)//PART))
        self.listing = meta

    def intent(self,role,step,evidence=None):
        self.allow(role,step)
        if step=='catalog':
            require(self.listing is not None)
        s = self.sources[role]
        require(self.idx.source(s['address'],s['txid'],s['vout'])==s)
        price = self.listing['price'] if self.listing else None
        if step=='pay':
            require(self.round not in self.paid_attempts)
            return dict(op='pay',source=s,to=self.people['seller']['address'],amount=price,rate=RATE)
        rec = record_for(step,self.people[role],self.listing,self.ids,price,evidence)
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
            vout, change = 1, plan['outputs'][1]['value']
        else:
            rec = intent['record']
            env = signed['transaction']['envelope']
            require(canonical({k:env[k] for k in rec})==canonical(rec))
            require(sdk.verify_transaction(src,env,RATE,raw))
            vout, change = 0, sdk.quote_record(src,rec,RATE)['change']
        if step=='deliver':
            wrap = request['wrap']
            require(set(wrap)=={'kem','iv','cipher'} and valid_hex(wrap['kem'],2176) and
                    valid_hex(wrap['iv'],24) and valid_hex(wrap['cipher'],96))
        wire = bytes.fromhex(raw)
        tid = txid(wire)
        require(tid==signed['transaction']['txid'])
        # From this point any ambiguous failure stops this session. No implicit retry.
        self.halted = True
        if step=='pay':
            self.paid_attempts.add(self.round)
        require(self.primary('sendrawtransaction',raw)==tid)
        require(tid in self.primary('getrawmempool'))
        self.tip = mine(self.primary,self.locking,[wire])
        wait_tip((self.replica,),self.tip)
        info = self.idx.sync()
        require(info['tip']==self.tip and not info['removed'] and not info['rejected'])
        self.height = info['height']
        if step=='pay':
            out=self.idx.source(intent['to'],tid,0)
            require(out['value']==intent['amount'])
        else:
            indexed = self.idx.get(tid)
            require(indexed and indexed['author']==src['address'] and
                    canonical({k:indexed[k] for k in rec})==canonical(rec))
        self.sources[role] = self.idx.source(src['address'],tid,vout)
        require(self.sources[role]['value']==change)
        if step=='identity':
            self.people[role]['identity']=tid
            self.people[role]['profile_hash']=indexed['content']['profile_hash']
        else:
            self.ids[step] = tid
        if step=='deliver':
            self.wrapped = wrap
        self.history.append(dict(step=step,role=role,txid=tid,height=self.height,round=self.round,
                                 bytes=len(wire),fee=src['value']-change-(intent.get('amount',0))))
        self.halted = False
        return {'txid':tid}

    def state(self,role):
        self.observe()
        public = dict(role=role,people=self.people,listing=self.listing if 'catalog' in self.ids else None,
                      history=self.history,ids=self.ids,height=self.height,tip=self.tip,round=self.round,
                      order=self.order,genesis=self.genesis,rollback=self.rollback,
                      ready=self.ready,halted=self.halted,extension=self.extension)
        if self.ready:
            public['source']=self.sources[role]
        if not self.halted and role=='buyer' and self.wrapped is not None:
            public['wrap']=self.wrapped
        return public

    def dispatch(self,role,q):
        action=q['action']
        if action=='state':
            return self.state(role)
        self.observe()
        require(not self.halted and q['order']==self.order)
        if action=='connect':
            self.connect(role,q)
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
                        session.observe()
                        query=json.loads(data)
                        require(not session.halted and query['order']==session.order and
                                'promise' in session.ids and query['txid']==session.ids['catalog'])
                        reply=session.packet
                    else:
                        require(self.path=='/api')
                        reply=session.dispatch(role,json.loads(data))
                    buf=reply if isinstance(reply,bytes) else canonical(reply)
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


@contextmanager
def start(daemon, root, web, extension):
    require(re.fullmatch('[a-p]{32}',extension))
    one,two=ports(2)
    with ExitStack() as stack:
        left=stack.enter_context(node(daemon,root/'left',one))
        right=stack.enter_context(node(daemon,root/'right',two,one))
        stack.enter_context(guard(left,extension))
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
    args=parser.parse_args()
    folder=Path(tempfile.mkdtemp(prefix='market-',dir=args.scratch.resolve()))
    with start(args.daemon.resolve(),folder,args.web.resolve(),args.extension_id):
        print('Seller http://127.0.0.1:39566/   Buyer http://127.0.0.1:39567/',flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
