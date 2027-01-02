"""Real loopback cold starts. Only fixture block timestamps are backdated."""
import argparse
from contextlib import closing, contextmanager
import time

from .fixture import check, lab, log, node, setup
from xchain.m2.mining import stratum
from xchain.round3.field.pool import guarded_mining_rpc


@contextmanager
def pair(binary, root, stage, age=None):
    pa, pb = lab.ports(2)
    with node(binary, root/'A', stage, age=age, p2p=pa) as a, \
            node(binary, root/'B', stage, p2p=pb, peer=pa) as b:
        def connected():
            for rpc in (a, b):
                peers = rpc('getpeerinfo')
                if len(peers) != 1 or not peers[0]['version']:
                    return False
                check(peers[0]['addr'].startswith('127.0.0.1:'), 'unexpected peer')
            return True
        lab.wait(connected, 'peer handshake')
        yield a, b


def agree(nodes, stage, height, tip, peers=1):
    works = []
    for name, rpc in zip('AB', nodes):
        lab.wait(lambda: rpc('getbestblockhash') == tip, stage+' sync '+name)
        info = rpc('getblockchaininfo')
        check(info['blocks'] == info['headers'] == height and not info['pruned'] and
              info['bestblockhash'] == rpc('getblockhash', height) == tip, 'unexpected chain')
        tips = rpc('getchaintips')
        check(len(tips) == 1 and tips[0]['hash'] == tip and tips[0]['status'] == 'active', 'competing tip')
        check(rpc('getconnectioncount') == peers, 'peer count')
        works.append(info['chainwork'])
    check(works[0] == works[1], 'different chainwork')
    stamp = nodes[0]('getblockheader', tip)['time']
    now = int(time.time())
    log('agreement', stage=stage, height=height, tip=tip, chainwork=works[0], peersEach=peers,
        activeTipsEach=1, time=now, stamp=stamp, ageSeconds=now-stamp)
    return now-stamp


def template(rpc, name, stage, tip, height, blocked):
    reply = rpc('getblocktemplate', reject=blocked)
    if blocked:
        check(reply['code'] == -10, ('expected IBD', reply))
    else:
        check(reply['height'] == height+1 and reply['previousblockhash'] == tip, 'wrong template')
    log('template', node=name, stage=stage, time=int(time.time()),
        error=reply if blocked else None, nextHeight=None if blocked else reply['height'])


def produce(nodes, stage, lock, height, parent):
    a, _ = nodes
    rpc = guarded_mining_rpc(a, a('getblockheader', lab.GENESIS)['time'])
    start = time.monotonic()
    work = stratum.Work.build(rpc, lock)
    check(work is not None and work.state[0] == parent and
          work.reward[0] == height and abs(work.stamp-int(time.time())) < 60, 'stale work')
    for nonce in range(1_000_000):
        header, coinbase = work.assemble(bytes(8), nonce)
        if int.from_bytes(lab.double(header), 'little') <= stratum.target(work.bits):
            break
    else:
        raise AssertionError('fast test work exhausted')
    work.validate_body(coinbase)
    wire = (header+work.count+coinbase+work.wires).hex()
    check(rpc('getblocktemplate', {'mode': 'proposal', 'data': wire}) is None, 'proposal')
    check(rpc('submitblock', wire) is None, 'submit')
    tip = lab.txid(header)
    agree(nodes, stage, height, tip)
    log('accepted', stage=stage, height=height, parent=parent, tip=tip,
        templateTime=work.stamp, proposal=True, submissions=1,
        workToAgreementSeconds=round(time.monotonic()-start, 3))
    return tip


def run(hours, lock):
    binary, root = setup(f'cold-{hours}h-')
    # Both nodes had the same history before the outage. An IBD node may
    # ignore getheaders from a blank peer. Only seed the *old* history here.
    with node(binary, root/'A', 'seed') as a, node(binary, root/'B', 'seed') as b:
        last = int(time.time()) - hours*3600
        tip = lab.GENESIS
        for h in range(1, 8):
            tip, raw = lab.block(h, tip, lock, stamp=last-(7-h)*120)
            for rpc in (a, b):
                check(rpc('submitblock', raw.hex()) is None and
                      rpc('getbestblockhash') == tip, 'seed block')
        agree((a, b), 'seed', 7, tip, peers=0)

    with pair(binary, root, 'default') as nodes:
        actual = agree(nodes, 'default', 7, tip)
        check((actual > 86400) == (hours > 24), 'unexpected age')
        for name, rpc in zip('AB', nodes):
            template(rpc, name, 'default', tip, 7, hours > 24)
        if hours < 24:
            tip = produce(nodes, 'ordinary', lock, 8, tip)
    if hours == 72:
        with pair(binary, root, 'insufficient', 172800) as nodes:
            agree(nodes, 'insufficient', 7, tip)
            for name, rpc in zip('AB', nodes):
                template(rpc, name, 'insufficient', tip, 7, True)
    if hours > 24:
        with pair(binary, root, 'emergency', 172800 if hours == 25 else 345600) as nodes:
            agree(nodes, 'emergency', 7, tip)
            template(nodes[1], 'B', 'emergency', tip, 7, True)
            template(nodes[0], 'A', 'emergency', tip, 7, False)
            tip = produce(nodes, 'first', lock, 8, tip)
            template(nodes[1], 'B', 'follow', tip, 8, False)
    with pair(binary, root, 'normal') as nodes:
        agree(nodes, 'normal', 8, tip)
        for name, rpc in zip('AB', nodes):
            template(rpc, name, 'normal', tip, 8, False)
        for h in (9, 10):
            tip = produce(nodes, f'normal-{h}', lock, h, tip)
        for name, rpc in zip('AB', nodes):
            template(rpc, name, 'final', tip, 10, False)
    log('passed', hours=hours, finalHeight=10, tip=tip)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hours', type=int, required=True, choices=(23, 25, 72))
    with closing(lab.Key()) as key:
        run(parser.parse_args().hours, lab.keylock(key))
