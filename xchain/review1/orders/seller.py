"""Private seller service for the isolated v4 fast and field networks. 需独立专家审查。"""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys
import time
import traceback

from xchain.m2 import sdk
from . import history, interrupt
from .agreement import Agreement, FREEZE_LEAD, WAIT, terms, context
from .ledger import Ledger, encoded, require
from .network import node_identity
from .window import DEFAULT_PAUSE, require_pause, require_window

# Local test-wallet policy. This is an explicit rate, never inferred from a buyer's request.
TEST_RATE = 1000  # smallest units per 1000 serialized bytes
NOTICE = '提前发出不等于保证到账'
WARNING = '已到领款截止高度，尚未确认，可能与退款竞争。' + NOTICE
PENDING = '发现未确认的冲突交易，暂停收单、补签和重发，先核对交易池与链上状态。'
CLOSURE_DOMAIN = 'https://checkout.xchain.invalid'


def _closure_text(lock_id, claim_id):
    return f'{sdk.network}/{sdk.genesis}/closed/{lock_id}/{claim_id}'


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
    return dict(phase=row['phase'], pause=row.get('pause', DEFAULT_PAUSE),
                highest=row['best']['plan']['outputs'][0]['value']
                if row['best'] else 0, claimId=row['claim']['transaction']['txid']
                if row['claim'] else None, **row['progress'])


