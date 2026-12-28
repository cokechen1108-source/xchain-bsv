"""Relink the targeted upstream tests with this build, without modifying test_bitcoin."""
import os
from pathlib import Path
import shlex
import subprocess as sp
import sys

work=Path(sys.argv[1]).resolve(strict=True)
build=Path(sys.argv[2]).resolve(strict=True)
for d in ['home','tmp']: (work/d).mkdir(exist_ok=True)
os.environ.update(HOME=str(work/'home'),TMPDIR=str(work/'tmp'))
os.chdir(build)
support='test_bitcoin_main test_bitcoin testutil dummy_config jsonutil sigutil scriptflags'.split()
suites="""array_parser cmpct_size fixed_len_parser fixed_len_multi_parser single_seg_parser
tx_parser txs_parser block_parser blocktxn_parser cmpctblock_parser prefilled_tx_parser
prefilled_txs_parser msg_parser_buffer pow arith_uint256 uint256 amount serialize
sighashtype merkle transaction blockencodings""".split()
objects=['src/test/CMakeFiles/test_bitcoin.dir/'+s+'.cpp.o' for s in support+[s+'_tests' for s in suites]]
print('Upstream suites',suites,flush=True)
sp.run(['ninja','-j2',*objects],check=True)
link=shlex.split(sp.check_output(['ninja','-t','commands','test_bitcoin'],text=True).splitlines()[-1])
if link[:2]!=[':', '&&'] or link[-2:]!=['&&',':'] or not all(o in link for o in objects):
    raise RuntimeError('Unexpected upstream link command')
cmd=[arg for arg in link[2:-2] if not arg.endswith('.cpp.o') or arg in objects]
binary=work/'test_selected'
cmd[cmd.index('-o')+1]=str(binary)
sp.run(cmd,check=True)
for selection in ('!transaction_tests/test_big_transaction:!merkle_tests/merkle_test',
                  'transaction_tests/test_big_transaction:merkle_tests/merkle_test'):
    sp.run([str(binary),'--color_output=no','--report_level=short',
            '--log_level=message','--run_test='+selection],check=True,timeout=300)
