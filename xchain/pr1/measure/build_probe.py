"""Build a test-only executable from an already-built, trusted local Ninja tree."""
import argparse
from pathlib import Path
import shlex
import subprocess

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument('build', type=Path)
parser.add_argument('destination', type=Path)
args = parser.parse_args()
dest = args.destination.resolve()
dest.mkdir(mode=0o700, exist_ok=False)
src = here.parents[2] / 'src/script/pq_signature.cpp'
code = src.read_text()
for original, replacement in (
    ('EVP_DigestVerify(md.get()', 'pr1::measure(md.get()'),
    ('    const auto result = VerifyScript(', '    pr1::Probe probe{keys};\n    const auto result = VerifyScript('),
):
    if code.count(original) != 1:
        raise ValueError('source changed, inspect timing locations')
    code = code.replace(original, replacement)
scratch = dest/'measured.cpp'
scratch.write_text(code)
commands = subprocess.check_output(['ninja', '-t', 'commands', 'bitcoind'],
                                   cwd=args.build, text=True).splitlines()
compile_cmd, = [shlex.split(c) for c in commands if ' -c ' in c and str(src) in c]
obj = str(dest/'measured.o')
subprocess.run(compile_cmd[:compile_cmd.index('-MD')] + ['-include', str(here/'probe.hpp'),
               '-o', obj, '-c', str(scratch)], cwd=args.build, check=True)
link, = [shlex.split(c) for c in commands if ' -o src/bitcoind ' in c]
if link[:2] != [':', '&&'] or link[-2:] != ['&&', ':']:
    raise ValueError('inspect local linker command')
link = link[2:-2]
link[link.index('src/bitcoind')] = str(dest/'bitcoind')
link.insert(link.index('-o'), obj)
subprocess.run(link, cwd=args.build, check=True)
