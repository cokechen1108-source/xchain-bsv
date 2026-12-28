"""Wire contract for the isolated v2 network, in smallest units only."""
import hashlib
import hmac
import re
import struct
from dataclasses import dataclass

NETWORK = 'xchain-local-v2'
GENESIS = '552d10b5d9eb6af3dd4516f072608cf1c089cca886ad27dd7b55e6c3aa7ed976'
DOMAIN = b'XCHAIN-xchain-local-v2-tx\0'
FINAL = 0xffffffff

def sha(x): return hashlib.sha256(x).digest()
def hash256(x): return sha(sha(x))
def txid(raw): return hash256(raw)[::-1].hex()
def u32(i): return struct.pack('<I',i)
def u64(i): return struct.pack('<Q',i)
def compact(n):
    if n < 253: return bytes([n])
    if n <= 65535: return b'\xfd'+struct.pack('<H',n)
    return b'\xfe'+u32(n)
def var(data): return compact(len(data))+data
def push(data):
    n = len(data)
    if n < 76: return bytes([n])+data
    if n < 256: return bytes([76,n])+data
    if n <= 65535: return b'\x4d'+struct.pack('<H',n)+data
    raise ValueError('oversize push')
def p2pk(public):
    if len(public)!=1312: raise ValueError('ML-DSA-44 public key')
    return b'\1'+sha(public)
def lock(redeem): return b'\x20'+sha(redeem)+b'\x75\x51'
def envelope(expiry=0,memo=b''): return b'\x00\x6a'+push(u32(expiry)+memo)
def address(redeem):
    payload=sha(redeem)
    return 'xcl2:'+payload.hex()+hash256(NETWORK.encode()+payload)[:4].hex()
def decode_address(s):
    if not isinstance(s,str) or not re.fullmatch('xcl2:[0-9a-f]{72}',s):
        raise ValueError('network or encoding')
    data=bytes.fromhex(s[5:])
    if not hmac.compare_digest(hash256(NETWORK.encode()+data[:32])[:4],data[32:]):
        raise ValueError('checksum')
    return b'\x20'+data[:32]+b'\x75\x51'

def escrow(order,buyer,seller,platform,secret_hash,a,b,fee,file_hash,package_hash,payee):
    if not all(len(x)==32 for x in (order,secret_hash,file_hash,package_hash)):
        raise ValueError('invalid fingerprint')
    if len({buyer,seller,platform,payee})!=4 or not all(len(x)==1312 for x in (buyer,seller,platform,payee)):
        raise ValueError('distinct keys required')
    if not 0<a or not 0<b or fee<0: raise ValueError('split')
    return (b'\2'+order+sha(buyer)+sha(seller)+sha(platform)+secret_hash+
            u64(a)+u64(b)+u64(fee)+file_hash+package_hash+sha(payee))
def timed(pub,start,age): return b'\3'+sha(pub)+u32(start)+u32(age)
def quota(owner,delegate,destination,interval,limit,window,used,last):
    if owner==delegate or interval==0 or used>limit: raise ValueError('invalid quota')
    return (b'\4'+sha(owner)+sha(delegate)+sha(destination)+u32(interval)+
            u64(limit)+u32(window)+u64(used)+u32(last))
def inspect(pub,input_index,value,index,target,amount):
    return b'\5'+sha(pub)+bytes([input_index])+u64(value)+bytes([index])+sha(target)+u64(amount)

@dataclass(frozen=True)
class Source:
    txid: str
    index: int
    value: int
    redeem: bytes
    sequence: int=FINAL
    def wire(self,script):
        if not re.fullmatch('[0-9a-f]{64}',self.txid): raise ValueError('txid')
        return bytes.fromhex(self.txid)[::-1]+u32(self.index)+var(script)+u32(self.sequence)

class Tx:
    def __init__(self,inputs,outputs,expiry=0,memo=b'',locktime=0):
        self.inputs=tuple(inputs)
        self.outputs=tuple(outputs)
        self.expiry,self.memo,self.locktime=expiry,memo,locktime
    def wire(self,scripts=None):
        if scripts is None: scripts=[b'']*len(self.inputs)
        if len(scripts)!=len(self.inputs): raise ValueError('witness count')
        outputs=self.outputs+((0,envelope(self.expiry,self.memo)),)
        return (u32(2)+compact(len(self.inputs))+
                b''.join(s.wire(w) for s,w in zip(self.inputs,scripts))+
                compact(len(outputs))+b''.join(u64(v)+var(s) for v,s in outputs)+u32(self.locktime))
    def message(self,index=0,mode=0,secret=b''):
        s=self.inputs[index]
        return DOMAIN+sha(self.wire())+u32(index)+u64(s.value)+sha(s.redeem)+bytes([mode])+secret
    def witness(self,index,public,sig,mode=0,secret=b'',extra=b''):
        r=self.inputs[index].redeem
        return push(bytes([1,mode])+struct.pack('<H',len(r))+r+public+sig+secret+extra)
    def signed(self,key,mode=0,secret=b'',second=None):
        keys=key if isinstance(key,(tuple,list)) else [key]*len(self.inputs)
        scripts=[]
        for i,k in enumerate(keys):
            msg=self.message(i,mode,secret)
            other=second.public+second.sign(msg) if second else b''
            scripts.append(self.witness(i,k.public,k.sign(msg),mode,secret,other))
        return self.wire(scripts)
    def output(self,raw,index,redeem,sequence=FINAL):
        value,script=self.outputs[index]
        if script!=lock(redeem): raise ValueError('wrong source script')
        return Source(txid(raw),index,value,redeem,sequence)

def account(daily,spare,recovery,delay):
    if len({daily,spare,recovery})!=3 or not 0<delay<2**32:
        raise ValueError("three distinct roles and nonzero delay required")
    return b'\x06'+sha(daily)+sha(spare)+sha(recovery)+u32(delay)

def pending(old,target):
    if len(old)!=101 or len(target)!=101 or old[0]!=6 or target[0]!=6:
        raise ValueError("invalid recovery")
    return b'\x07'+old[1:33]+sha(old)+sha(target)+old[97:]

def view_lock(pub,checks):
    """Generate a bounded read-only predicate list. Values/indices are unsigned LE."""
    if not 1<=len(checks)<=32: raise ValueError('predicate budget')
    result=b'\x08'+sha(pub)+bytes([len(checks)])
    for op,*args in checks:
        if op in ('input','output'):
            index,amount,redeem=args
            result+=bytes([1 if op=='input' else 2,index])+u64(amount)+sha(redeem)
        elif op=='outpoint':
            index,ref=args
            result+=bytes([3,index])+bytes.fromhex(ref.txid)[::-1]+u32(ref.index)
        elif op=='fee':
            low,high=args
            result+=b'\x04'+u64(low)+u64(high)
        else: raise ValueError('unknown predicate')
    return result
