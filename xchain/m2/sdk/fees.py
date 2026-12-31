"""Display-only, per-transaction check. Never change a signed plan or its price."""
from decimal import Decimal


def node_rate(rpc):
    try:
        rate = Decimal(str(rpc('getsettings')['minminingtxfee'])) * 100000000
        if rate == int(rate) and 0 <= rate <= 2**53 - 1:
            return int(rate)
    except Exception:
        pass
    return None


def fee_check(size, fee, minimum=None):
    rate = 1000 if minimum is None else minimum
    if (not all(type(n) is int and 0 <= n < 2**53 for n in (rate, size, fee))
            or not 1 <= size <= 1000000):
        raise ValueError('无效的交易大小或费用')
    threshold = max(int(rate > 0), size * rate // 1000)
    message = ('未读到节点当前值，按默认每千字节 1000 估算。' if minimum is None else '')
    message += f'手续费 {fee}，本笔打包门槛 {threshold}，均为最小单位。'
    if fee < threshold:
        message += '低于门槛，可能一直没人打包。可以取消，确认接受风险后再继续。'
    return dict(bytes=size, fee=fee, rate=rate, threshold=threshold, low=fee < threshold,
                fallback=minimum is None, message=message)
