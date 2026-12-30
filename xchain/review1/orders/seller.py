"""Private seller service for the isolated v4 fast and field networks. 需独立专家审查。"""
from copy import deepcopy
from decimal import Decimal
import time

from xchain.m2 import sdk
from .ledger import Ledger, require
from .network import node_identity

NOTICE = '提前发出不等于保证到账'
WARNING = '已到领款截止高度，尚未确认，可能与退款竞争。' + NOTICE


def _buyer(plan, proof, buyer):
    require(sdk.verify_share(plan, proof) and sdk.public_address(proof['publicKey']) == buyer,
            '买家签字不符')


def _amount(coin):
    return Decimal(str(coin['value'])) * 100_000_000


def _view(row):
    # Explicit allowlist. Never return the buyer proof, seller proof, or signed claim.
    return dict(phase=row['phase'], highest=row['best']['plan']['outputs'][0]['value']
                if row['best'] else 0, claimId=row['claim']['transaction']['txid']
                if row['claim'] else None, **row['progress'])


class Seller:
    initialize = staticmethod(Ledger.initialize)

    def __init__(self, root, wallet, rpc, pause=30, *, receipt=None):
        node_identity(rpc)
        require(type(pause) is int and 1 <= pause < 500_000_000, '暂停线错误')
        self.store = Ledger(root, receipt=receipt)
        self.wallet = None if isinstance(wallet, str) else wallet
        self.owner = wallet if self.wallet is None else wallet.address
        require(len(sdk.members(self.owner)) == 1, '需要卖家单签地址')
        self.rpc = rpc
        self.pause = pause

    def _read(self, source):
        row = self.store.read(source)
        require(row['owner'] == self.owner, '卖家不符')
        return row

    def _tip(self):
        info = node_identity(self.rpc)
        return info['blocks'], info['bestblockhash']

    def _before_lock(self, lock, plan):
        """Only the unsigned parent intent is shared. Its txid remains untrusted until confirmed."""
        height, block = self._tip()
        window = sdk.refund_window(plan, height + 1, self.pause)
        require(self.wallet and plan['expectedHeight'] <= height + 1 and
                not window['paused'] and window['remaining'] > 6, '退款时间不合适或卖家未解锁')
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

    def prepare(self, lock_plan, refund_plan, buyer_share):
        """Return only the prescribed deferred refund. Never receive the signed parent."""
        self._tip()  # Also pin cached replies to the current node.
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
            existing = self.store.read(source, allow_new=True)
            if existing is not None:
                cached = existing['refund']
                require(existing['owner'] == self.owner and existing['lock'] == lock and
                        cached['plan'] == plan and cached['shares'][0] == share and
                        sdk.verify_transaction(plan, cached['shares'], cached['transaction']),
                        '同一锁款的退款已固定')
                return cached
            height = self._before_lock(lock, plan)
            shares = [share, sdk.sign_plan(self.wallet, plan)]
            refund = dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))
            row = dict(owner=self.owner, lock=lock, refund=refund, best=None, anchor=None,
                       phase='OPEN', claim=None, progress=dict(state='WAIT_LOCK', tip=height,
                       deadline=None, attempts=0, missed=False, notice=NOTICE))
            self.store.save(source, row)
            return refund

    def _observe(self, source, row):
        """Inspect confirmed UTXOs, independent of the node's volatile mempool."""
        tip, block = self._tip()
        coin = self.rpc('gettxout', source['txid'], source['vout'], False)
        progress = row['progress']
        progress['tip'] = tip
        anchor = row['anchor']
        if anchor:
            require(tip >= anchor['height'] and
                    self.rpc('getblockhash', anchor['height']) == anchor['block'],
                    '原锁款所在块变动，暂停并人工核对')
        if coin is None:
            state = 'WAIT_LOCK' if not anchor else 'SPENT_UNKNOWN'
            for field, outcome in [('claim', 'PAID'), ('refund', 'REFUNDED')]:
                packet = row[field]
                if not packet:
                    continue
                received = self.rpc('gettxout', packet['transaction']['txid'], 0, False)
                if received:
                    out = packet['plan']['outputs'][0]
                    require(received['bestblock'] == block and received['confirmations'] > 0 and
                            received['scriptPubKey']['hex'] == sdk.lock_hex(out['address']) and
                            _amount(received) == out['value'], '到账核对不符')
                    state = outcome
                    break
            # An output might itself have been spent. Locate the original receipt on the active chain.
            if state == 'SPENT_UNKNOWN' and row['claim']:
                txids = {row[k]['transaction']['txid']: outcome for k, outcome in
                         [('claim', 'PAID'), ('refund', 'REFUNDED')]}
                for h in range(tip, max(anchor['height'], tip - 128), -1):
                    ids = self.rpc('getblock', self.rpc('getblockhash', h), 1)['tx']
                    found = txids.keys() & set(ids)
                    if found:
                        state = txids[found.pop()]
                        break
            progress.update(state=state, paused=True)
        else:
            confirmations = coin['confirmations']
            require(coin['bestblock'] == block and confirmations > 0 and not coin['coinbase']
                    and _amount(coin) == source['value'] and
                    coin['scriptPubKey']['hex'] == sdk.lock_hex(source['address']), '锁款核对不符')
            height = tip + 1 - confirmations
            observed = dict(height=height, block=self.rpc('getblockhash', height))
            require(not anchor or anchor == observed, '锁款高度变化，人工核对')
            row['anchor'] = observed
            window = sdk.refund_window(row['refund']['plan'], tip, self.pause)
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
            progress['notice'] = '领钱单已进块。' + NOTICE
        elif progress['state'] == 'REFUNDED':
            progress['notice'] = '退款已进块，停止重发领钱单。' + NOTICE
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
            row['best'] = dict(plan=plan, buyer=share)
            self.store.save(source, row)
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
            require(self.wallet and row['phase'] == 'FROZEN', '只允许已冻结订单解锁结账一次')
            best, refund = row['best'], row['refund']['plan']
            plan = best['plan']
            require(plan['source'] == source and plan['kind'] == 'cumulative' and
                    plan['seller'] == self.owner and plan['rate'] == refund['rate'], '付款单绑定不符')
            _buyer(plan, best['buyer'], refund['buyer'])
            self.store.reserve(source, row)
            shares = [best['buyer'], sdk.sign_plan(self.wallet, plan)]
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
            due = unspent and row['best'] and progress['tip'] >= progress['deadline'] - 1
            if due and row['phase'] == 'OPEN':
                row['phase'] = 'FROZEN'
            close = unspent and row['phase'] == 'FROZEN' and self.wallet
            if unspent and row['phase'] == 'SEALED':
                self._relay(row)
            elif unspent and row['phase'] == 'FROZEN' and not self.wallet:
                progress['state'] = 'UNLOCK_REQUIRED'
            if row != before:
                self.store.save(source, row)
            status = _view(row)
        return self.checkout(source) if close else status

    def status(self, source):
        """Last durable observation only. Call tick to refresh."""
        with self.store.writer():
            return _view(self._read(source))

    def watch(self, emit, *, interval=5, once=False):
        """Start with an unlocked test wallet, or an address for tracking and exact retries."""
        require(interval >= 1, '轮询间隔至少一秒')
        while True:
            # A bad independent receipt is a ledger-wide stop, even after restoring an
            # empty orders directory. Keep individual broken rows isolated below.
            with self.store.writer():
                txids = self.store.lock_ids()
            for txid in txids:
                try:
                    source = self.store.source_for(txid)
                    status = self.tick(source)
                except Exception:
                    status = dict(state='CHECK_REQUIRED', notice='未能安全核账，只读核对。' + NOTICE)
                emit(dict(lockId=txid, **status))
            if once:
                return
            time.sleep(interval)
