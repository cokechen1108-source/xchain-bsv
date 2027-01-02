"""Process-pinned v4 order domains, including the operator-provided field identity."""
import os
from xchain.m2 import pq_network as selected, sdk

FIELD_NAME = 'xchain-pq-v4'


def check_domain(requested=None):
    # pq_network validates the canonical hexadecimal value and the field target.
    # Recheck the environment so that removing a pin cannot select another chain.
    if (requested is not None and requested != sdk.network or
            (sdk.network, sdk.genesis) != (selected.CHAIN, selected.GENESIS) or
            os.environ.get('XCHAIN_BENCH8336', '0') != '0'):
        raise ValueError('订单工具与所选网络不一致，禁止压测网和未知网络')
    if sdk.network == FIELD_NAME:
        if not selected.FIELD or os.environ.get('XCHAIN_FIELD_GENESIS') != sdk.genesis:
            raise ValueError('封闭网缺少已核实的创世指纹或指纹已变更')
    elif (sdk.network != selected.FAST_NAME or sdk.genesis != selected.FAST_HASH or
          'XCHAIN_FIELD_GENESIS' in os.environ):
        raise ValueError('仅支持本机快测网或已绑定创世指纹的封闭网')


def node_identity(rpc):
    check_domain()
    info = rpc('getblockchaininfo')
    if info['chain'] != sdk.network or rpc('getblockhash', 0) != sdk.genesis:
        raise ValueError('节点网络或创世块不符，停止订单操作')
    return info


def network_option(parser):
    parser.add_argument('--network', choices=(selected.FAST_NAME, FIELD_NAME),
                        help='核对已选择的网络。封闭网必须同时设置 XCHAIN_FIELD_GENESIS')
