"""Header-chain and transaction inclusion checks for the isolated 120-second chain."""
from hashlib import sha256
import time

if __package__ and '.' in __package__:
    from ..pq_network import BITS, CHAIN, FIELD, GENESIS, POW_LIMIT
else:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pq_network import BITS, CHAIN, FIELD, GENESIS, POW_LIMIT


def require(flag, why):
    if not flag:
        raise ValueError(why)


def hash256(data):
    return sha256(sha256(data).digest()).digest()


def txid(data):
    return hash256(data)[::-1].hex()


def target(bits):
    exponent, word = bits >> 24, bits & 0xffffff
    require(0 < word < 0x800000 and 3 <= exponent <= 32, 'invalid compact target')
    return word << (8 * (exponent - 3))


def field(header, start):
    return int.from_bytes(header[start:start+4], 'little')


def expected_bits(chain):
    # Mirror GetNextCashWorkRequired including its exact swap order for ties.
    if not FIELD or len(chain) <= 147:
        return BITS

    def median(last):
        a, b, c = last - 2, last - 1, last
        if stamp(a) > stamp(c):
            a, c = c, a
        if stamp(a) > stamp(b):
            a, b = b, a
        if stamp(b) > stamp(c):
            b, c = c, b
        return b

    def stamp(i):
        return field(chain[i], 68)

    end = median(len(chain) - 1)
    start = median(len(chain) - 145)
    work = sum((1 << 256) // (target(field(h, 72)) + 1) for h in chain[start+1:end+1])
    work = work * 120 // min(288 * 120, max(72 * 120, stamp(end) - stamp(start)))
    value = min(POW_LIMIT, ((1 << 256) - work) // work)
    size = (value.bit_length() + 8) // 8
    return (size << 24) | (value >> (8 * (size - 3)))


def proof(ids, index):
    """Build a Merkle path from ordered block txids, siblings in wire order."""
    layer = [bytes.fromhex(v)[::-1] for v in ids]
    require(0 <= index < len(layer) and all(len(v) == 32 for v in layer), 'invalid leaves')
    siblings = []
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        siblings.append(layer[index ^ 1])
        layer = [hash256(a + b) for a, b in zip(layer[::2], layer[1::2])]
        index //= 2
    return siblings


class Headers:
    """Validate each candidate from the pinned genesis and switch only on greater work."""
    def __init__(self):
        self.chain = []
        self.work = 0

    def add(self, header):
        require(isinstance(header, bytes) and len(header) == 80, 'header length')
        digest = hash256(header)
        if not self.chain:
            require(digest[::-1].hex() == GENESIS, 'wrong genesis')
        else:
            require(header[4:36] == hash256(self.chain[-1]), 'foreign parent')
            require(4 <= field(header, 0) < 1 << 31, 'obsolete version')
            times = sorted(field(h, 68) for h in self.chain[-11:])
            require(field(header, 68) > times[len(times)//2], 'median time')
            require(field(header, 68) <= int(time.time()) + 7200, 'future time')
        bits = field(header, 72)
        require(bits == expected_bits(self.chain), 'wrong target')
        require(int.from_bytes(digest, 'little') <= target(bits), 'proof of work')
        self.chain.append(header)
        self.work += (1 << 256) // (target(bits) + 1)

    def prefer(self, candidate):
        fresh = Headers()
        for header in candidate:
            fresh.add(header)
        require(fresh.work > self.work, 'insufficient work')
        self.chain, self.work = fresh.chain, fresh.work

    def receipt(self, raw, height, index, count, path, expected_index, amount, script):
        """Return confirmations on the current chain. No claim about unspent status."""
        require(0 < height < len(self.chain) and 0 <= index < count, 'receipt position')
        root = hash256(raw)
        for other in path:
            require(count > 1 and len(other) == 32, 'proof length')
            if (index ^ 1) >= count:
                require(other == root, 'odd proof')
            else:
                require(other != root, 'duplicate leaf')
            root = hash256(other + root if index & 1 else root + other)
            index, count = index // 2, (count + 1) // 2
        require(count == 1 and root == self.chain[height][36:68], 'invalid inclusion')
        payments = outputs(raw)
        require(0 <= expected_index < len(payments) and
                payments[expected_index] == (amount, script), 'wrong payment')
        return len(self.chain) - height


def outputs(raw):
    """Read the standard serialization through nLockTime with no trailing fields."""
    offset = 0

    def take(n):
        nonlocal offset
        require(n <= len(raw) - offset, 'truncated transaction')
        data = raw[offset:offset+n]
        offset += n
        return data

    def size():
        tag = take(1)[0]
        if tag < 253:
            return tag
        value = int.from_bytes(take({253: 2, 254: 4, 255: 8}[tag]), 'little')
        require(value >= {253: 253, 254: 65536, 255: 2**32}[tag], 'noncanonical size')
        return value

    take(4)
    for _ in range(size()):
        take(36)
        take(size())
        take(4)
    result = [(int.from_bytes(take(8), 'little'), take(size())) for _ in range(size())]
    take(4)
    require(offset == len(raw), 'trailing bytes')
    return result
