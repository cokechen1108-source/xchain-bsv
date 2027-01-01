"""Independent seller state journal. Only public identifiers and digests leave the ledger."""
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re

from .ledger import _exclusive, _external, _private, _replace, _sync, encoded, require

STOP = '独立防回退记录缺失、写入中断或不一致，只读核对，禁止签字和发送'
FORMAT = 'xchain-seller-journal-v1'
MARKER = '.journal-v1'
RESTORED = '.restored-copy'
ZERO = '0' * 64


def _hash(data):
    return sha256(data).hexdigest()


def location(root, receipt, journal, create=False):
    """The compatibility location is only provisioned for brand new local test ledgers."""
    if journal is None:
        directory = receipt.parent / ('.' + receipt.name + '.history')
        if create:
            directory.mkdir(mode=0o700)
            _sync(receipt.parent)
        journal = directory / 'events.jsonl'
    path = Path(journal)
    require(path.parent.is_dir(), STOP)
    _external(root, path)
    require(not path.parent.samefile(receipt.parent), '回执和防回退记录须分目录保管')
    for folder in set(path.parents) | set(receipt.parents):
        require(not os.path.lexists(folder / RESTORED) and not os.path.lexists(folder / MARKER),
                '回执与防回退记录不得放入另一份账本或账本备份')
    return path


def _files(ledger):
    """Commit the exact pair of order + witness files, all permanent seals and the v1 receipt."""
    files = [('identity', _hash(ledger.identity.read_bytes())),
             ('checkout', _hash(ledger.receipt.read_bytes()))]
    for folder, suffix in ((ledger.orders, 'json'), (ledger.guard, 'head|sealed')):
        for path in sorted(folder.iterdir()):
            if folder == ledger.guard and path.name == 'seller.vault':
                continue  # Vault creation/rotation is independent of the order ledger.
            require(re.fullmatch(r'[0-9a-f]{64}-0\.(' + suffix + ')', path.name), STOP)
            _private(path)
            files.append((path.name, _hash(path.read_bytes())))
    return files


def state(ledger):
    return _hash(encoded(_files(ledger)))


def _place(ledger):
    # A copied ledger must be explicitly rebound using an offline checkpoint.
    marker = ledger.root / RESTORED
    nonce = None
    if os.path.lexists(marker):
        _private(marker)
        nonce = _hash(marker.read_bytes())
    files = (ledger.root, ledger.identity, ledger.receipt.parent, ledger.journal.path)
    return _hash(encoded([nonce, [(p.stat().st_dev, p.stat().st_ino) for p in files]]))


class Journal:
    def __init__(self, ledger, path):
        self.ledger = ledger
        self.path = path
        self.seen = None
        self.marker = ledger.root / MARKER
        self.ack = ledger.root / '.journal-tip'

    def _read(self):
        ledger = self.ledger
        location(ledger.root, ledger.receipt, self.path)
        require(self.marker.exists() and self.path.exists(), STOP)
        _private(self.marker)
        _private(self.path)
        require(self.marker.read_bytes() == encoded([FORMAT, ledger.domain]), STOP)
        previous, found, last = ZERO, self.seen is None, None
        with self.path.open('rb') as stream:
            for i, line in enumerate(iter(lambda: stream.readline(2049), b''), 1):
                require(len(line) <= 2048, STOP)
                event = json.loads(line)
                require(type(event) is dict and line == encoded(event) + b'\n', STOP)
                digest = event.pop('digest', None)
                require(event.get('index') == i and event.get('previous') == previous and
                        event.get('domain') == ledger.domain and digest == _hash(encoded(event)), STOP)
                previous = digest
                found |= digest == self.seen
                last = dict(event, digest=digest)
        require(found and last is not None, STOP)
        return last

    def verify(self, *, restore=False, reserved=False, replacements=None):
        last = self._read()
        require(self.ack.exists(), STOP)
        _private(self.ack)
        # Detect common in-place replacement even when all three stores are overwritten.
        # This metadata is a tripwire, never an independent proof after volume rollback.
        acknowledgement = json.loads(self.ack.read_bytes())
        files = _files(self.ledger)
        require(isinstance(acknowledgement, dict) and acknowledgement.get('digest') == last['digest'] and
                (restore or acknowledgement.get('changed') == self.path.stat().st_ctime_ns) and
                last['state'] == _hash(encoded(files)) and
                (restore or last['place'] == _place(self.ledger)) and
                (reserved or last['action'] != 'reserve'), STOP)
        self.seen = last['digest']
        if replacements is not None:
            # Only the expected post-write digest escapes. No cached proof authorizes any action.
            require(replacements.keys() <= dict(files).keys(), STOP)
            return _hash(encoded([(k, replacements.get(k, v)) for k, v in files]))
        return self.seen

    def initialize(self, action):
        require(not os.path.lexists(self.path) and not os.path.lexists(self.marker), STOP)
        require(not os.path.lexists(self.ack), STOP)
        _exclusive(self.marker, encoded([FORMAT, self.ledger.domain]))
        _exclusive(self.path, b'')
        self.append(action)

    def append(self, action, source=None, *, expected=None):
        # Called under the independent receipt lock after durable local writes.
        if self.seen is None:
            require(action in ('initialize', 'upgrade') and self.path.stat().st_size == 0, STOP)
            index, previous = 1, ZERO
        else:
            last = self._read()
            require(last['digest'] == self.seen and
                    (action == 'restore' or last['place'] == _place(self.ledger)), STOP)
            index, previous = last['index'] + 1, self.seen
        event = dict(index=index, previous=previous, domain=self.ledger.domain,
                     state=state(self.ledger), action=action, place=_place(self.ledger))
        if expected is not None:
            require(event['state'] == expected, STOP)
        if source is not None:
            event.update(lockId=source['txid'], orderHash=_hash(self.ledger._paths(source)[0].read_bytes()))
        digest = _hash(encoded(event))
        line = encoded(dict(event, digest=digest)) + b'\n'
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
        try:
            require(os.write(fd, line) == len(line), STOP)
            os.fsync(fd)
        finally:
            os.close(fd)
        _sync(self.path.parent)
        require(self._read()['digest'] == digest, STOP)
        acknowledgement = encoded(dict(digest=digest, changed=self.path.stat().st_ctime_ns))
        if index == 1:
            _exclusive(self.ack, acknowledgement)
        else:
            _replace(self.ack, acknowledgement)
        require(self.verify(reserved=action == 'reserve') == digest, STOP)

    def restore(self, fingerprint):
        require(type(fingerprint) is str and re.fullmatch('[0-9a-f]{64}', fingerprint) and
                hmac.compare_digest(self.verify(restore=True), fingerprint), STOP)
        self.append('restore')
