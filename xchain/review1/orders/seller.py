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
from .ledger import Ledger, encoded, require
from .network import node_identity
from .window import DEFAULT_PAUSE, require_pause, require_window

NOTICE = '提前发出不等于保证到账'
EARLY = 3
REMIND = 5
IDLE_SECONDS = 600
POLL_BATCH = 32
TERMS = ('自动结账需要卖家在线、后台运行、钱包已解锁。平台不保管卖家钥匙，不代签。'
         '锁款满六次确认并已收单时，最终截止前 5 块提醒，前 3 块停止追加并尝试结账。'
         '短窗口首单在下次检查结账。到达截止高度即禁止首次补签，已双签交易不会自动失效。' + NOTICE)
WARNING = '已到领款截止高度，尚未确认，可能与退款竞争。' + NOTICE
EXPIRED = '已到领款截止高度，禁止首次补签，请核对退款和链上结果。'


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


def _before_cutoff(progress):
    # The delivery pause can precede checkout. It must not prevent settlement of an
    # accepted bid. Once a missed deadline was observed, a shorter tip cannot reopen it.
    return not progress['missed'] and progress['tip'] < progress['deadline']


def _view(row, *, unlocked=None):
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
        if (row['best'] and row['phase'] in ('OPEN', 'FROZEN') and
                progress['state'] in ('READY', 'PAUSED', 'UNLOCK_REQUIRED')):
            if not _before_cutoff(progress):
                progress.update(state='PAUSED', paused=True, notice=EXPIRED)
            elif unlocked is not None and (left <= REMIND or row['phase'] == 'FROZEN'):
                # A watch-only process must not overwrite another process's unlock status.
                if not unlocked:
                    progress['state'] = 'UNLOCK_REQUIRED'
                    progress['notice'] = '请解锁卖家钱包，须卖家本人重新解锁才能补签。' + progress['notice']
                else:
                    if progress['state'] == 'UNLOCK_REQUIRED':
                        progress['state'] = 'PAUSED' if progress['paused'] else 'READY'
                    progress['notice'] = '当前已解锁，10 分钟未补签会自动锁定，请保持在线并留意后台。' + progress['notice']
    if 'negotiation' in row:
        buyer, seller = row['negotiation']['plan']['outputs']
        progress.update(sellerNet=seller['value'], buyerNet=buyer['value'], paused=True)
        if row['phase'] == 'OFFERED' and progress['state'] in ('READY', 'PAUSED'):
            if not _before_cutoff(progress) or progress['confirmations'] < 6:
                progress.update(state='PAUSED', notice='已截止或确认不足，停止新签。已双签交易仍可竞争。' + NOTICE)
            else:
                progress.update(state='WAIT_BUYER', notice='卖家已签协商分账，不能改签或按旧单结账。'
                                '等待买家签回。已双签的旧交易仍可竞争。' + NOTICE)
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
        if self.wallet is not None and not self.wallet.unlocked:
            self.wallet = self._idle_until = None
        if self._idle_until is not None and time.monotonic() >= self._idle_until:
            self._idle_until = None
            wallet, self.wallet = self.wallet, None
            sdk.destroy_wallet(wallet)

    def _status(self, row):
        self._expire_if_idle()
        return _view(row, unlocked=self.wallet is not None)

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

    def _observe(self, source, row, *, defer=False):
        """Return the verified tip hash for a live lock, independent of the volatile mempool."""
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
            if not defer:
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
            paused = window['paused'] or confirmations < 6 or tip >= deadline or progress['missed']
            progress.update(state='PAUSED' if paused else 'READY', height=height,
                            confirmations=confirmations, deadline=deadline,
                            remaining=window['remaining'], paused=paused)
        require(self.rpc('getbestblockhash') == block, '链头变化，请重新核账')
        if progress['deadline'] is not None and tip >= progress['deadline'] and (row['best'] or
                row.get('negotiation')) and \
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
        return block if coin is not None else None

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
            return self._status(row)

    def freeze(self, source):
        with self.store.writer():
            row = self._read(source)
            require(row['phase'] == 'OPEN' and row['best'], '无法冻结，未收单或已冻结')
            require(self._observe(source, row), '无法确认锁款仍可用')
            require(_before_cutoff(row['progress']), EXPIRED)
            row['phase'] = 'FROZEN'
            self.store.save(source, row)
            return self._status(row)

    def _check_signing(self, source, row, block):
        progress = row['progress']
        tip, current = self._tip()
        require(tip < progress['deadline'] and _before_cutoff(progress), EXPIRED)
        if (tip, current) != (progress['tip'], block):
            # Recheck the lock and anchor on a moving chain, never mix two snapshots.
            block = self._observe(source, row)
            require(block and progress['confirmations'] >= 6, '锁款已变化，禁止补签')
            require(_before_cutoff(progress), EXPIRED)
        self._expire_if_idle()
        require(self.wallet, '卖家已自动锁定，请重新解锁')
        return block

    def checkout(self, source):
        """No caller-supplied payment. Exactly one durable reservation before the only signing path."""
        with self.store.writer():
            row = self._read(source)
            block = self._observe(source, row)
            require(block and row['progress']['confirmations'] >= 6,
                    '锁款未确认或已花费，禁止补签')
            require(_before_cutoff(row['progress']), EXPIRED)
            self._expire_if_idle()
            require(self.wallet and row['phase'] == 'FROZEN', '只允许已冻结订单解锁结账一次')
            best, refund = row['best'], row['refund']['plan']
            plan = best['plan']
            require(plan['source'] == source and plan['kind'] == 'cumulative' and
                    plan['seller'] == self.owner and plan['rate'] == refund['rate'], '付款单绑定不符')
            _buyer(plan, best['buyer'], refund['buyer'])
            block = self._check_signing(source, row, block)
            self.store.reserve(source, row)
            self.store.confirm(reserved=True)
            # Disk sync can cross the deadline. On interruption keep the permanent
            # reservation and the ledger's existing fail-closed recovery rules.
            self._check_signing(source, row, block)
            shares = [best['buyer'], sdk.sign_plan(self.wallet, plan)]
            if self._idle_until is not None:
                self._idle_until = time.monotonic() + IDLE_SECONDS
            row['claim'] = dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))
            row['phase'] = 'SEALED'
            self.store.save(source, row)
        return self.tick(source)

    def _proposal(self, source, parts):
        row = self._read(source)
        require(row['phase'] == 'OPEN', '只能在未冻结、未结账的订单协商一次')
        block = self._observe(source, row)
        p = row['progress']
        require(block and p['confirmations'] >= 6 and _before_cutoff(p), '锁款不可用或已截止')
        require(not row['best'] or p['tip'] < p['deadline'] - EARLY, '已到自动结账时间')
        rate = row['refund']['plan']['rate']
        limits = sdk.cumulative_quote(source['value'], rate)['withChange']
        require(limits, '扣费后不足两笔收款')
        net = limits[1] + 10
        amount = net * parts[0] // sum(parts)
        require(10 <= amount <= limits[1], '双方扣费后各须至少收 10 个最小单位')
        plan = sdk.negotiated(source, self.owner, amount, rate)
        buyer, seller = plan['outputs']
        require(buyer['address'] == row['refund']['plan']['buyer'] and
                buyer['value'] == net - amount, '分账去向或金额不符')
        terms = dict(lockId=source['txid'], seller=seller, buyer=buyer, parts=parts,
                     fee=sdk.quote(plan)['fee'], rate=rate, highest=_view(row)['highest'],
                     deadline=p['deadline'], anchor=row['anchor'])
        return row, plan, terms, block

    def propose(self, source, seller_parts, buyer_parts, confirm):
        """Seller goes first. Never accept a caller-supplied transaction or overwrite a bid."""
        source = deepcopy(source)
        parts = [seller_parts, buyer_parts]
        require(all(type(n) is int and 1 <= n <= 2**53-1 for n in parts), '双方份数须为正整数')
        with self.store.writer():
            _, _, preview, _ = self._proposal(source, parts)
        # Human confirmation must never hold up automatic checkout of other orders.
        require(confirm(deepcopy(preview)) is True, '未确认协商方案')
        with self.store.writer():
            row, plan, terms, block = self._proposal(source, parts)
            require(encoded(preview) == encoded(terms), '确认期间订单已变，请重新核对')
            block = self._check_proposal(source, row, block)
            row.update(phase='FROZEN', negotiation=dict(parts=parts, plan=plan))
            self.store.reserve(source, row)
            self.store.confirm(reserved=True)
            self._check_proposal(source, row, block)
            row.update(phase='OFFERED', sellerShare=sdk.sign_plan(self.wallet, plan))
            if self._idle_until is not None:
                self._idle_until = time.monotonic() + IDLE_SECONDS
            self.store.save(source, row)
            return self._offer(row)

    def _check_proposal(self, source, row, block):
        current = self._check_signing(source, row, block)
        p = row['progress']
        require(not row['best'] or p['tip'] < p['deadline'] - EARLY, '已到自动结账时间')
        return current

    @staticmethod
    def _offer(row):
        require(row['phase'] == 'OFFERED' and
                row['progress']['state'] not in ('CHECK_REQUIRED', 'REFUNDED', 'SPENT_UNKNOWN'),
                '当前不可导出协商单')
        terms = row['negotiation']
        plan = terms['plan']
        require(sdk.verify_share(plan, row['sellerShare']) and
                sdk.public_address(row['sellerShare']['publicKey']) == row['owner'], '卖方签字不符')
        return dict(source=plan['source'], parts=terms['parts'], rate=plan['rate'], share=row['sellerShare'])

    def export_offer(self, source):
        with self.store.writer():
            row = self._read(source)
            require(row['phase'] == 'OFFERED', '没有待签回的协商单')
            before = deepcopy(row)
            live = self._observe(source, row)
            if before != row and row['progress']['state'] != 'CHECK_REQUIRED':
                self.store.save(source, row)
            require(live and row['progress']['confirmations'] >= 6 and
                    _before_cutoff(row['progress']), '锁款不可用或已截止')
            return self._offer(row)

    def settle(self, packet):
        packet = deepcopy(packet)
        require(set(packet) == {'plan', 'shares', 'transaction'}, '需要完整双方签字交易')
        plan, shares = packet['plan'], packet['shares']
        source = plan['source']
        with self.store.writer():
            row = self._read(source)
            require(row['phase'] == 'OFFERED' and
                    row['progress']['state'] not in ('CHECK_REQUIRED', 'REFUNDED') and
                    encoded(plan) == encoded(row['negotiation']['plan']) and
                    len(shares) == 2 and shares[1] == row['sellerShare'] and
                    sdk.verify_transaction(plan, shares, packet['transaction']), '双方签字或协商单不符')
            _buyer(plan, shares[0], row['refund']['plan']['buyer'])
            row.update(phase='SEALED', claim=packet)
            row.pop('scan', None)  # Recheck history with the newly known settlement ID.
            self.store.save(source, row)
        return self.tick(source)

    def _relay(self, row):
        packet = row['claim']
        transaction = packet['transaction']
        require(packet['plan'] == (row.get('negotiation') or row['best'])['plan'] and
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
            eligible = unspent and progress['confirmations'] >= 6 and _before_cutoff(progress)
            due = eligible and row['best'] and progress['tip'] >= progress['deadline'] - EARLY
            if due and row['phase'] == 'OPEN':
                row['phase'] = 'FROZEN'
            self._expire_if_idle()
            close = eligible and row['phase'] == 'FROZEN' and self.wallet
            if unspent and row['phase'] == 'SEALED':
                self._relay(row)
            if row != before and progress['state'] != 'CHECK_REQUIRED':
                self.store.save(source, row)
            status = self._status(row)
        return self.checkout(source) if close else status

    def status(self, source):
        """Last durable chain observation plus this process's current unlock state."""
        with self.store.writer():
            return self._status(self._read(source))

    def _poll(self, source, changes):
        """Read-only fast path. Return None for a fresh, individually guarded tick."""
        row = self._read(source)
        before = deepcopy(row)
        live = self._observe(source, row, defer=True)
        p = row['progress']
        if live and (row['phase'] == 'SEALED' or (
                p['confirmations'] >= 6 and _before_cutoff(p) and
                (row['phase'] == 'FROZEN' or
                 row['phase'] == 'OPEN' and row['best'] and p['tip'] >= p['deadline'] - EARLY))):
            return None
        status = self._status(row)
        if row != before:
            changes.append((source, row))
        return status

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
            index = 0
            while index < len(txids):
                changes, results = [], []
                with self.store.writer():
                    started = time.perf_counter()
                    while index < len(txids) and len(results) < POLL_BATCH:
                        txid = txids[index]
                        index += 1
                        source = None
                        try:
                            source = self.store.source_for(txid)
                            status = self._poll(source, changes)
                        except Exception as error:
                            _watch_error(txid, error)
                            status = dict(state='CHECK_REQUIRED', notice='未能安全核账，只读核对。' + NOTICE)
                        results.append((txid, source, status))
                        # Release the lock promptly for signing and for other writers.
                        if status is None or time.perf_counter() - started >= .5:
                            break
                    self.store.save_observations(changes)
                for txid, source, status in results:
                    if status is None:
                        try:
                            status = self.tick(source)
                        except Exception as error:
                            _watch_error(txid, error)
                            status = dict(state='CHECK_REQUIRED', notice='未能安全核账，只读核对。' + NOTICE)
                    emit(dict(lockId=txid, **status))
            if once:
                return
            time.sleep(interval)
