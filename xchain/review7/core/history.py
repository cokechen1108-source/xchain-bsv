"""Check both unchanged archives, allowing only the precise new fee line outside them."""
from hashlib import sha256
from pathlib import Path
import runpy

ROOT = Path(__file__).resolve().parents[3]
FIVE = ROOT / 'doc/xchain/PR1-第五轮区块上限1G-20261231'
SIX = ROOT / 'doc/xchain/PR1-第六轮矿池大区块等待-20261231'


def require(value, name):
    if not value:
        raise ValueError(name)


def check_archive(folder, expected):
    manifest = folder / 'SHA256SUMS'
    require(sha256(manifest.read_bytes()).hexdigest() == expected, folder.name)
    seen, changed = set(), []
    for line in manifest.read_text().splitlines():
        digest, name = line.split('  ', 1)
        path = ROOT / name
        require(path.resolve() == path and ROOT in path.parents and name not in seen, name)
        seen.add(name)
        data = path.read_bytes()
        if name == 'src/bitcoind.cpp':
            require(folder == FIVE, name)
            new = (b'    // Isolated networks default to one smallest unit per byte. Explicit policy wins.\n'
                   b'    gArgs.SoftSetArg("-minminingtxfee", "0.00001");')
            require(data.count(new) == 1, name)
            # Verify in memory only. Any other byte changed must fail.
            data = data.replace(new, b'    gArgs.SoftSetArg("-minminingtxfee", "0.00000001");')
            changed.append(name)
        require(sha256(data).hexdigest() == digest, name)
    require(changed == (['src/bitcoind.cpp'] if folder == FIVE else []), 'diff')
    require({p for p in folder.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
            == {ROOT / n for n in seen if folder in (ROOT / n).parents} | {manifest}, 'inventory')
    print(folder.name, len(seen), 'changed outside archive:', changed)


if __name__ == '__main__':
    check_archive(FIVE, 'bf417ccdeed73ddad56d26b1b4b08ec349395088513a29d60944e10b2f8ff480')
    check_archive(SIX, '024cdc320f0db6b08c762d763b4fe7b268b07b71e3454e143997e8c8e447a13d')
    original = runpy.run_path(str(FIVE/'verify.py'))
    original['blocks']()
    original['regression']()
    runpy.run_path(str(SIX/'verify.py'), run_name='__main__')
