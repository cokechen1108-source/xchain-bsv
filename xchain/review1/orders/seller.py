"""Private seller service for the isolated v4 fast and field networks. 需独立专家审查。"""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import sys
import time
import traceback

from xchain.m2 import sdk
from . import history
from .ledger import Ledger, require
from .network import node_identity
from .window import DEFAULT_PAUSE, require_pause, require_window

NOTICE = '提前发出不等于保证到账'
EARLY = 3
REMIND = 5
IDLE_SECONDS = 600
TERMS = '锁款满六次确认并已收单时，卖家将在最终截止前 3 块尝试自动结账，提前 5 块提醒。短窗口首单在下次检查结账。' + NOTICE
WARNING = '已到领款截止高度，尚未确认，可能与退款竞争。' + NOTICE


# Log only a known category, the public lock ID and the innermost application
# call site. Exception text, arguments, locals and absolute paths may be sensitive.
_WATCH_ERRORS = (json.JSONDecodeError, FileNotFoundError, PermissionError, TimeoutError,
                 ConnectionRefusedError, ConnectionResetError, ConnectionError, OSError,
                 UnicodeError, ValueError, KeyError, IndexError, TypeError, RuntimeError, Exception)


def _watch_error(txid, error):
    try:
        category = next(kind.__name__ for kind in _WATCH_ERRORS if isinstance(error, kind))
        if sys.stderr is None:
            return
        root = Path(__file__).parents[2]
        site = dict(file='xchain/review1/orders/seller.py', line=error.__traceback__.tb_lineno)
        for frame, lineno in traceback.walk_tb(error.__traceback__):
            path = Path(frame.f_code.co_filename)
            if path.is_relative_to(root) and frame.f_code.co_name != 'require':
                site = dict(file=path.relative_to(root.parent).as_posix(), line=lineno)
        # Ledger.lock_ids has already restricted txid to 64 lowercase hexadecimal characters.
        print(json.dumps(dict(event='watch_error', lockId=txid, error=category, **site)),
              file=sys.stderr, flush=True)
    except Exception:
        # A closed diagnostic stream must not stop this or the next order.
        pass


def _buyer(plan, proof, buyer):
    require(sdk.verify_share(plan, proof) and sdk.public_address(proof['publicKey']) == buyer,
            '买家签字不符')


def _amount(coin):
    return Decimal(str(coin['value'])) * 100_000_000


def _view(row):
    # Explicit allowlist. Never return the buyer proof, seller proof, or signed claim.
    progress = dict(row['progress'])
    deadline = progress['deadline']
    if deadline is not None:
        left = deadline - progress['tip']
        progress.update(autoCloseHeight=deadline - EARLY, blocksToDeadline=max(0, left),
                        blocksToClose=max(0, left - EARLY))
        if left <= REMIND and progress['state'] not in ('PAID', 'REFUNDED', 'CHECK_REQUIRED', 'SPENT_UNKNOWN'):
            progress['notice'] = (f'自动结账高度 {deadline-EARLY}，距提前结账还剩 {max(0, left-EARLY)} 块，'
                                  f'距最终截止还剩 {max(0, left)} 块。' + progress['notice'])
    if progress['state'] == 'UNLOCK_REQUIRED':
        progress['notice'] = '请解锁卖家钱包。' + progress['notice']
    return dict(phase=row['phase'], pause=row.get('pause', DEFAULT_PAUSE),
                highest=row['best']['plan']['outputs'][0]['value']
                if row['best'] else 0, claimId=row['claim']['transaction']['txid']
                if row['claim'] else None, **progress)


