"""In-memory ML-DSA-44 test key. No key files or secret export."""
import ctypes as c
import os
from pathlib import Path


def _load():
    directory = Path(os.environ['XCHAIN_DEPS']) / 'lib'
    for name in ('libcrypto.3.dylib', 'libcrypto.so.3'):
        if (directory / name).is_file():
            return c.CDLL(str(directory / name))
    raise RuntimeError('Set XCHAIN_DEPS to a local OpenSSL 3.5+ prefix')


lib = _load()
ptr, size = c.c_void_p, c.c_size_t


def _api(name, result, *args):
    f = getattr(lib, 'EVP_' + name)
    f.restype, f.argtypes = result, args
    return f


newkeyctx = _api('PKEY_CTX_new_from_name', ptr, ptr, c.c_char_p, ptr)
freekeyctx = _api('PKEY_CTX_free', None, ptr)
init = _api('PKEY_keygen_init', c.c_int, ptr)
generate = _api('PKEY_keygen', c.c_int, ptr, c.POINTER(ptr))
public = _api('PKEY_get_octet_string_param', c.c_int, ptr, c.c_char_p, ptr, size, c.POINTER(size))
release = _api('PKEY_free', None, ptr)
newmd = _api('MD_CTX_new', ptr)
freemd = _api('MD_CTX_free', None, ptr)
begin = _api('DigestSignInit_ex', c.c_int, ptr, ptr, ptr, ptr, ptr, ptr, ptr)
sign = _api('DigestSign', c.c_int, ptr, ptr, c.POINTER(size), ptr, size)


def _ok(value):
    if not value:
        raise RuntimeError('OpenSSL ML-DSA-44 test operation failed')


class Key:
    def __init__(self):
        self.key = ptr()
        ctx = newkeyctx(None, b'ML-DSA-44', None)
        try:
            _ok(ctx and init(ctx) == 1 and generate(ctx, c.byref(self.key)) == 1)
            buf, n = c.create_string_buffer(1312), size()
            _ok(public(self.key, b'pub', buf, len(buf), c.byref(n)) == 1 and n.value == len(buf))
            self.tagged = b'\x01' + buf.raw
        finally:
            freekeyctx(ctx)

    def sign(self, message):
        ctx = newmd()
        try:
            _ok(ctx and begin(ctx, None, None, None, None, self.key, None) == 1)
            buf, n = c.create_string_buffer(2420), size(2420)
            _ok(sign(ctx, buf, c.byref(n), message, len(message)) == 1 and n.value == len(buf))
            return buf.raw + b'\x41'
        finally:
            freemd(ctx)

    def close(self):
        release(self.key)
        self.key = None
