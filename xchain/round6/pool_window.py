"""Offline field RPC boundary tests. The node consensus must not depend on wall clock age."""
import json
from unittest.mock import patch

from ..round3.field.pool import guarded_mining_rpc


def main():
    stamp = 1798502400
    for age, height in ((-1,0),(0,0),(86399,0),(86400,0),(86401,0),(86400,1),(172800,700)):
        calls = []
        def synthetic(method,*params):
            if method=='getblockcount':
                return height
            calls.append(method)
            return method
        guarded = guarded_mining_rpc(synthetic, stamp)
        allowed = age >= 0 and (height>0 or age<86400)
        with patch('xchain.round4.field.time.time',return_value=stamp+age):
            for method, args in [('getblocktemplate',()), ('getblocktemplate',({'mode':'proposal'},)),
                                 ('submitblock',('synthetic',))]:
                try:
                    result = guarded(method,*args)
                except ValueError as exc:
                    if allowed or ('未来' if age<0 else '24 小时') not in str(exc):
                        raise
                else:
                    if not allowed or result!=method:
                        raise AssertionError((method, age, height))
        if len(calls)!=(3 if allowed else 0):
            raise AssertionError('blocked RPC reached the node')
        print(json.dumps(dict(mock=True,age_s=age,height=height,allowed=allowed,
                              forwarded=calls,passed=True)))


if __name__=='__main__':
    main()
