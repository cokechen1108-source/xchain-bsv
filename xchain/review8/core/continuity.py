"""Observe continuous loopback operation at an imposed cadence. Not a hashrate test."""
import argparse
from contextlib import closing
import shutil
from time import monotonic, sleep, time

from xchain.recovery.cold_restart import agree, produce, template
from xchain.recovery.fixture import check, lab, log, node, setup


def exercise(key, quick):
    binary, folder = setup('continuity-')
    lock = lab.keylock(key)
    pa, pb = lab.ports(2)
    count, interval = (3, 3) if quick else (16, 120)
    check(shutil.disk_usage(folder).free > (20.1 * 2**30), 'disk reserve')
    with node(binary, folder/'A', 'source', p2p=pa) as a:
        tip, now = lab.GENESIS, int(time())
        for height in range(1, 8):
            tip, body = lab.block(height, tip, lock, stamp=now-(8-height)*120)
            check(a('submitblock', body.hex()) is None and a('getbestblockhash') == tip,
                  'seed block failed')
        with node(binary, folder/'B', 'follow', p2p=pb, peer=pa) as b:
            pair = (a, b)
            agree(pair, 'initial', 7, tip)
            started = last = monotonic()
            samples, gap = 0, 0.
            for n in range(count):
                due = started + n * interval
                while True:
                    stamp = monotonic()
                    gap = max(gap, stamp - last)
                    check(gap <= 15, 'observation gap')
                    for rpc in pair:
                        peers = rpc('getpeerinfo')
                        check(len(peers) == 1 and peers[0]['addr'].startswith('127.0.0.1:')
                              and rpc('getbestblockhash') == tip and not rpc('getrawmempool'),
                              'lost peer or changed tip')
                    samples += 1
                    last = stamp
                    if stamp >= due:
                        break
                    sleep(min(5, due - stamp))
                check(shutil.disk_usage(folder).free > 20 * 2**30, 'low disk')
                tip = produce(pair, f'paced-{n + 1}', lock, n + 8, tip)
            seconds = monotonic() - started
            for name, rpc in zip('AB', pair):
                template(rpc, name, 'final', tip, count+7, False)
            check(seconds >= (count - 1) * interval and monotonic()-last <= 15, 'ended early or gap')
    log('continuity', smoke=quick, sameHost=True, seconds=round(seconds, 3),
        samples=samples, maxGapSeconds=round(gap, 3), plannedSpacing=interval,
        pacedBlocks=count, endHeight=7+count, cleanExit=True, naturalMining=False)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--smoke', action='store_true', help='short tool check only')
    options = cli.parse_args()
    with closing(lab.Key()) as local_key:
        exercise(local_key, options.smoke)
