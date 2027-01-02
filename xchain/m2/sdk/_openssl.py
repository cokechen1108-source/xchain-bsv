"""OpenSSL EVP bindings from the archived xChain lab, plus AES-GCM for M2 backups."""
import ctypes as c
import os
from pathlib import Path
from ctypes.util import find_library
from threading import RLock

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
    def __init__(self, seed):
        self._guard = RLock()
        if type(seed) is not bytes or len(seed)!=32:
            raise ValueError("seed length")
        self._key = import_key(seed,True)
        pub, length = c.create_string_buffer(1312), n()
        require(extract(self._key,b"pub",pub,len(pub),c.byref(length))==1 and length.value==1312)
        self.public = pub.raw
    def sign(self,message):
        # ctypes releases the GIL. Never free the EVP handle while it is in use.
        with self._guard:
            return self._sign(message)
    def _sign(self,message):
        if not self._key:
            raise ValueError('Wallet is locked')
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
    def close(self):
        with self._guard:
            if self._key:
                free(self._key)
                self._key = None
    __del__ = close

def verify(pub,message,sig):
    if any(type(x) is not bytes for x in (pub,message,sig)) or len(pub)!=1312 or len(sig)!=2420:
        return False
    key = import_key(pub, False)
    ctx = mdnew()
    try:
        require(ctx and startverify(ctx,None,None,None,None,key,None)==1)
        return check(ctx,sig,len(sig),message,len(message))==1
    finally:
        mdfree(ctx)
        free(key)


cipher_new = bind("EVP_CIPHER_CTX_new",p)
cipher_free = bind("EVP_CIPHER_CTX_free",None,p)
aes256gcm = bind("EVP_aes_256_gcm",p)
cipher_init = bind("EVP_CipherInit_ex",i,p,p,p,p,p,i)
cipher_update = bind("EVP_CipherUpdate",i,p,p,p,p,i)
cipher_final = bind("EVP_CipherFinal_ex",i,p,p,p)
cipher_ctrl = bind("EVP_CIPHER_CTX_ctrl",i,p,i,i,p)
GET_TAG, SET_TAG = 0x10, 0x11  # EVP_CTRL_GCM_GET_TAG / EVP_CTRL_GCM_SET_TAG


def vault(key, iv, aad, data, *, encrypt):
    expected = 32 if encrypt else 48
    if (any(type(v) is not bytes for v in (key, iv, aad, data)) or
            len(key) != 32 or len(iv) != 12 or len(data) != expected):
        raise ValueError("wallet backup length")
    context = cipher_new()
    require(context)
    result, count, final = c.create_string_buffer(48), i(), i()
    tag = c.create_string_buffer(data[32:], 16)
    try:
        require(cipher_init(context, aes256gcm(), None, key, iv, int(encrypt)) == 1)
        require(cipher_update(context, None, c.byref(count), aad, len(aad)) == 1)
        require(cipher_update(context, result, c.byref(count), data, 32) == 1 and count.value == 32)
        if not encrypt:
            require(cipher_ctrl(context, SET_TAG, 16, tag) == 1)
        if cipher_final(context, c.byref(result, count.value), c.byref(final)) != 1:
            raise ValueError("口令错误或备份已损坏")
        require(final.value == 0)
        if encrypt:
            require(cipher_ctrl(context, GET_TAG, 16, tag) == 1)
            return result.raw[:32] + tag.raw
        return result.raw[:32]
    finally:
        c.memset(result, 0, len(result))
        cipher_free(context)
