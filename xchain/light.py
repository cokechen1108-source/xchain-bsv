"""Independent header and inclusion checks for xchain-local-v2. No RPC trust."""
from dataclasses import dataclass
from tx import GENESIS, hash256, u32, var, u64

def require(flag,why):
    if not flag: raise ValueError(why)
def target(bits):
    exponent=bits>>24
    word=bits & 0xffffff
    require(0<word<0x800000 and 1<=exponent<=32,'invalid compact target')
    return (word << (exponent*8)) >> 24
def compact(t):
    size=(t.bit_length()+7)//8
    mantissa=(t<<24)>>(size*8)
    if mantissa>=0x800000: size,mantissa=size+1,mantissa>>8
    return size<<24 | mantissa
def field(h,start): return int.from_bytes(h[start:start+4],'little')
def combine(layer):
    return [hash256(layer[j]+layer[min(j+1,len(layer)-1)]) for j in range(0,len(layer),2)]
def proof(ids,index):
    layer=[bytes.fromhex(v)[::-1] for v in ids]
    require(0<=index<len(ids),'proof index')
    sibling=[]
    while len(layer)>1:
        sibling.append(layer[min(index^1,len(layer)-1)])
        layer,index=combine(layer),index//2
    return sibling

class Headers:
    def __init__(self):
        self.chain=[]
        self.work=0
    def next_bits(self):
        n=len(self.chain)-1
        if n<8: return 0x207fffff
        bits=field(self.chain[-1],72)
        if n%8: return bits
        dt=field(self.chain[-1],68)-field(self.chain[-9],68)
        return compact(max(1,min(2**255-1,target(bits)*max(600,min(dt,9600))//2400)))
    def add(self,h):
        require(len(h)==80,'header length')
        digest=hash256(h)
        if not self.chain:
            require(digest[::-1].hex()==GENESIS,'wrong genesis')
        else:
            require(h[4:36]==hash256(self.chain[-1]),'foreign parent')
            times=sorted(field(x,68) for x in self.chain[-11:])
            require(field(h,68)>times[len(times)//2],'median time')
        bits=field(h,72)
        require(bits==self.next_bits(),'wrong target')
        require(int.from_bytes(digest,'little')<=target(bits),'proof of work')
        self.chain.append(h)
        self.work+=(1<<256)//(target(bits)+1)
    def prefer(self,candidate):
        fresh=Headers()
        for h in candidate: fresh.add(h)
        require(fresh.work>self.work,'insufficient work')
        self.chain,self.work=fresh.chain,fresh.work
    def receipt(self,raw,height,index,count,path,expected_index,amount,script):
        require(0<height<len(self.chain) and 0<=index<count,'receipt position')
        root=hash256(raw)
        for other in path:
            require(count>1 and len(other)==32,'proof length')
            if index^1>=count: require(other==root,'odd proof')
            else: require(other!=root,'duplicate leaf')
            root=hash256(other+root if index&1 else root+other)
            index,count=index//2,(count+1)//2
        require(count==1 and root==self.chain[height][36:68],'invalid inclusion')
        require(outputs(raw)[expected_index]==(amount,script) and expected_index>=0,'wrong payment')
        return len(self.chain)-height

def outputs(raw):
    offset=0
    def take(n):
        nonlocal offset
        require(n<=len(raw)-offset,'truncated')
        v=raw[offset:offset+n]
        offset+=n
        return v
    def size():
        t=take(1)[0]
        if t<253: return t
        n=int.from_bytes(take({253:2,254:4,255:8}[t]),'little')
        require(n>={253:253,254:65536,255:2**32}[t],'noncanonical size')
        return n
    take(4)
    for _ in range(size()):
        take(36); take(size()); take(4)
    out=[(int.from_bytes(take(8),'little'),take(size())) for _ in range(size())]
    take(4)
    require(offset==len(raw),'trailing bytes')
    return out

@dataclass
class ReleaseGate:
    # For simulation only. A fresh session has no permission to release early.
    limit:int=0
    def __post_init__(self):
        self.approved={}
        self.stopped=False
    def approve(self,invoice,amount,now,valid_until,connected=True,conflict=False):
        if conflict or not connected or now>=valid_until:
            self.stopped=True
        if self.stopped or type(amount)!=int or amount<=0 or not invoice or invoice in self.approved:
            return False
        if sum(self.approved.values())+amount>self.limit: return False
        self.approved[invoice]=amount
        return True
