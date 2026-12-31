"""Bounded CPU miner for the local Stratum V1 service, with no node/RPC access."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import os
import secrets
import socket
import struct
import time


# Budget for a template, or for a proposal and submission plus short queries.
TASK_WAIT = 180
SUBMIT_WAIT = 300


def digest(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def check(ok, why):
    if not ok:
        raise ValueError(why)


@dataclass(frozen=True)
class Solution:
    args: list
    header: bytes
    coinbase: bytes
    outcome: str


class Miner:
    def __init__(self, port, worker='lab.worker'):
        self.socket = socket.create_connection(('127.0.0.1', port), timeout=10)
        self.reader = self.socket.makefile('rb')
        self.worker = worker
        self.sequence = 0
        self.job = self.extra1 = self.share_limit = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.reader.close()
        self.socket.close()

    def receive(self):
        line = self.reader.readline(8192)
        check(line.endswith(b'\n'), 'incomplete response')
        msg = json.loads(line)
        if msg.get('id') is None:
            params = msg['params']
            if msg['method'] == 'mining.set_difficulty':
                difficulty = Fraction(params[0])
                check(difficulty > 0, 'bad difficulty')
                self.share_limit = int((0xffff << 208) / difficulty)
            else:
                check(msg['method'] == 'mining.notify' and len(params) == 9 and
                      params[-1] is True, 'invalid job')
                self.job = params
        return msg

    def request(self, method, params, expect=None):
        self.sequence += 1
        self.socket.sendall(json.dumps(dict(id=self.sequence, method=method, params=params)).encode() + b'\n')
        while True:
            msg = self.receive()
            if msg.get('id') is None:
                continue
            check(msg['id'] == self.sequence, 'response id mismatch')
            code = msg['error'][0] if msg['error'] else None
            check(code == expect, f'expected {expect}, received {code}')
            return msg['result']

    def subscribe(self):
        _, self.extra1, size = self.request('mining.subscribe', ['xchain-local-miner/1'])
        check(size == 4 and len(self.extra1) == 8, 'unexpected extranonce')

    def login(self, password):
        self.subscribe()
        check(self.request('mining.authorize', [self.worker, password]) is True, 'authorization failed')
        self.wait_next(None)
        check(self.share_limit, 'no difficulty received')

    @contextmanager
    def _wait(self, seconds):
        previous = self.socket.gettimeout()
        self.socket.settimeout(seconds)
        try:
            yield
        finally:
            self.socket.settimeout(previous)

    def wait_next(self, previous):
        with self._wait(TASK_WAIT):
            while self.job is None or self.job[0] == previous:
                self.receive()

    def solve(self, requested='block'):
        # The worker sees only the wire protocol. Reconstruct byte order and
        # compact target independently, without importing code from the pool.
        job, prev, left, right, branch, version, bits, stamp, _ = self.job
        compact = int(bits, 16)
        exponent = compact >> 24
        check(3 <= exponent <= 32 and 0 < compact & 0xffffff < 0x800000 and
              compact <= 0x201fffff, 'bad nbits')
        limit = (compact & 0xffffff) << (8 * (exponent - 3))
        check(limit <= self.share_limit, 'unexpected share target')
        extra2 = secrets.token_hex(4)
        coinbase = bytes.fromhex(left + self.extra1 + extra2 + right)
        merkle = digest(coinbase)
        for sibling in branch:
            merkle = digest(merkle + bytes.fromhex(sibling))
        words = struct.unpack('>8I', bytes.fromhex(prev))
        prefix = struct.pack('<I8I32sII', int(version, 16), *words, merkle, int(stamp, 16), compact)
        for nonce in range(100_000):
            header = prefix + struct.pack('<I', nonce)
            value = int.from_bytes(digest(header), 'little')
            kind = 'block' if value <= limit else 'share' if value <= self.share_limit else 'low'
            if requested == kind or (requested == 'valid' and kind != 'low'):
                args = [self.worker, job, extra2, stamp, f'{nonce:08x}']
                return Solution(args, header, coinbase, kind)
        raise ValueError('local solve budget exceeded')

    def submit(self, solution, expect=None):
        # A timeout is ambiguous. Do not retry the share.
        with self._wait(SUBMIT_WAIT):
            result = self.request('mining.submit', solution.args, expect)
        check(result is (expect is None), 'unexpected share result')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--worker', default='lab.worker')
    parser.add_argument('--blocks', type=int, choices=range(1, 11), default=1)
    args = parser.parse_args()
    password = os.environ.pop('XCHAIN_STRATUM_PASSWORD')
    with Miner(args.port, args.worker) as worker:
        worker.login(password)
        remaining = args.blocks
        # The outer bound is checked between blocks, never during a submission.
        deadline = time.monotonic() + remaining * (60 + TASK_WAIT + SUBMIT_WAIT)
        while remaining and time.monotonic() < deadline:
            solution = worker.solve('block')
            worker.submit(solution)
            print(json.dumps({'job': solution.args[1],
                              'hash': digest(solution.header)[::-1].hex()}))
            remaining -= 1
            if remaining:
                worker.wait_next(solution.args[1])
        check(remaining == 0, 'local run timed out')


if __name__ == '__main__':
    main()
