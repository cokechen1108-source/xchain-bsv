"""ML-DSA-44 via OpenSSL >=3.5. No private key serialization or fallback algorithm."""
import ctypes as c
import os
import secrets
from pathlib import Path
from ctypes.util import find_library

def library():
    if os.getenv("XCHAIN_DEPS"):
        lib = Path(os.environ["XCHAIN_DEPS"]) / "lib"
        for name in ("libcrypto.3.dylib", "libcrypto.so.3"):
            if (lib/name).is_file():
                return c.CDLL(str(lib/name))
        raise RuntimeError("Missing OpenSSL 3 libcrypto in XCHAIN_DEPS")
    return c.CDLL(find_library("crypto") or "libcrypto.so.3")

L = library()
p, n, i = c.c_void_p, c.c_size_t, c.c_int
def bind(name, result, *args):
    fn = getattr(L, name)
    fn.restype, fn.argtypes = result, args
    return fn

class Param(c.Structure):
    _fields_ = [("key",c.c_char_p),("type",c.c_uint),("data",p),("size",n),("result",n)]

ctxnew = bind("EVP_PKEY_CTX_new_from_name",p,p,p,p)
ctxfree = bind("EVP_PKEY_CTX_free",None,p)
init = bind("EVP_PKEY_fromdata_init",i,p)
loadkey = bind("EVP_PKEY_fromdata",i,p,p,i,p)
extract = bind("EVP_PKEY_get_octet_string_param",i,p,p,p,n,p)
free = bind("EVP_PKEY_free",None,p)
mdnew = bind("EVP_MD_CTX_new",p)
mdfree = bind("EVP_MD_CTX_free",None,p)
startsign = bind("EVP_DigestSignInit_ex",i,p,p,p,p,p,p,p)
startverify = bind("EVP_DigestVerifyInit_ex",i,p,p,p,p,p,p,p)
sign = bind("EVP_DigestSign",i,p,p,p,p,n)
check = bind("EVP_DigestVerify",i,p,p,n,p,n)
def require(ok):
    if not ok:
        raise RuntimeError("ML-DSA-44 unavailable or key operation failed (OpenSSL >= 3.5 required)")

def import_key(data, private):
    ctx = ctxnew(None,b"ML-DSA-44",None)
    require(ctx)
    buf = c.create_string_buffer(data)
    params = (Param * 2)(Param(b"seed" if private else b"pub",5,c.addressof(buf),len(data),n(-1).value),Param())
    key = p()
    try:
        require(init(ctx)==1)
        require(loadkey(ctx,c.byref(key),0x87 if private else 0x86,params)==1)
        return key
    finally:
        c.memset(buf,0,len(buf))
        ctxfree(ctx)

class Key:
    _key = None
    def __init__(self, seed=None):
        seed = secrets.token_bytes(32) if seed is None else seed
        if type(seed) is not bytes or len(seed)!=32:
            raise ValueError("seed length")
        self._key = import_key(seed,True)
        pub, length = c.create_string_buffer(1312), n()
        require(extract(self._key,b"pub",pub,len(pub),c.byref(length))==1 and length.value==1312)
        self.public = pub.raw
    def sign(self,message):
        if type(message) is not bytes:
            raise TypeError("sign bytes only")
        ctx = mdnew()
        require(ctx)
        try:
            require(startsign(ctx,None,None,None,None,self._key,None)==1)
            buf, length = c.create_string_buffer(2420),n(2420)
            require(sign(ctx,buf,c.byref(length),message,len(message))==1 and length.value==2420)
            return buf.raw
        finally:
            mdfree(ctx)
    def __del__(self):
        if self._key:
            free(self._key)

def verify(pub,message,sig,context=b""):
    if any(type(x) is not bytes for x in (pub,message,sig)) or len(pub)!=1312 or len(sig)!=2420:
        return False
    key = import_key(pub,False)
    ctx = mdnew()
    try:
        if not isinstance(context,bytes) or len(context)>255: return False
        buf = c.create_string_buffer(context)
        params = (Param * 2)(Param(b"context-string",5,c.addressof(buf),len(context),n(-1).value),Param())
        require(ctx and startverify(ctx,None,None,None,None,key,params if context else None)==1)
        return check(ctx,sig,len(sig),message,len(message))==1
    finally:
        mdfree(ctx)
        free(key)
