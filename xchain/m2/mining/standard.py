"""Peripheral output policy only. Historical decoding must not depend on this check."""
if __package__:
    from .light import outputs
else:
    from light import outputs


class OutputError(ValueError):
    pass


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
    if reward is not None:
        height, amount, payout = reward
        # Only the four mandatory zero-subsidy bootstrap blocks have no payment.
        if (not key(payout) or rows != [(amount, payout)] or
                (amount < 10 and not (1 <= height < 5 and amount == 0))):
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
