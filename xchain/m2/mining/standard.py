"""Peripheral output policy only. Historical decoding must not depend on this check."""
if __package__:
    from .light import outputs
else:
    from light import outputs

MAX_OUTPUTS = 2048  # Includes change and data, even on the isolated load chain.


class OutputError(ValueError):
    pass


def subsidy(height):
    """Pool-side check of the existing five-block distribution for non-genesis blocks."""
    if type(height) is not int or not 1 <= height <= 0x7fffffff:
        raise OutputError('reward')
    if height < 5:
        return 0
    base, extra = divmod(5_000_000_000 >> (height // 1_050_000), 5)
    return base + int(height % 5 < extra)


def key(script):
    return len(script) == 37 and script.startswith(b'\x76\xa8\x20') and script.endswith(b'\x88\xac')


def payment(script):
    return key(script) or (len(script) == 74 and script.startswith(b'\x76\xa8\x20')
                           and script[35:37] == b'\x88\xad' and key(script[37:])
                           and script[3:35] < script[40:72])


def check_outputs(raw, *, reward=None):
    try:
        rows = outputs(raw)
    except (ValueError, IndexError):
        raise OutputError('framing') from None
    if not rows:
        raise OutputError('empty')
    if len(rows) > MAX_OUTPUTS:
        raise OutputError('count')
    if reward is not None:
        height, amount, payout = reward
        # Work.build checks subsidy + exact template fees. Never apply ordinary
        # payment dust policy to the matched single coinbase output.
        if (raw[4:41] != b'\x01' + bytes(32) + b'\xff'*4 or
                type(amount) is not int or amount < subsidy(height) or
                not key(payout) or rows != [(amount, payout)]):
            raise OutputError('reward')
        return
    left, previous = 65536, None
    for value, script in rows:
        if script == previous or payment(script):
            previous = script
            if value < 10:
                raise OutputError('dust')
        elif script.startswith((b'\x6a', b'\x00\x6a')):
            left -= len(script)
            if value or left < 0:
                raise OutputError('data')
        else:
            raise OutputError('script')


def warning(raw):
    """Non-blocking annotation for a historical transaction."""
    try:
        check_outputs(raw)
    except OutputError as exc:
        return '历史交易输出不符合当前打包规则：' + str(exc)
    return None
