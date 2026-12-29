"""Calculate work using node code and replay deterministic block arrivals. No sockets."""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import shlex
import statistics
import subprocess
import tempfile


def build(directory, dest):
    commands = subprocess.check_output(['ninja','-t','commands','bitcoind'], cwd=directory,
                                        text=True).splitlines()
    flags, = [shlex.split(line) for line in commands if ' -c ' in line and 'src/bitcoind.cpp' in line]
    link = shlex.split(commands[-1])
    source = Path(__file__).resolve().with_suffix('.cpp')
    if Path(flags[-1]).resolve() != source.parents[2]/'src/bitcoind.cpp' or link[:2] != [':','&&'] or link[-2:] != ['&&',':']:
        raise RuntimeError('use the trusted local Ninja tree, inspect changed build rules')
    obj, exe = dest/'difficulty.o', dest/'difficulty'
    link = link[2:-2]
    link[link.index(flags[flags.index('-o')+1])] = str(obj)
    link[link.index('-o')+1] = str(exe)
    subprocess.run([*flags[:flags.index('-MD')], '-c', source, '-o', obj], cwd=directory, check=True)
    subprocess.run(link, cwd=directory, check=True)
    return exe


def summarize(rows):
    if len(rows) != 1200 or rows[-1][0] != 1200:
        raise ValueError('incomplete simulation')
    # The first of at least 144 consecutive samples through the end in [96,144].
    last_bad = max([147] + [h for h, bits, seconds, *_ in rows[147:] if not 96 <= seconds <= 144])
    first = last_bad + 1 if last_bad <= len(rows)-144 else None
    return dict(blocks=len(rows), initial_mean_s=statistics.mean(row[2] for row in rows[:147]),
                stable_from_height=first, blocks_after_bootstrap=first-147 if first else None,
                elapsed_after_bootstrap_s=rows[first-1][4]-rows[146][4] if first else None,
                final_144_mean_s=statistics.mean(row[2] for row in rows[-144:]),
                max_interval_s=max(row[2] for row in rows), max_future_s=max(row[5] for row in rows),
                stalled=False, final_bits=rows[-1][1])


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--build', type=Path, required=True)
    cli.add_argument('--th', type=Decimal, required=True, help='total TH/s, not per machine')
    cli.add_argument('--out', type=Path, required=True)
    args = cli.parse_args()
    rate = args.th*10**12
    if not rate.is_finite() or not 1 <= rate <= (2**64-1)//120 or rate != int(rate):
        cli.error('provide whole hashes per second in the supported range')
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(args.build.resolve(), Path(tmp).resolve())
        output = subprocess.check_output([exe, str(int(rate))], text=True)
    (args.out/'series.txt').write_text(output)
    head, *data = output.splitlines()
    _, hashes, bits, target, work, difficulty = head.split()
    results = dict(hashes_per_s=int(hashes), expected_hashes=int(rate)*120, bits='0x'+bits,
                   target=target, work=int(work,16), expected_s=int(work,16)/int(rate),
                   difficulty=float(difficulty),
                   node_sha256=sha256((args.build/'src/bitcoind').read_bytes()).hexdigest())
    if data:
        _, consistency, check, standard, limit, normal, high, tx, template = data.pop(0).split()
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from xchain.round3.genesis import header, hash256
        if hash256(header(0, 0, bytes(8)))[::-1].hex() != template:
            raise ValueError('genesis template mismatch')
        results['unsealed_template_matches'] = True
        results.update(consistency=int(consistency), candidate_check=int(check),
                       standard=int(standard), pow_limit=limit, checks=[int(normal),int(high),int(tx)])
        groups = {}
        for line in data:
            _, multiple, h, compact, interval, seconds, wall, drift, stamp = line.split()
            groups.setdefault(multiple, []).append((int(h),compact,int(interval),float(seconds),
                                                    float(wall),int(drift),int(stamp)))
        if set(groups) != {'0.5','1','2','10'}:
            raise ValueError('scenarios')
        results['scenarios'] = {k:summarize(group) for k,group in groups.items()}
    text = json.dumps(results,indent=2)
    (args.out/'summary.json').write_text(text+'\n')
    print(text)


if __name__ == '__main__':
    main()