class Seller:
    initialize = staticmethod(Ledger.initialize)

    def __init__(self, root, wallet, rpc, pause=30, *, receipt=None, journal=None):
        node_identity(rpc)
        require_pause(pause)  # Retained for callers of the old constructor. Orders own the policy.
        self.store = Ledger(root, receipt=receipt, journal=journal)
        self.wallet = None if isinstance(wallet, str) else wallet
        self.owner = wallet if self.wallet is None else wallet.address
        require(len(sdk.members(self.owner)) == 1, '需要卖家单签地址')
        self.rpc = rpc
        # Keep an in-process floor in addition to the persistent journal.
        self._open_highest = {}
        self._idle_until = None

    def _expire_if_idle(self):
        if self._idle_until is not None and time.monotonic() >= self._idle_until:
            self._idle_until = None
            wallet, self.wallet = self.wallet, None
            sdk.destroy_wallet(wallet)

    def _read(self, source, *, allow_new=False):
        row = self.store.read(source, allow_new=allow_new)
        txid = source['txid']  # Ledger only admits output zero of each lock.
        floor = self._open_highest.get(txid, 0)
        if row is None:
            require(not floor, '已收单的锁款记录丢失或回退，只读核对')
            return None
        require(row['owner'] == self.owner, '卖家不符')
        highest = _view(row)['highest']
        require(highest >= floor, '累计付款额低于本次运行已核对金额，疑似回退，只读核对')
        if row['phase'] == 'SEALED':
            self._open_highest.pop(txid, None)  # Now covered by the checkout receipt.
        elif highest:
            self._open_highest[txid] = highest
        return row

    def _tip(self):
        info = node_identity(self.rpc)
        return info['blocks'], info['bestblockhash']

    def _before_lock(self, lock, plan, pause):
        """Only the unsigned parent intent is shared. Its txid remains untrusted until confirmed."""
        height, block = self._tip()
        require(self.wallet, '卖家未解锁')
        require_window(plan, height + 1, pause)
        parent, source = lock['source'], plan['source']
        coin = self.rpc('gettxout', parent['txid'], parent['vout'], True)
        require(coin and coin['bestblock'] == block and
                coin['confirmations'] >= (500 if coin['coinbase'] else 1) and
                coin['scriptPubKey']['hex'] == sdk.lock_hex(parent['address']) and
                _amount(coin) == parent['value'], '买家原资金不符、不可用或未确认')
        require(self.rpc('gettxout', source['txid'], source['vout'], False) is None and
                self.rpc('gettxout', source['txid'], source['vout'], True) is None and
                self.rpc('getbestblockhash') == block, '锁款已出现或链头已变，暂停核对')
        return height

    def prepare(self, lock_plan, refund_plan, buyer_share, *, pause=DEFAULT_PAUSE):
        """Return only the prescribed deferred refund. Never receive the signed parent."""
        self._tip()  # Also pin cached replies to the current node.
        require_pause(pause)
        lock, plan, share = deepcopy((lock_plan, refund_plan, buyer_share))
        sdk.quote(lock)
        sdk.quote(plan)
        require(plan.get('kind') == 'refund' and 'kind' not in lock, '需要锁款与延时退款计划')
        buyer, source = plan['buyer'], plan['source']
        require(lock['source']['address'] == buyer and lock['rate'] == plan['rate'] and
                source['vout'] == 0 and
                lock['outputs'][0] == dict(value=source['value'], address=source['address']) and
                source['address'] == sdk.joint_address(buyer, self.owner), '退款未绑定买家和锁款')
        _buyer(plan, share, buyer)
        with self.store.writer():
            existing = self._read(source, allow_new=True)
            if existing is not None:
                require(existing.get('pause', DEFAULT_PAUSE) == pause, '本单暂停线已固定，拒绝更改')
                cached = existing['refund']
                require(existing['owner'] == self.owner and existing['lock'] == lock and
                        cached['plan'] == plan and cached['shares'][0] == share and
                        sdk.verify_transaction(plan, cached['shares'], cached['transaction']),
                        '同一锁款的退款已固定')
                return cached
            height = self._before_lock(lock, plan, pause)
            self.store.confirm()
            shares = [share, sdk.sign_plan(self.wallet, plan)]
            refund = dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))
            row = dict(owner=self.owner, pause=pause, lock=lock, refund=refund, best=None, anchor=None,
                       phase='OPEN', claim=None, progress=dict(state='WAIT_LOCK', tip=height,
                       deadline=None, attempts=0, missed=False, notice=NOTICE))
            self.store.save(source, row)
            return refund

    def _observe(self, source, row):
        """Inspect confirmed UTXOs, independent of the node's volatile mempool."""
        tip, block = self._tip()
        coin = self.rpc('gettxout', source['txid'], source['vout'], False)
        progress = row['progress']
        if progress['state'] == 'CHECK_REQUIRED':
            return False
        progress['tip'] = tip
        anchor = row['anchor']
        try:
            if anchor and (tip < anchor['height'] or
                           self.rpc('getblockhash', anchor['height']) != anchor['block']):
                raise history.Conflict()
            if coin is None:
                history.observe(self.rpc, row, tip, block)
            elif progress.get('settlement') or progress['state'] in ('PAID', 'REFUNDED'):
                # Older rows may still lack a block stamp. A live lock is inconsistent
                # with their previously confirmed result, never an invitation to retry.
                raise history.Conflict()
        except history.Conflict:
            # Never withdraw a receipt on transport failure or a moving snapshot.
            require(self.rpc('getbestblockhash') == block, '链头变化，请重新核账')
            if 'settlement' in progress:
                row['disputed'] = progress.pop('settlement')
                progress.pop('spentAgain', None)
            progress.update(state='CHECK_REQUIRED', paused=True,
                            notice='锁款或结算所在块变动，或证据冲突。撤回原结论，停止重发并人工核对。' + NOTICE)
            self.store.save(source, row)
            return False
        if coin is not None:
            confirmations = coin['confirmations']
            require(coin['bestblock'] == block and confirmations > 0 and not coin['coinbase']
                    and _amount(coin) == source['value'] and
                    coin['scriptPubKey']['hex'] == sdk.lock_hex(source['address']), '锁款核对不符')
            height = tip + 1 - confirmations
            observed = dict(height=height, block=self.rpc('getblockhash', height))
            require(not anchor or anchor == observed, '锁款高度变化，人工核对')
            row['anchor'] = observed
            window = sdk.refund_window(row['refund']['plan'], tip, row.get('pause', DEFAULT_PAUSE))
            deadline = min(height + 31, window['earliest'] - 6)
            paused = window['paused'] or confirmations < 6 or tip >= deadline
            progress.update(state='PAUSED' if paused else 'READY', height=height,
                            confirmations=confirmations, deadline=deadline,
                            remaining=window['remaining'], paused=paused)
        require(self.rpc('getbestblockhash') == block, '链头变化，请重新核账')
        if progress['deadline'] is not None and tip >= progress['deadline'] and row['best'] and \
                progress['state'] != 'PAID':
            progress['missed'] = True
        if progress['state'] == 'PAID':
            progress['notice'] = '曾经已收款。' + ('已再花出。' if progress['spentAgain'] else '') + NOTICE
        elif progress['state'] == 'REFUNDED':
            progress['notice'] = ('曾经已退款，停止重发领钱单。' +
                                  ('已再花出。' if progress['spentAgain'] else '') + NOTICE)
        elif progress['state'] == 'SPENT_UNKNOWN':
            progress['notice'] = '锁款已不可用，停止重发并人工核对。' + NOTICE
        else:
            progress['notice'] = WARNING if progress['missed'] else NOTICE
        return coin is not None

    def accept(self, plan, buyer_share):
        """Only the buyer signs during delivery. Amount, never sequence number, determines latest."""
        plan, share = deepcopy((plan, buyer_share))
        sdk.quote(plan)
        source = plan['source']
        with self.store.writer():
            row = self._read(source)
            refund = row['refund']['plan']
            require(row['phase'] == 'OPEN' and plan.get('kind') == 'cumulative' and
                    plan['seller'] == self.owner and plan['rate'] == refund['rate'],
                    '未开放交付或订单收款人、费率不符')
            _buyer(plan, share, refund['buyer'])
            require(plan['outputs'][0]['value'] > _view(row)['highest'], '累计付款额必须递增')
            require(self._observe(source, row) and not row['progress']['paused'],
                    '锁款未确认、已花费或交付时间不足')
            progress = row['progress']
            require(not row['best'] or progress['tip'] < progress['deadline'] - EARLY,
                    '已到提前结账高度，停止追加付款单')
            row['best'] = dict(plan=plan, buyer=share)
            self.store.save(source, row)
            self._open_highest[source['txid']] = plan['outputs'][0]['value']
            return _view(row)

    def freeze(self, source):
        with self.store.writer():
            row = self._read(source)
            require(row['phase'] == 'OPEN' and row['best'], '无法冻结，未收单或已冻结')
            require(self._observe(source, row), '无法确认锁款仍可用')
            row['phase'] = 'FROZEN'
            self.store.save(source, row)
            return _view(row)

    def checkout(self, source):
        """No caller-supplied payment. Exactly one durable reservation before the only signing path."""
        with self.store.writer():
            row = self._read(source)
            require(self._observe(source, row) and row['progress']['confirmations'] >= 6,
                    '锁款未确认或已花费，禁止补签')
            self._expire_if_idle()
            require(self.wallet and row['phase'] == 'FROZEN', '只允许已冻结订单解锁结账一次')
            best, refund = row['best'], row['refund']['plan']
            plan = best['plan']
            require(plan['source'] == source and plan['kind'] == 'cumulative' and
                    plan['seller'] == self.owner and plan['rate'] == refund['rate'], '付款单绑定不符')
            _buyer(plan, best['buyer'], refund['buyer'])
            self._expire_if_idle()
            require(self.wallet, '卖家已自动锁定，请重新解锁')
            self.store.reserve(source, row)
            self.store.confirm(reserved=True)
            shares = [best['buyer'], sdk.sign_plan(self.wallet, plan)]
            if self._idle_until is not None:
                self._idle_until = time.monotonic() + IDLE_SECONDS
            row['claim'] = dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))
            row['phase'] = 'SEALED'
            self.store.save(source, row)
        return self.tick(source)

    def _relay(self, row):
        packet = row['claim']
        transaction = packet['transaction']
        require(packet['plan'] == row['best']['plan'] and
                sdk.verify_transaction(packet['plan'], packet['shares'], transaction),
                '领款原文或签字不符，只读核对')
        progress = row['progress']
        if transaction['txid'] in self.rpc('getrawmempool'):
            progress['state'] = 'QUEUED'
            return
        self.store.confirm()
        progress['attempts'] += 1
        try:
            result = self.rpc('sendrawtransaction', transaction['hex'])
        except Exception:
            # A failed transport may have sent the bytes. Do not log raw RPC errors.
            result = None
        progress['state'] = 'SENT' if result == transaction['txid'] else 'RETRY'

    def tick(self, source):
        """One event-loop iteration, also the only restart, manual retry or replay path."""
        with self.store.writer():
            row = self._read(source)
            before = deepcopy(row)
            unspent = self._observe(source, row)
            progress = row['progress']
            confirmed = unspent and progress['confirmations'] >= 6
            due = confirmed and row['best'] and progress['tip'] >= progress['deadline'] - EARLY
            if due and row['phase'] == 'OPEN':
                row['phase'] = 'FROZEN'
            self._expire_if_idle()
            close = confirmed and row['phase'] == 'FROZEN' and self.wallet
            if unspent and row['phase'] == 'SEALED':
                self._relay(row)
            elif unspent and row['phase'] == 'FROZEN' and not self.wallet:
                progress['state'] = 'UNLOCK_REQUIRED'
            if row != before and progress['state'] != 'CHECK_REQUIRED':
                self.store.save(source, row)
            status = _view(row)
        return self.checkout(source) if close else status

    def status(self, source):
        """Last durable observation only. Call tick to refresh."""
        with self.store.writer():
            return _view(self._read(source))

    def watch(self, emit, *, interval=5, once=False, idle_lock=False):
        """Start with an unlocked test wallet, or an address for tracking and exact retries."""
        require(interval >= 1, '轮询间隔至少一秒')
        if idle_lock and self.wallet:
            self._idle_until = time.monotonic() + IDLE_SECONDS
        while True:
            if idle_lock:
                self._expire_if_idle()
                if not self.wallet:
                    emit(dict(state='LOCKED', notice='签字已锁定，仍继续查账和重发原文。新结账请重新解锁。'))
                    idle_lock = False
            # Store-wide rollback or incomplete writes stop all work before per-order checks.
            with self.store.writer():
                txids = self.store.lock_ids()
            for txid in txids:
                try:
                    source = self.store.source_for(txid)
                    status = self.tick(source)
                except Exception as error:
                    _watch_error(txid, error)
                    status = dict(state='CHECK_REQUIRED', notice='未能安全核账，只读核对。' + NOTICE)
                emit(dict(lockId=txid, **status))
            if once:
                return
            time.sleep(interval)
