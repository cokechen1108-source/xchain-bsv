"""Optional R8 lab host with encrypted crash checkpoints. No key recovery or rebroadcast."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser_bridge import Bridge
import identity
import localnet as net
from local_host import LocalHost, NETWORK, GENESIS, require
from r8_terms import check_approval

DOMAIN = (NETWORK + '/' + GENESIS + '/R8/store/1/').encode()


class Store:
    """Only authenticated ciphertext goes to SQLite, including its rollback journal."""
    def __init__(self, db, key):
        self.db = db
        self.cipher = AESGCM(key)

    def put(self, name, data):
        nonce = os.urandom(12)
        blob = nonce + self.cipher.encrypt(nonce, data, DOMAIN + name.encode())
        self.db.execute('INSERT OR REPLACE INTO records VALUES (?,?)', (name, blob))

    def get(self, name):
        row = self.db.execute('SELECT data FROM records WHERE name=?', (name,)).fetchone()
        require(row is not None)
        blob = row[0]
        return self.cipher.decrypt(blob[:12], blob[12:], DOMAIN + name.encode())


def wire_receipt(peer, rec):
    """Verify the node's block against the saved receipt and isolate the single lab spend."""
    height, block = rec['height'], rec['blockHash']
    require(peer('getblockhash', height) == block)
    raw = bytes.fromhex(peer('getblock', block, 0))
    _, rows = identity.parse_block(raw, block)
    require(len(rows) == 2 and rows[1]['txid'] == rec['txid'])
    r = identity._Reader(raw)
    r.take(80)
    require(r.compact(2) == 2)
    r.read_tx()
    return raw[r.pos:]


class DurableHost(LocalHost):
    def __init__(self, bridge, store):
        super().__init__(bridge, 'node')
        self.store = store
        self.broken = False
        self.blobs = set()

    def snapshot(self):
        # Do not serialize outgoing requests, signatures for spends, wallet keys,
        # a prepared digest (can include a secret), or the returned claim secret.
        rows = {}
        for oid, item in self.orders.items():
            row = {k:item[k] for k in ('listing', 'buyer', 'packed', 'hold') if k in item}
            attempts = set(item['attempts'])
            if 'pending' in item:
                attempts.add(item['pending'][0])
            row['attempts'] = sorted(attempts)
            row['receipts'] = {k:{j:v for j,v in rec.items() if j != 'secret'}
                               for k,rec in item['receipts'].items()}
            if 'packet' in item:
                row['blob'] = hashlib.sha256(item['packet']).hexdigest()
            rows[oid] = row
        bridge = self.bridge
        locks = {oid.hex():dict(row, lock=row['lock'].hex()) for oid,row in bridge.orders.items()}
        return dict(orders=rows, current=self.current, locks=locks, counts=self.counts,
                    active=bridge.active_order.hex() if bridge.active_order else None,
                    uncertain=bridge.uncertain, height=bridge.height(), tip=bridge.node('getbestblockhash'))

    def checkpoint(self):
        # Only write each packet once. Metadata and packet references commit together.
        try:
            state = self.snapshot()
            needed = {row['blob']:self.orders[oid]['packet'] for oid,row in state['orders'].items()
                      if 'blob' in row}
            with self.store.db:
                for blob in needed.keys()-self.blobs:
                    self.store.put(blob, needed[blob])
                for blob in self.blobs-needed.keys():
                    self.store.db.execute('DELETE FROM records WHERE name=?',(blob,))
                self.store.put('state', json.dumps(state,separators=(',', ':')).encode())
            self.blobs = set(needed)
        except BaseException:
            # Do not release a signature request or acknowledge a payment after fs failure.
            self.broken = True
            raise

    def restore(self, state):
        b = self.bridge
        self.current = state['current']
        self.counts = state['counts']
        self.orders = state['orders']
        b.active_order = bytes.fromhex(state['active']) if state['active'] else None
        b.uncertain = state['uncertain']
        b.orders = {bytes.fromhex(k):dict(row,lock=bytes.fromhex(row['lock']))
                    for k,row in state['locks'].items()}
        moved = state['height'] != b.height() or state['tip'] != b.peer('getbestblockhash')
        # A crash after mining but before the atomic receipt journal commit, or an
        # older journal paired with a newer chain, must never authorize a retry.
        if moved:
            b.uncertain = True
        for oid, item in self.orders.items():
            listing = item['listing']
            require(oid == listing['order'])
            check_approval(listing,listing['approval'])
            if 'blob' in item:
                blob = item.pop('blob')
                item['packet'] = self.store.get(blob)
                require(hashlib.sha256(item['packet']).hexdigest() == blob)
                self.blobs.add(blob)
            if 'packed' in item:
                proof = item['packed']['proof']
                check_approval(listing,item['packed']['authorization'],item['buyer'],proof)
                if 'refund' not in item['receipts']:
                    require('packet' in item and proof['digest'] == blob)
            item['attempts'] = set(item['attempts'])
            if item['attempts'].difference(item['receipts']):
                b.uncertain = True
            if 'lock' in item['receipts']:
                status = self.status(oid,item)
                if status['state'] in ('disclosed-review','reorg-review'):
                    b.uncertain = True
                    continue
                for action, rec in item['receipts'].items():
                    wire = wire_receipt(b.peer,rec)
                    if action == 'claim':
                        # Only recover an already-public disclosure from the verified chain.
                        reader = identity._Reader(wire)
                        reader.take(4)
                        require(reader.compact(64)==1)
                        reader.take(36)
                        secret = reader.take(reader.compact(8192))[-32:]
                        require(hashlib.sha256(secret).hexdigest()==proof['secretHash'])
                        rec['secret'] = secret.hex()
            if moved:
                item.setdefault('hold','pending-review')
        self.checkpoint()

    def order_status(self, order, item):
        return item.get('hold') or super().order_status(order,item)

    def api(self, role, op, p):
        with self.lock:
            require(not self.broken)
            if op in ('advance','prepare','submit'):
                require(not self.bridge.uncertain)
            before = {oid:row.get('hold') for oid,row in self.orders.items()}
            try:
                return super().api(role, op, p)
            finally:
                if op in ('list','join','packed','advance','prepare','submit','dispute') or any(
                        row.get('hold') != before.get(oid) for oid,row in self.orders.items()):
                    self.checkpoint()

    def request(self, role, path, data):
        with self.lock:
            require(not self.broken)
            result = super().request(role,path,data)
            if path.startswith('/packet/') and data is not None:
                self.checkpoint()
            return result