class Seller(Agreement):
    _view = staticmethod(_view)
    audit_refund = interrupt.audit
    initialize = staticmethod(Ledger.initialize)

    def __init__(self, root, wallet, rpc, pause=30, *, receipt=None, rate=TEST_RATE):
        node_identity(rpc)
        require_pause(pause)  # Retained for callers of the old constructor. Orders own the policy.
        self.store = Ledger(root, receipt=receipt)
        self.wallet = None if isinstance(wallet, str) else wallet
        self.owner = wallet if self.wallet is None else wallet.address
        require(len(sdk.members(self.owner)) == 1, '需要卖家单签地址')
        require(type(rate) is int and 1 <= rate <= 100_000_000, '请配置有效的每千字节费率')
        self.rate = rate
        self.rpc = rpc

    def _read(self, source):
        row = self.store.read(source)
        require(row['owner'] == self.owner, '卖家不符')
        require(row['phase'] != 'ABANDONED', '原资金已被另一笔交易花费，禁止重签')
        require(row['phase'] != 'PREPARING', '开单中断。请核对原买家请求，恢复原退款步骤或导入原单。')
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
            existing = self.store.read(source, allow_new=True)
            if existing is not None:
                require(existing.get('pause', DEFAULT_PAUSE) == pause, '本单暂停线已固定，拒绝更改')
                cached = existing['refund']
                require(existing['owner'] == self.owner and existing['lock'] == lock and
                        cached['plan'] == plan and cached['shares'][0] == share,
                        '同一锁款的退款已固定')
                if existing['phase'] != 'PREPARING':
                    self._verify_refund(existing)
                    return cached
                require(existing.get('preparation') == 'private-intent-v1',
                        '旧版中断无法证明未对外交出，请补充原始完整退款单核账')
            require(plan['rate'] == self.rate, '订单费率与本机配置不符，拒签')
            height = self._before_lock(lock, plan, pause)
            row = dict(owner=self.owner, pause=pause, lock=lock,
                       refund=dict(plan=plan, shares=[share], transaction=None), best=None, anchor=None,
                       phase='PREPARING', preparation='private-intent-v1', claim=None, workflow=2,
                       progress=dict(state='WAIT_LOCK', tip=height, deadline=None,
                                     attempts=0, missed=False, notice=NOTICE))
            if not existing:
                staged = self.store.staged(source)
                if staged:
                    require(staged.get('phase') == 'PREPARING' and
                            all(staged[k] == row[k] for k in ('owner', 'pause', 'lock', 'refund')),
                            '本机待签内容不一致，请核对原请求')
                self.store.prepare_write(source, row)
            else:
                row = existing
            # No signature is exposed before the complete refund has been read
            # back under the corresponding independent receipt. Reuse even an
            # uncommitted staged signature if it exactly matches the saved intent.
            staged = self.store.staged(source)
            if staged:
                require(staged['phase'] == 'OPEN' and staged['owner'] == self.owner and
                        staged['lock'] == lock and staged['pause'] == pause and
                        staged['refund']['plan'] == plan and staged['refund']['shares'][0] == share,
                        '本机中断记录冲突，停止并核账')
                self._verify_refund(staged)
                refund = staged['refund']
            else:
                shares = [share, sdk.sign_plan(self.wallet, plan)]
                refund = dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))
            row.update(refund=refund, phase='OPEN', preparation='saved-before-release')
            self.store.prepare_write(source, row)
            return refund

    def reconcile_refund(self, lock, packet, *, pause=DEFAULT_PAUSE):
        """Restore exact previously issued bytes, including a legacy head-only interruption."""
        lock, packet = deepcopy((lock, packet))
        plan = packet['plan']
        source, buyer = plan['source'], plan['buyer']
        share = packet['shares'][0]
        require_pause(pause)
        sdk.quote(lock)
        require('kind' not in lock and lock['source']['address'] == buyer and lock['rate'] == plan['rate']
                and lock['outputs'][0] == dict(value=source['value'], address=source['address']),
                '原锁款条件不匹配')
        _buyer(plan, share, buyer)
        row = dict(owner=self.owner, pause=pause, lock=lock, refund=packet, best=None, anchor=None,
                   phase='OPEN', preparation='reconciled', claim=None, workflow=2,
                   progress=dict(state='WAIT_LOCK', tip=self._tip()[0], deadline=None,
                                 attempts=0, missed=False, notice=NOTICE))
        self._verify_refund(row)
        with self.store.writer():
            data, head, seal = self.store._paths(source)
            require(head.exists() and not seal.exists(), '没有可核对的待签记录')
            if data.exists():
                original = self.store.read(source)
                require(original['phase'] == 'PREPARING' and original['owner'] == self.owner
                        and original['lock'] == lock and original['pause'] == pause
                        and original['refund']['plan'] == plan and original['refund']['shares'] == [share],
                        '原买家请求不符')
            else:
                marker = sha256(encoded(['pending-refund', lock, plan, share, pause])).digest()
                require(head.read_bytes() == marker, '旧版中断指纹不符')
                row['legacyMarker'] = marker.hex()
            self.store.prepare_write(source, row)
            return _view(row)

    def _observe(self, source, row):
        """Inspect confirmed UTXOs, independent of the node's volatile mempool."""
        tip, block = self._tip()
        coin = self.rpc('gettxout', source['txid'], source['vout'], False)
        progress = row['progress']
        if progress['state'] == 'CHECK_REQUIRED':
            return False
        progress.update(tip=tip, tipBlock=block)
        anchor = row['anchor']
        try:
            if anchor and (tip < anchor['height'] or
                           self.rpc('getblockhash', anchor['height']) != anchor['block']):
                raise history.Conflict()
            if coin is None:
                history.observe(self.rpc, row, tip, block)
            elif progress.get('settlement') or progress['state'] in ('PAID', 'SPLIT', 'REFUNDED'):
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
        if progress['deadline'] is not None and tip >= progress['deadline'] and (row['best'] or row['claim']) and \
                progress['state'] not in ('PAID', 'SPLIT'):
            progress['missed'] = True
        if progress['state'] == 'PAID':
            progress['notice'] = '曾经已收款。' + ('已再花出。' if progress['spentAgain'] else '') + NOTICE
        elif progress['state'] == 'SPLIT':
            progress['notice'] = '分账已确认。' + ('卖家收款已再花出。' if progress['spentAgain'] else '') + NOTICE
        elif progress['state'] == 'REFUNDED':
            progress['notice'] = ('曾经已退款，停止重发领钱单。' +
                                  ('已再花出。' if progress['spentAgain'] else '') + NOTICE)
        elif progress['state'] == 'SPENT_UNKNOWN':
            progress['notice'] = '锁款已不可用，停止重发并人工核对。' + NOTICE
        else:
            progress['notice'] = WARNING if progress['missed'] else NOTICE
        if coin is not None:
            if row.get('refundOnly'):
                self._refund_state(row)
            elif progress['tip'] >= progress['deadline']:
                progress.update(state='CLAIM_UNRESOLVED' if row['claim'] else 'REFUND_ONLY',
                                paused=True, notice=WARNING)
            elif not self._spendable(row):
                # The confirmed UTXO remains visible even with a pending competing spend.
                tx = row['claim'] and row['claim']['transaction']['txid']
                if tx and tx in self.rpc('getrawmempool'):
                    progress.update(state='QUEUED', paused=True)
                else:
                    progress.update(state='CONFLICT_PENDING', paused=True, notice=PENDING)
                return False
            elif row['phase'] == 'FROZEN':
                current = self._active_ack(row)
                progress.update(state='ACKED' if current else 'WAIT_ACK', paused=True,
                                notice='已收到买家冻结确认，尚未到账。暂停交付。' if current else WAIT)
        return coin is not None

    def _spendable(self, row):
        source = row['refund']['plan']['source']
        coin = self.rpc('gettxout', source['txid'], source['vout'], True)
        if not coin:
            return False
        p = row['progress']
        require(coin['bestblock'] == p['tipBlock'] and coin['confirmations'] == p['confirmations']
                and not coin['coinbase'] and _amount(coin) == source['value']
                and coin['scriptPubKey']['hex'] == sdk.lock_hex(source['address']),
                '链头或锁款状态已变，请重新核账')
        return True

    def accept(self, plan, buyer_share, message=None):
        """Only the buyer signs during delivery. Amount, never sequence number, determines latest."""
        plan, share = deepcopy((plan, buyer_share))
        sdk.quote(plan)
        source = plan['source']
        with self.store.writer():
            row = self._read(source)
            refund = row['refund']['plan']
            require(row['phase'] == 'OPEN' and plan.get('kind') == 'cumulative' and
                    plan['seller'] == self.owner and plan['rate'] == self.rate,
                    '未开放交付或订单收款人、费率不符')
            _buyer(plan, share, refund['buyer'])
            message = deepcopy(message)
            self._message(row, message, 'payment', **terms(plan, share))
            require(plan['outputs'][0]['value'] > _view(row)['highest'], '累计付款额必须递增')
            require(self._observe(source, row) and not row['progress']['paused'],
                    '锁款未确认、已花费或交付时间不足')
            row['best'] = dict(plan=plan, buyer=share, approvedRate=self.rate, device=message)
            self.store.save(source, row)
            return _view(row)

    def checkout(self, source):
        """No caller-supplied payment. Exactly one durable reservation before the only signing path."""
        with self.store.writer():
            row = self._read(source)
            self._settleable(source, row)
            require(self.wallet and row['phase'] == 'FROZEN', '只允许已冻结订单解锁结账一次')
            best, refund = row['best'], row['refund']['plan']
            plan = best['plan']
            require(plan['source'] == source and plan['kind'] == 'cumulative' and
                    plan['seller'] == self.owner and plan['rate'] == best.get('approvedRate', refund['rate']),
                    '付款单绑定不符')
            _buyer(plan, best['buyer'], refund['buyer'])
            self._verify_ack(row, row.get('ack'))
            self._seal(source, row, plan, best['buyer'])
        return self.tick(source)

    def _settleable(self, source, row):
        p = row['progress']
        require(not row.get('refundOnly') and self._observe(source, row) and
                p['confirmations'] >= 6 and p['tip'] < p['deadline'],
                '锁款未满六次确认、已花费或已到领款截止，停止结账')

    def _seal(self, source, row, plan, buyer):
        """All claim kinds share one durable reservation. No naked signature escapes."""
        require(not row.get('refundOnly') and not row.get('refundMessage'), '卖家已停止结账')
        self.store.reserve(source, row)
        self._same_tip(row)
        shares = [buyer, sdk.sign_plan(self.wallet, plan)]
        row['claim'] = dict(plan=plan, shares=shares, transaction=sdk.combine(plan, shares))
        lock_id, claim_id = source['txid'], row['claim']['transaction']['txid']
        proof = sdk.sign_message(self.wallet, CLOSURE_DOMAIN, _closure_text(lock_id, claim_id))
        row['notice'] = dict(lockId=lock_id, claimId=claim_id, proof=proof)
        row['phase'] = 'SEALED'
        row['progress'].update(state='SEALED', paused=True, notice='已补签，暂停交付，请核账。')
        self.store.save(source, row)

    def closure(self, source):
        """Only the persisted non-spendable statement. Never sign on query or recovery."""
        with self.store.writer():
            row = self._read(source)
            notice = row.get('notice')
            require(row['phase'] == 'SEALED' and notice and
                    set(notice) == {'lockId', 'claimId', 'proof'} and
                    notice['lockId'] == source['txid'] and
                    notice['claimId'] == row['claim']['transaction']['txid'] and
                    sdk.verify_message(CLOSURE_DOMAIN,
                                       _closure_text(notice['lockId'], notice['claimId']),
                                       notice['proof']) and
                    sdk.public_address(notice['proof']['publicKey']) == self.owner,
                    '缺少有效的原结账通知，禁止重新签字')
            return notice

    def _same_tip(self, row):
        progress = row['progress']
        require(self._spendable(row) and self._tip() == (progress['tip'], progress['tipBlock']) and
                progress['tip'] < progress['deadline'], '链头已变或已到截止，停止并重新核账')

    def _split_preview(self, row, plan, share, frozen):
        quote = sdk.quote(plan)
        refund = row['refund']['plan']
        require(row['phase'] != 'FROZEN', '已发起付款冻结，不能改为分账。若买家已先冻结分账，请停止交付，协商仅退款或等待到期。')
        require(row['phase'] == 'OPEN' and plan.get('kind') == 'proportional' and
                plan['source'] == refund['source'] and plan['buyer'] == refund['buyer'] and
                plan['rate'] == self.rate and plan['outputs'][1]['address'] == self.owner,
                '未开放分账或锁款、双方地址、手续费不符')
        _buyer(plan, share, refund['buyer'])
        self._message(row, frozen, 'split', **terms(plan, share))
        self._settleable(plan['source'], row)
        # A newer accepted payment invalidates even an otherwise unchanged proposal.
        digest = sha256(encoded(['xchain-split-approval-v1', sdk.genesis, self.store.domain,
                                 row['anchor'], row['best'], row['refund']['transaction']['txid'],
                                 plan, share, frozen])).hexdigest()
        return dict(network=sdk.network, lockId=plan['source']['txid'],
                    locked=plan['source']['value'], rate=plan['rate'], fee=quote['fee'],
                    buyer=plan['outputs'][0], seller=plan['outputs'][1], sellerBps=plan['sellerBps'],
                    highest=_view(row)['highest'], deadline=row['progress']['deadline'],
                    refundHeight=refund['locktime'] + 1, confirmation=digest)

    def preview_split(self, plan, buyer_share, *, frozen=None):
        """Render locally and obtain an explicit decision before calling split."""
        plan, share = deepcopy((plan, buyer_share))
        with self.store.writer():
            return self._split_preview(self._read(plan['source']), plan, share, deepcopy(frozen))

    def split(self, plan, buyer_share, *, confirmation, frozen=None):
        """An explicit, transaction-bound seller decision. Never called by automatic checkout."""
        plan, share = deepcopy((plan, buyer_share))
        source = plan['source']
        with self.store.writer():
            row = self._read(source)
            frozen = deepcopy(frozen)
            preview = self._split_preview(row, plan, share, frozen)
            require(self.wallet and type(confirmation) is str and confirmation == preview['confirmation'],
                    '分账未确认或内容已变更，请双方重新确认')
            row['split'] = dict(plan=plan, buyer=share, confirmation=confirmation, frozen=frozen)
            row['phase'] = 'FROZEN'
            self._seal(source, row, plan, share)
        return self.tick(source)

    def _refund_preview(self, row):
        require(row['phase'] in ('OPEN', 'FROZEN') and not row.get('refundMessage')
                and row['claim'] is None and row['progress']['state'] != 'CHECK_REQUIRED',
                '已有结账记录、已经停止或状态待核对')
        packet = row['refund']
        plan = packet['plan']
        require(plan['kind'] == 'refund' and
                sdk.verify_transaction(plan, packet['shares'], packet['transaction']), '退款原文不符')
        digest = sha256(encoded(['xchain-refund-only-v1', self.store.domain, row['owner'],
                                 packet, row['phase'], row['best']])).hexdigest()
        return dict(network=sdk.network, lockId=plan['source']['txid'], seller=self.owner,
                    highest=_view(row)['highest'], buyer=plan['outputs'][0], fee=sdk.quote(plan)['fee'],
                    refundHeight=plan['locktime'] + 1, confirmation=digest)

    def preview_refund_only(self, source):
        with self.store.writer():
            return self._refund_preview(self._read(source))

    def refund_only(self, source, *, confirmation, request=None):
        """Local seller decision only. No new signature, transfer or refund broadcast."""
        with self.store.writer():
            row = self._read(source)
            request = deepcopy(request)
            if row.get('refundOnly') and row.get('refundMessage') and row.get('refundRequest') == request:
                return _view(row)
            preview = self._refund_preview(row)
            require(self.wallet and type(confirmation) is str and confirmation == preview['confirmation'],
                    '未确认停止结账或收单进度已变，请重新核对')
            require(self._observe(source, row), '未确认锁款仍可用，停止操作')
            if request is not None:
                self._message(row, request, 'refund-request')
            row['refundOnly'] = True
            row['refundRequest'] = request
            row['refundMessage'] = sdk.order_message(self.wallet, 'refund-only', *context(row),
                                                    reply=sdk.order_digest(request) if request else '')
            self._refund_state(row)
            self.store.save(source, row)
            return _view(row)

    def _relay(self, row):
        packet = row['claim']
        transaction = packet['transaction']
        selected = row.get('split') or row['best']
        require(packet['plan'] == selected['plan'] and packet['shares'][0] == selected['buyer'] and
                sdk.verify_transaction(packet['plan'], packet['shares'], transaction),
                '领款原文或签字不符，只读核对')
        progress = row['progress']
        if transaction['txid'] in self.rpc('getrawmempool'):
            progress.update(state='QUEUED', paused=True, notice='已在交易池中，暂停交付并等待链上确认。')
            return
        self._same_tip(row)
        progress['attempts'] += 1
        try:
            result = self.rpc('sendrawtransaction', transaction['hex'])
        except Exception:
            # A failed transport may have sent the bytes. Do not log raw RPC errors.
            result = None
        progress['state'] = 'SENT' if result == transaction['txid'] else 'RETRY'
        progress.update(paused=True, notice=('已提交，等待链上确认。暂停交付。' if progress['state']=='SENT'
                                          else '结果未知，暂停交付。先查链和交易池，只可在截止前重发原文。'))

    def tick(self, source):
        """One event-loop iteration, also the only restart, manual retry or replay path."""
        with self.store.writer():
            row = self._read(source)
            before = deepcopy(row)
            unspent = self._observe(source, row)
            progress = row['progress']
            open_window = (unspent and not row.get('refundOnly') and progress['confirmations'] >= 6
                           and progress['tip'] < progress['deadline'])
            due = open_window and row['best'] and progress['tip'] >= progress['deadline'] - FREEZE_LEAD
            if (due and row['phase'] == 'OPEN') or (open_window and row['phase'] == 'FROZEN'
                                                   and not row.get('freeze')):
                row['phase'] = 'FROZEN'
                progress.update(paused=True, notice=WAIT)
                if self.wallet:
                    self._freeze(row)
            close = open_window and row['phase'] == 'FROZEN' and self._active_ack(row) and self.wallet
            if open_window and row['phase'] == 'SEALED':
                self._relay(row)
            elif open_window and row['phase'] == 'FROZEN' and not self.wallet and (not row.get('freeze') or self._active_ack(row)):
                progress['state'] = 'UNLOCK_REQUIRED'
            if row != before and progress['state'] != 'CHECK_REQUIRED':
                self.store.save(source, row)
            status = _view(row)
        return self.checkout(source) if close else status

    def status(self, source):
        """Last durable observation only. Call tick to refresh."""
        with self.store.writer():
            row = self.store.refund_record(source)
            require(row['owner'] == self.owner, '卖家不符')
            if row['phase'] == 'ABANDONED':
                return _view(row)
            if row['phase'] == 'PREPARING':
                return dict(phase='PREPARING', state='CHECK_REQUIRED', paused=True, claimId=None,
                            notice='退款请求已保存，尚未交出签字。核对原请求后继续，或导入原始退款单。')
            if row['phase'] != 'SEALED' and self.store._paths(source)[2].exists():
                return dict(phase='RESERVED', state='CHECK_REQUIRED', paused=True, claimId=None,
                            notice='已开始补签，交易编号未知。停止交付与新签字，请核对链上记录。')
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
                    snapshot = self.status(source)
                    status = snapshot if snapshot['phase'] in ('PREPARING', 'ABANDONED') else self.tick(source)
                except Exception as error:
                    _watch_error(txid, error)
                    status = dict(state='CHECK_REQUIRED', notice='未能安全核账，只读核对。' + NOTICE)
                emit(dict(lockId=txid, **status))
            if once:
                return
            time.sleep(interval)
