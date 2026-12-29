"""Independent, offline V4 identity derivation. Never solve a closed-network block."""
import json
from hashlib import sha256
from struct import pack


def double(data):
    return sha256(sha256(data).digest()).digest()


def template(label, stamp, nonce, bits, extra=b''):
    script = bytes.fromhex('04ffff001d0104') + bytes([len(label)]) + label
    if extra:
        assert len(extra) == 8
        script += b'\x08' + extra
    tx = (pack('<IB', 1, 1) + bytes(32) + b'\xff'*4 + bytes([len(script)]) + script +
          b'\xff'*4 + b'\x01' + bytes(8) + b'\x01\x6a' + bytes(4))
    return pack('<I32s32sIII', 1, bytes(32), double(tx), stamp, bits, nonce)


def derive():
    rows = {}
    for kind in ('closed', 'fast', 'load'):
        name = 'xchain-pq-' + ('' if kind == 'closed' else kind + '-') + 'v4'
        label = f'xChain PQ V4 | {kind} | 2026-12-29'
        row = dict(network=name, label=label)
        for scope in ('net', 'disk'):
            row[scope] = sha256((name + '/' + scope).encode('ascii')).digest()[:4].hex()
        if kind == 'closed':
            row.update(bits='1a0290ef', nonce=None, genesis=None,
                       unsealed_header=template(label.encode(), 0, 0, 0x1a0290ef, bytes(8)).hex())
        else:
            stamp, bits = 1780272000, 0x201fffff
            for nonce in range(65536):
                header = template(label.encode(), stamp, nonce, bits)
                digest = double(header)[::-1].hex()
                if int(digest, 16) <= (bits & 0x7fffff) << (8 * ((bits >> 24) - 3)):
                    row.update(bits=f'{bits:08x}', stamp=stamp, nonce=nonce,
                               genesis=digest, header=header.hex())
                    break
            else:
                raise ValueError('no test nonce')
        rows[kind] = row
    return rows


if __name__ == '__main__':
    print(json.dumps(derive(), indent=2))
