"""In-process miner/pool protocol simulator. Only accepts an isolated v2 RPC callable."""
from dataclasses import dataclass
import localnet as net
from tx import GENESIS,hash256,txid,u32
from light import combine,require,target

@dataclass(frozen=True)
class Job:
    token: int
    header76: bytes
    share_target: int
    block_target: int
    height: int

class Pool:
    def __init__(self,rpc,payout):
        require(rpc('getblockhash',0)==GENESIS and rpc('getconnectioncount')==0,'lab only')
        self.rpc,self.payout=rpc,payout
        self.token=0
        self.job=None
        self.active=False
        self.shares=set()

    def connect(self):
        self.active=True
        self.job=None

    def disconnect(self):
        self.active=False
        self.job=None

    def issue(self,wires=()):
        require(self.active,'disconnected')
        height,parent=net.tip(self.rpc)
        bits=net.next_bits(self.rpc)
        clock=self.rpc('getblockheader',parent[::-1].hex())['time']+300
        self.token+=1
        cb=net.coinbase(height+1,self.payout,tag=u32(self.token))
        pool=set(self.rpc('getrawmempool'))
        require(len(set(wires))==len(wires) and all(txid(w) in pool for w in wires),'unaccepted transaction')
        data=[cb,*wires]
        layer=[hash256(w) for w in data]
        while len(layer)>1: layer=combine(layer)
        prefix=u32(0x20000000)+parent+layer[0]+u32(clock)+u32(bits)
        self.body=net.encode_count(len(data))+b''.join(data)
        require(80+len(self.body)<=30_000_000,'template budget')
        self.shares.clear()
        # A larger target allows low-value shares without calling them blocks.
        limit=target(bits)
        self.job=Job(self.token,prefix,min((1<<256)-1,limit+limit//2),limit,height+1)
        return self.job

    def submit(self,token,nonce):
        require(self.active and self.job and self.job.token==token,'stale session')
        job=self.job
        require(self.rpc('getbestblockhash')==job.header76[4:36][::-1].hex(),'stale tip')
        require(type(nonce)==int and 0<=nonce<=0xffffffff and nonce not in self.shares,'duplicate or invalid nonce')
        header=job.header76+u32(nonce)
        value=int.from_bytes(hash256(header),'little')
        require(value<=job.share_target,'not a share')
        self.shares.add(nonce)
        if value>job.block_target: return 'share',None
        raw=header+self.body
        require(self.rpc('submitblock',raw.hex()) is None,'node rejected template')
        require(self.rpc('getbestblockhash')==txid(header),'block not active')
        self.job=None
        return 'block',raw

def simulate_worker(job,kind):
    require(len(job.header76)==76,'job length')
    for nonce in range(10000):
        result=int.from_bytes(hash256(job.header76+u32(nonce)),'little')
        outcome='block' if result<=job.block_target else 'share' if result<=job.share_target else 'invalid'
        if outcome==kind: return nonce
    raise ValueError('no local test nonce')
