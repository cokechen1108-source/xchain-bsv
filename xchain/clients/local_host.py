"""Disposable localhost host for two isolated xChain clients. No reusable credentials."""
import contextlib
import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'R8'
NETWORK = 'xchain-local-v2'
GENESIS = '552d10b5d9eb6af3dd4516f072608cf1c089cca886ad27dd7b55e6c3aa7ed976'
PORTS = {'seller':39466,'buyer':39467}


def require(condition):
    if not condition:
        raise ValueError('invalid role, request or order state')


class OrderBusy(ValueError):
    pass


class LocalHost:
    def __init__(self, bridge, mode):
        self.bridge = bridge
        self.mode = mode
        self.ids = {}
        self.sample = None
        self.orders = {}
        self.current = None
        self.lock = threading.RLock()
        self.counts = {}
        self.errors = []
        self.fault = None

    def status(self,order,item):
        state=self.bridge.handle('status',{'order':order})
        require(state['network']==NETWORK and state['genesis']==GENESIS)
        if state['state'] in ('disclosed-review','reorg-review'):
            item['hold']=state['state']
        if item.get('hold'):
            return dict(state,state=item['hold'])
        return state

    def order_status(self,order,item):
        receipts=item['receipts']
        # A lost reply to a broadcast must NEVER turn into a second request.
        if 'pending' in item or item['attempts'].difference(receipts):
            return 'pending-review'
        if 'lock' in receipts:
            return self.status(order,item)['state']
        if 'packed' in item:
            return 'packed'
        if 'packet' in item:
            return 'pending-review'
        return 'joined' if 'buyer' in item else 'listed'

    def api(self, role, op, p):
        from r8_terms import check_approval
        require(role in PORTS and isinstance(p,dict))
        if op=='orders':
            return [dict(order=k,amount=v['listing']['amount'],name=v['listing']['name'],
                         joined='buyer' in v) for k,v in reversed(self.orders.items())]
        if op == 'info':
            return self.bridge.handle('info', {})
        if op == 'listing':
            requested=p.get('order',self.current)
            require(role=='buyer' and requested in self.orders and 'buyer' not in self.orders[requested])
            return self.orders[requested]['listing']
        order = p['order']
        require(re.fullmatch('[0-9a-f]{64}',order))
        if op == 'list':
            require(role=='seller' and order not in self.orders and len(self.orders)<32)
            require(set(p)=={'order','name','size','fileHash','sellerKey','payeeKey','platformKey','amount','payouts','approval'})
            require(type(p['size']) is int and 0<p['size']<=64*1024**2 and isinstance(p['name'],str)
                    and re.fullmatch(r'[^/\\\x00-\x1f]{1,220}\.(csv|txt|json|bin)',p['name']))
            check_approval(p,p['approval'])
            if self.sample is not None:
                require(p['fileHash']==self.sample['sha256'] and p['name']==self.sample['name'] and
                        p['size']==self.sample['bytes'])
            self.orders[order] = {'listing':p, 'receipts':{}, 'attempts':set()}
            self.current = order
            return {}
        item = self.orders[order]
        if op == 'resume':
            require(role=='seller' or 'buyer' in item)
            return dict(listing=item['listing'],buyer=item.get('buyer'),state=self.order_status(order,item),
                        proof=item.get('packed',{}).get('proof'),authorization=item.get('packed',{}).get('authorization'))
        if op == 'join':
            require(role=='buyer' and 'buyer' not in item and set(p)=={'order','buyerKey','receiver'})
            require(re.fullmatch('[a-f0-9]{2624}',p['buyerKey']) and re.fullmatch('04[a-f0-9]{128}',p['receiver']))
            require(p['buyerKey'] not in [item['listing'][k] for k in ('sellerKey','payeeKey','platformKey')])
            item['buyer'] = p
            return {}
        if op == 'joined':
            require(role=='seller')
            return item['buyer']
        if op == 'packed':
            require(role=='seller' and 'packet' in item and 'packed' not in item)
            require(set(p)=={'order','proof','authorization','sender','iv','envelope'} and
                    set(p['proof'])=={'digest','factorHash','secretHash','packageHash'} and
                    all(re.fullmatch('[0-9a-f]{64}',v) for v in p['proof'].values()))
            require(re.fullmatch('04[0-9a-f]{128}',p['sender']) and re.fullmatch('[0-9a-f]{24}',p['iv']))
            env=p['envelope']
            require(set(env)=={'iv','cipher'} and re.fullmatch('[0-9a-f]{24}',env['iv']) and
                    re.fullmatch('(?:[0-9a-f]{2}){17,8192}',env['cipher']))
            require(hashlib.sha256(item['packet']).hexdigest()==p['proof']['digest'])
            check_approval(item['listing'],p['authorization'],item['buyer'],p['proof'])
            item['packed'] = p
            return {}
        if op == 'package':
            require(role=='buyer')
            return item['packed']
        receipts = item['receipts']
        if op=='status':
            require('lock' in receipts)
            return self.status(order,item)
        if op=='dispute':
            require(role=='buyer' and 'claim' in receipts)
            item['hold']='file-review'
            return self.status(order,item)
        action = p['action']
        if 'lock' in receipts:
            state=self.status(order,item)
            require(state['state'] in ('locked','claimed','refunded'))
            if op!='receipt': require(state['state']=='locked' and not state['exposed'])
            elif action=='claim': require(state['state']=='claimed' and state['exposed'])
        if op == 'receipt':
            require(action in receipts)
            return receipts[action]
        require(action in ('lock','claim','refund') and (action=='claim')==(role=='seller'))
        require(not ('claim' in receipts or 'refund' in receipts))
        require(('lock' in receipts)==(action!='lock'))
        if op=='advance' or action=='lock':
            # Only financial operations reserve the clock. Listing, joining and
            # damaged pre-payment file checks never mine or block funds.
            for other, row in self.orders.items():
                if other==order:
                    continue
                if ('pending' in row or row['attempts'].difference(row['receipts']) or
                        row.get('hold') or ('lock' in row['receipts'] and
                        self.status(other,row)['state'] not in ('claimed','refunded'))):
                    raise OrderBusy('another transaction requires settlement or review')
        if op == 'advance':
            require(action!='lock' and 'pending' not in item and not item['attempts'].difference(receipts))
            return self.bridge.handle(op,p)
        listing, buyer, proof = item['listing'],item['buyer'],item['packed']['proof']
        require(p['network']==NETWORK and p['buyerKey']==buyer['buyerKey'] and
                p['payeeKey']==listing['payeeKey'] and p['sellerKey']==listing['sellerKey'] and p['platformKey']==listing['platformKey'] and
                p['publicKey']==p[role+'Key'] and p['fileHash']==listing['fileHash'] and
                p['packageHash']==proof['packageHash'] and p['secretHash']==proof['secretHash'] and
                p['amount']==listing['amount'] and p['payouts']==listing['payouts'] and
                ('secret' in p)==(action=='claim'))
        require(op in ('prepare','submit'))
        self.counts[op+'-'+action]=self.counts.get(op+'-'+action,0)+1
        if op=='prepare':
            require('pending' not in item and not item['attempts'].difference(receipts) and action not in item['attempts'])
            q=self.bridge.handle(op,p)
            item['pending']=(action,q['digest'])
            return q
        require(item.get('pending')==(action,p['digest']) and action not in item['attempts'])
        item.pop('pending')
        item['attempts'].add(action)
        result=self.bridge.handle(op,p)
        require(result['network']==NETWORK and result['genesis']==GENESIS)
        receipts[action]=result
        # Keep ciphertext for the buyer to recheck after a page reload, never on refund.
        if action=='refund':
            item.pop('packet',None)
        return result

    def request(self,role,path,data):
        with self.lock:
            if path.startswith('/api/') and data is not None:
                op=path[5:]
                return 'application/json',json.dumps(self.api(role,op,json.loads(data))).encode()
            if path.startswith('/packet/'):
                order=path[8:]
                item=self.orders[order]
                if data is not None:
                    require(role=='seller' and 'buyer' in item and 'packet' not in item and 'packed' not in item)
                    size=item['listing']['size']
                    chunks=1 if size<=32*1024**2 else (size+4*1024**2-1)//(4*1024**2)
                    require(len(data)==size+16*chunks)
                    require(sum(len(v.get('packet',b'')) for v in self.orders.values())+len(data)<=192*1024**2)
                    item['packet']=data
                    return 'application/json',b'{}'
                require(role=='buyer' and 'packed' in item)
                packet=item['packet']
                if self.fault=='packet':
                    packet=bytes([packet[0]^1])+packet[1:]
                return 'application/octet-stream',packet
            require(data is None)
            if path=='/config.js':
                vals={'sample':self.sample,'genesis':GENESIS,'role':role,'mode':'隔离节点' if self.mode=='node' else '模拟后端',
                      'extensionId':self.ids[role]}
                return 'text/javascript', ''.join('export const '+k+'='+json.dumps(v)+';\n' for k,v in vals.items()).encode()
            if path=='/':
                return 'text/html; charset=utf-8',(ROOT/'index.html').read_bytes()
            if path=='/verify.js':
                return 'text/javascript',(self.extension/'verify.js').read_bytes()
            if path=='/style.css':
                return 'text/css; charset=utf-8',(ROOT/'style.css').read_bytes()
            if re.fullmatch(r'/src/[a-z0-9-]+\.js',path):
                return 'text/javascript',(ROOT/path[1:]).read_bytes()
            return 'text/plain',b''

    def handler(self,role):
        app=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def respond(self):
                try:
                    host = '127.0.0.1:'+str(PORTS[role])
                    self.connection.settimeout(30)
                    require(self.headers['Host']==host and not self.headers.get('Transfer-Encoding'))
                    require(self.headers.get('Sec-Fetch-Site') in ('same-origin','none'))
                    body=None
                    if self.command=='POST':
                        require(self.headers.get('Origin')=='http://'+host)
                        expected='application/octet-stream' if self.path.startswith('/packet/') else 'application/json'
                        require(self.headers.get_content_type()==expected and len(self.headers.get_all('Content-Length',[]))==1)
                        n=int(self.headers['Content-Length'])
                        require(0<n<=(65*1024**2 if self.path.startswith('/packet/') else 256*1024))
                        body=self.rfile.read(n)
                        require(len(body)==n)
                    mime,result=app.request(role,self.path,body)
                    status=200
                except OrderBusy:
                    status,mime,result=409,'text/plain',b'order-busy'
                except Exception as error:
                    # Do not print any request, unknown exception message, token or signature.
                    import traceback
                    frames=traceback.extract_tb(error.__traceback__)
                    location=','.join(Path(f.filename).name+':'+str(f.lineno) for f in frames[-5:])
                    app.errors.append([role,self.path[:32],type(error).__name__,location])
                    status,mime,result=400,'text/plain',b'rejected'
                self.send_response(status)
                self.send_header('Content-Type',mime)
                self.send_header('Content-Length',str(len(result)))
                self.send_header('Cache-Control','no-store')
                self.send_header('Referrer-Policy','no-referrer')
                self.send_header('X-Content-Type-Options','nosniff')
                self.send_header('Content-Security-Policy',"default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
                self.end_headers()
                self.wfile.write(result)
            do_POST=do_GET=respond
        return Handler

    @contextlib.contextmanager
    def serve(self):
        with contextlib.ExitStack() as stack:
            for name,port in PORTS.items():
                server=stack.enter_context(ThreadingHTTPServer(('127.0.0.1',port),self.handler(name)))
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                stack.callback(server.shutdown)
            yield self