@contextlib.contextmanager
def session(daemon, root):
    """Use a new dedicated 0700 directory or resume its one authenticated session."""
    root = Path(root)
    require(root.is_absolute() and root.resolve()==root and root != Path('/'))
    root.mkdir(mode=0o700,exist_ok=True)
    require(root.stat().st_uid==os.getuid() and root.stat().st_mode&0o077==0)
    with contextlib.ExitStack() as stack:
        fd = os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        stack.callback(os.close,fd)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # The launcher supplies the storage key once. Keep it out of the node
        # and Chrome environments, including during process shutdown.
        name = 'XCHAIN_R8_STORE_KEY'
        require(re.fullmatch('[0-9a-f]{64}',os.environ.get(name,'')))
        raw = os.environ.pop(name)
        stack.callback(os.environ.setdefault,name,raw)
        key = bytes.fromhex(raw)
        files = list(root.iterdir())
        require(all(not f.is_symlink() and f.name in ('orders.sqlite','orders.sqlite-journal',
                                                     'miner','receiver') for f in files))
        dbfile = root/'orders.sqlite'
        if files:
            require(dbfile.is_file() and dbfile.stat().st_nlink==1 and
                    (root/'miner').is_dir() and (root/'receiver').is_dir())
        db = sqlite3.connect(dbfile,check_same_thread=False)
        stack.callback(db.close)
        db.execute('PRAGMA synchronous=FULL')
        store = Store(db,key)
        if files:
            state = json.loads(store.get('state'))
        else:
            db.execute('CREATE TABLE records (name TEXT PRIMARY KEY, data BLOB NOT NULL)')
        b = Bridge(daemon,root)
        a, c = net.free_ports(2)
        b.node = stack.enter_context(net.running(daemon,root/'miner',p2p=a))
        b.peer = stack.enter_context(net.running(daemon,root/'receiver',p2p=c,peers=[a]))
        net.wait_for(lambda: b.node('getconnectioncount')==b.peer('getconnectioncount')==1
                     and net.tip(b.node)==net.tip(b.peer),'journal node sync')
        for h in range(b.peer('getblockcount')+1):
            digest = b.peer('getblockhash',h)
            b.headers.add(bytes.fromhex(b.peer('getblockheader',digest,False)))
        app = DurableHost(b,store)
        if files:
            app.restore(state)
        else:
            app.checkpoint()
        yield app


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ['root','daemon','extension']:
        parser.add_argument('--'+field,type=Path,required=True)
    parser.add_argument('--id',required=True)
    parser.add_argument('--size-mib',type=int,default=33,choices=range(1,65))
    args = parser.parse_args()
    require(re.fullmatch('[a-p]{32}',args.id) and (args.extension/'verify.js').is_file())
    sha = hashlib.sha256()
    for _ in range(args.size_mib):
        sha.update(bytes(range(256))*4096)
    with session(args.daemon,args.root) as app:
        app.extension = args.extension
        app.ids = {'seller':args.id,'buyer':args.id}
        app.sample = dict(bytes=args.size_mib*1024**2,name=f'synthetic-{args.size_mib}MiB.bin',
                          sha256=sha.hexdigest())
        with app.serve():
            print('Ready on loopback 39466/39467. Synthetic orders only.',flush=True)
            threading.Event().wait()


if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
