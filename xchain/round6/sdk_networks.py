"""Three offline SDK contexts. Stop at the pool's parser before data, sockets or RPC."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

NAMES = {'xchain-pq-v4':'xccl', 'xchain-pq-fast-v4':'xcft', 'xchain-pq-load-v4':'xcld'}


def tagged(tag, payload):
    body = tag + ('1:' if len(payload)==64 else '2:') + payload
    return body + sha256(body.encode('ascii')).hexdigest()[:8]


def pool_parse(account, field):
    from ..m2.mining import stratum
    from ..round3.field import pool

    class Parsed(Exception):
        pass

    argv = ['pool','--address',account,'--data','unused']
    if field:
        argv += ['--field','--worker','user','--pqlan','192.168.50.10/28','--log','unused',
                 '--identity-a','unused','--identity-b','unused']
    else:
        argv += ['--daemon','unused']
    # Both pool paths parse the reward address first. No worker password is required.
    with patch('sys.argv',argv),patch('sys.path',sys.path.copy()), \
         patch.object(pool,'local_node',side_effect=Parsed),patch.object(Path,'mkdir',side_effect=Parsed), \
         patch.dict(os.environ):
        os.environ.pop('XCHAIN_STRATUM_PASSWORD',None)
        try:
            stratum.main()
        except (Parsed,KeyError) as exc:
            if isinstance(exc,KeyError):
                assert exc.args == ('XCHAIN_STRATUM_PASSWORD',)
            return True
        raise AssertionError('must stop before startup')


def test_context():
    from ..m2 import sdk
    field = sdk.network == 'xchain-pq-v4'
    # Public, synthetic byte patterns only. The same key identifiers across all
    # contexts make accidental lock-script changes visible.
    first,second = [sdk.public_address(k*1312) for k in ('00','01')]
    both = sdk.joint_address(second,first)
    tag = NAMES[sdk.network]
    assert first.startswith(tag+'1:') and both.startswith(tag+'2:')
    assert sdk.members(both)==sorted((first,second))
    source = dict(address=second,txid='01'*32,vout=0,value=1000000)
    assert pool_parse(first,field)
    denied = []
    for kind, own in [('single',first),('dual',both)]:
        for foreign in [*NAMES.values(),'xcpq']:
            if foreign == tag:
                continue
            wrong = tagged(foreign,own[6:-8])
            if foreign=='xcpq':
                assert sdk.read_legacy_address(wrong)==own
            for label,op,args in [('sdk',sdk.lock_hex,(wrong,)),
                                  ('payment',sdk.payment,(source,wrong,10000,137)),
                                  ('pool',pool_parse,(wrong,field))]:
                try:
                    op(*args)
                except ValueError as exc:
                    assert '地址不属于当前网络' in str(exc)
                    denied.append(dict(parser=label,kind=kind,prefix=wrong[:6],message=str(exc)))
                else:
                    raise AssertionError('foreign prefix accepted')
    try:
        pool_parse(both,field)
    except ValueError as exc:
        assert '单签' in str(exc)
    else:
        raise AssertionError('dual reward destination')
    return dict(network=sdk.network,synthetic_field_genesis=field,own=[first[:6],both[:6]],
                locks=[sdk.lock_hex(first),sdk.lock_hex(both)],local_pool_single_accepted=True,
                local_pool_dual_rejected=True,parsing_only=True,denied=denied)


def main():
    if len(sys.argv)>1:
        print(json.dumps(test_context(),ensure_ascii=False))
        return
    rows=[]
    for network in NAMES:
        env = os.environ.copy()
        env.pop('XCHAIN_FIELD_GENESIS',None)
        env.pop('XCHAIN_BENCH8336',None)
        if network=='xchain-pq-v4':
            env['XCHAIN_FIELD_GENESIS']='1'.zfill(64)
        if network=='xchain-pq-load-v4':
            env['XCHAIN_BENCH8336']='1'
        item = json.loads(subprocess.check_output(
            [sys.executable,'-B','-m','xchain.round6.sdk_networks','one'],env=env,text=True))
        assert item['network']==network and len(item['denied'])==18
        rows.append(item)
    assert len({tuple(r['locks']) for r in rows})==1
    assert len({tag for r in rows for tag in r['own']})==6
    print(json.dumps(dict(contexts=rows,distinct_prefixes=6,identical_locks=True,
                          rejected=sum(len(r['denied']) for r in rows),passed=True),
                     ensure_ascii=False,indent=2))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('enable test assertions')
    main()
