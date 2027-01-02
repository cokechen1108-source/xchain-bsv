"""Compare the seven round6 policy fixtures with a current fast and load pair."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from xchain.round6 import verify as history


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def compare(directory):
    # Keep the historical check against its original records (not current node data).
    history.check_changes()
    checksums = {line[66:]: line[:64] for line in (history.DOC/'SHA256SUMS').read_text().splitlines()}
    archived = history.E/'policy6/after.jsonl'
    history.require(history.digest(archived) == checksums[archived.relative_to(history.DOC).as_posix()], 'historical digest')
    old = {r['case']: r for r in read(archived)}
    old_block = old['block']
    names = ('large-tx', 'zero-memo', 'split-memo', 'tiny-outputs', 'excess-count', 'threshold', 'single')
    for profile in (0, 1):
        rows = read(directory/f'policy-{profile}.jsonl')
        new = {r['case']: r for r in rows}
        history.require(rows[-1]['passed'] and rows[-1]['peers_stopped'], 'incomplete')
        for key in names:
            current = new[key]
            history.require(current['pool'] == old[key]['pool'] and current['block_accepted']
                            and current['peer_agrees'], key)
            if key != 'excess-count' or not profile:
                for field in ('bytes', 'outputs', 'fee_units'):
                    history.require(current[field] == old[key][field], (key, field))
        limit = 9000 if profile else 2048
        history.require(new['at-output-limit']['outputs'] == limit and new['at-output-limit']['pool']
                        and new['excess-count']['outputs'] == limit + 1, 'output boundary')
        block = new['block']
        history.require(block['selected_count'] == block['tx_count'] == old_block['tx_count'] == 130
                        and block['selected_bytes'] == block['tx_bytes'] == old_block['tx_bytes']
                        and old_block['selected_bytes'] < 8_000_000 < block['selected_bytes']
                        and block['peer_agrees'], 'template contents')
        print(json.dumps(dict(chain=rows[-1]['chain'], historical_fast_only=True,
                              historical_sha256=history.digest(archived),
                              previous_selected=old_block['selected_count'],
                              previous_bytes=old_block['selected_bytes'],
                              new_selected=block['selected_count'], new_bytes=block['selected_bytes'],
                              previous_cases=len(names), output_limit=limit, passed=True)))


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('directory', type=Path)
    compare(cli.parse_args().directory)
