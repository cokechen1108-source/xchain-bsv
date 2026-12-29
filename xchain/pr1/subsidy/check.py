"""Independently check the reward schedule in an existing local Ninja build."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
OLD_REWARD = 5_000_000_000
OLD_PERIOD = 210_000


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def probe(build, folder):
    """Only substitute the executable entry point in the trusted local build recipe."""
    commands = subprocess.check_output(['ninja', '-t', 'commands', 'bitcoind'],
                                       cwd=build, text=True).splitlines()
    compile_args, = [shlex.split(line) for line in commands
                     if ' -c ' in line and 'src/bitcoind.cpp' in line]
    link = shlex.split(commands[-1])
    require(link[:2] == [':', '&&'] and link[-2:] == ['&&', ':'],
            'Expected an unmodified CMake/Ninja executable link rule')
    link = link[2:-2]
    require(compile_args[-2] == '-c' and Path(compile_args[-1]).resolve() ==
            HERE.parents[2] / 'src/bitcoind.cpp', 'Different source tree')
    target = compile_args[compile_args.index('-o') + 1]
    require(target.endswith('/bitcoind.cpp.o') and link.count(target) == 1,
            'Missing daemon entry point')
    daemon = build / link[link.index('-o') + 1]
    server_lib = build / 'src/libserver.a'
    require(daemon == build / 'src/bitcoind' and 'src/libserver.a' in link,
            'Unexpected daemon link command')
    obj, exe = folder / 'probe.o', folder / 'probe'
    # Keep compilers from writing dependencies, objects or binaries inside the build.
    flags = compile_args[:compile_args.index('-MD')]
    require(not set(flags).intersection({'-o', '-MT', '-MF', '-c'}), 'Unexpected compiler options')
    link[link.index(target)] = str(obj)
    link[link.index('-o') + 1] = str(exe)
    inputs = {'daemon': daemon, 'libserver': server_lib, 'probe.cpp': HERE / 'probe.cpp'}
    hashes = {name: digest(path) for name, path in inputs.items()}
    subprocess.run([*flags, '-c', HERE / 'probe.cpp', '-o', obj], cwd=build, check=True)
    subprocess.run(link, cwd=build, check=True)
    data = subprocess.check_output([exe], cwd=folder, text=True)
    require(hashes == {name: digest(path) for name, path in inputs.items()},
            'Node changed during the check')
    return hashes, data


def read_output(data):
    results = {}
    for line in data.splitlines():
        kind, *fields = line.split()
        if kind == 'network':
            name, genesis, *numbers = fields
            (spacing, period, frequency, coinbase, h0, h1, pre64, post64, max_height) = map(int, numbers)
            require(name not in results and pre64 == post64 == max_height == 0,
                    'Unexpected subsidy at high heights')
            current = dict(genesis=genesis, seconds_per_block=spacing, blocks_per_period=period,
                           block_frequency=frequency, genesis_output=coinbase,
                           height_0_formula=h0, height_1=h1, epochs=[])
            results[name] = current
        else:
            require(kind == 'epoch', 'Unexpected probe output')
            (index, start, end, end_reward, next_reward, total, last, irregular, *groups) = map(int, fields)
            require(index == len(current['epochs']) and irregular == 0, 'Nonrepeating reward group')
            current['epochs'].append(dict(epoch=index, start=start, end=end,
                                          first_group=groups[:frequency], group=groups[frequency:],
                                          end_reward=end_reward, next_reward=next_reward,
                                          total=total, last_positive_height=last))
    return results


def audit(results):
    require(set(results) == {'main', 'xchain-pq-v4', 'xchain-pq-fast-v4', 'xchain-pq-load-v4'}, 'Unexpected networks')
    for name, info in results.items():
        frequency = 1 if name == 'main' else 5
        period = OLD_PERIOD * frequency
        require(info['seconds_per_block'] * frequency == 600 and info['blocks_per_period'] == period
                and info['block_frequency'] == frequency, 'Changed time schedule')
        require(info['genesis_output'] == (OLD_REWARD if name == 'main' else 0)
                and info['height_0_formula'] == OLD_REWARD
                and info['height_1'] == (OLD_REWARD if name == 'main' else 0),
                'Genesis discrepancy')
        require(len(info['epochs']) == 34, 'Incomplete subsidy sweep')
        for index, row in enumerate(info['epochs']):
            base = OLD_REWARD // (2 ** index)
            each, extra = divmod(base, frequency)
            group = [each + 1] * extra + [each] * (frequency - extra)
            first = [OLD_REWARD] + [0] * (frequency - 1) if index == 0 else group
            start = index * period
            end = start + period - 1
            expected_last = end if each else end - frequency + extra if extra else -1
            require(row['first_group'] == first and row['group'] == group and
                    row['total'] == OLD_PERIOD * base and
                    row['start'] == start and row['end'] == end and
                    row['last_positive_height'] == expected_last and row['end_reward'] == group[-1]
                    and row['next_reward'] == (base // 2 + frequency - 1) // frequency,
                    f'Unexpected subsidy in {name} period {index}')
        info['heights_checked'] = sum(e['end'] - e['start'] + 1 for e in info['epochs'])
        info['nominal_total'] = sum(e['total'] for e in info['epochs'])
        # ConnectBlock deliberately skips genesis transactions on both chains.
        info['from_height_1_ceiling'] = info['nominal_total'] - info['height_0_formula']
    old, new = results['main'], results['xchain-pq-v4']
    fast = results['xchain-pq-fast-v4']
    load = results['xchain-pq-load-v4']
    require(len({new['genesis'], fast['genesis'], load['genesis']}) == 3 and
            new['epochs'] == fast['epochs'] == load['epochs'],
            'Unexpected fast-chain schedule')
    # Arithmetic only. Never publish a template digest as an active genesis.
    new['genesis'] = None
    new['unsealed_template'] = True
    delta = new['from_height_1_ceiling'] - old['from_height_1_ceiling']
    require(delta == 0 and new['nominal_total'] == old['nominal_total'], 'Supply mismatch')
    return dict(nominal_equal=new['nominal_total'] == old['nominal_total'],
                from_height_1_equal=delta == 0, from_height_1_delta=delta,
                period_target_seconds=OLD_PERIOD * 600, units_per_coin=100_000_000,
                networks=results)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--scratch', type=Path, required=True)
    args = parser.parse_args()
    directory = Path(tempfile.mkdtemp(dir=args.scratch.resolve(), prefix='compiled-'))
    hashes, data = probe(args.build.resolve(), directory)
    report = audit(read_output(data))
    report['sha256'] = hashes
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == '__main__':
    main()
