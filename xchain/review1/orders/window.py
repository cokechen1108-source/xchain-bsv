"""Seller and relay use the same first possible payment height as the buyer."""
from xchain.m2 import sdk
from .ledger import require

DEFAULT_PAUSE = 30


class NoPaymentWindow(ValueError):
    """Only locally computed, public heights may appear in this message."""


def require_pause(pause):
    require(type(pause) is int and 1 <= pause < 500_000_000, '暂停线错误')
    return pause


def require_window(plan, candidate_height, pause):
    require(plan['expectedHeight'] <= candidate_height, '预计锁款高度晚于下一块，请核对')
    # H counts as confirmation one. At H+5 there must be time for the first payment
    # and strictly more than six blocks before refund. Do not move the signed height.
    window = sdk.refund_window(plan, candidate_height + 5, require_pause(pause))
    if window['paused'] or window['remaining'] <= 6:
        raise NoPaymentWindow(f"锁款满六次确认后已没有可签付款单的时间，停止操作。"
                              f"原退款单最早可在第 {window['earliest']} 块生效。")
