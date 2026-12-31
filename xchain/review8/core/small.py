"""Additional fast test, one transaction of each shape. Not a full block stress result."""
from contextlib import closing
from hashlib import sha256
import json
import os
import secrets
import time

from xchain.m3.local import LocalNode
from xchain.m3.chain import read_block
from xchain.m2.mining import standard, stratum
from xchain.m2.mining.stratum_miner import Miner
from xchain.review5.blocks import SHAPES, observed, lab, spend
from xchain.round3.field import common, pool


def run(base):
    assert not lab.FIELD and lab.CHAIN==lab.FAST_CHAIN
    daemon = os.environ['DAEMON']
    one,two,aport,bport = lab.ports(4)
    stats = {}
    lab.EPOCH = int(time.time())-120*512
    with closing(lab.Key()) as first, closing(lab.Key()) as other, \
            observed(daemon,base/'A',one,None,aport,stats) as a:
        owner, to = lab.keylock(first), lab.keylock(other)
        left,right = sorted((owner,to))
        for _ in range(510):
            parent = lab.mine(a,owner)
        ids = []
        for i, shape in enumerate(('single','joint','manual')):
            _, payments, length = SHAPES[shape]
            script = left[:-1]+b'\xad'+right if shape=='joint' else to
            wire = spend(first,5+i,payments,script,length)
            if shape == 'manual':
                assert standard.warning(wire)
                continue
            assert not standard.warning(wire)
            ids.append(lab.txid(wire))
            assert a('sendrawtransaction',wire.hex())==ids[-1]
        with observed(daemon,base/'B',two,one,bport,stats) as b, \
                closing(LocalNode(base/'B',bport)) as reader, \
                closing(common.loopback(base/'A',aport,lab.CHAIN,lab.GENESIS,mining=True)) as rpc:
            lab.wait_tip([b],parent)
            assert set(t['txid'] for t in a('getblocktemplate')['transactions']) == set(ids)
            bodies = []
            def checked(method,*args):
                if method=='submitblock' or (method=='getblocktemplate' and args):
                    hexdata = args[0] if method=='submitblock' else args[0]['data']
                    bodies.append((method,sha256(bytes.fromhex(hexdata)).hexdigest(),len(hexdata)//2))
                return rpc(method,*args)

            token = secrets.token_hex(16)
            guarded = pool.guarded_mining_rpc(checked,rpc('getblockheader',lab.GENESIS)['time'])
            with stratum.serve(guarded,owner,'lab.worker',token) as (_,port), Miner(port) as miner:
                miner.login(token)
                found = miner.solve()
                miner.submit(found)
                mined = lab.txid(found.header)
            assert len(bodies)==2 and bodies[0][1:]==bodies[1][1:] and bodies[1][0]=='submitblock'
            lab.wait_tip([a,b],mined)
            block, records = read_block(reader,511,parent)
            assert block==mined and {tid for tid,_ in records[1:]}==set(ids)
            # A manual block can contain a zero-value data script larger than policy.
            manual = lab.mine(a,owner,[wire])
            lab.wait_tip([b],manual)
            block, records = read_block(reader,512,mined)
            assert block==manual and records[1][1]==wire and standard.warning(wire)
            print(json.dumps(dict(fastSample=True, transactions={'single':1,'joint':1,'manual':1},
                                  jobs=bodies, peer=True, index=True, historicalWarning=True,
                                  manualScriptBytes=length, fullSize=False)),flush=True)
