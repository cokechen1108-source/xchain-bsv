"""Non-spendable messages. All transitions run under the seller ledger's existing writer lock."""
from copy import deepcopy
import json
from pathlib import Path

from xchain.m2 import sdk
from .ledger import require

FREEZE_LEAD = json.loads(Path(__file__).with_name('freeze-policy.json').read_text())['leadBlocks']
require(type(FREEZE_LEAD) is int and 0 < FREEZE_LEAD < 31, '冻结提前量无效')
CAUTION = ('已经签好并交出去的单据，钱包撤不回来。要全额退款，必须在卖家给收款单签字之前，'
           '让双方进入仅退款。')
WAIT = '暂停交付。请交接原冻结消息并核对买家最高付款单。截止前未完成确认和结账，只能等原退款到期。'


def context(row):
    plan = row['refund']['plan']
    return plan['source'], plan['buyer'], row['owner']


def terms(plan, share):
    return dict(amount=plan['outputs'][-1 if plan.get('kind') == 'proportional' else 0]['value'],
                item=sdk.order_digest([plan, share]))


class Agreement:
    def _message(self, row, message, kind, *, reply='', amount=0, item='', registering=False):
        source, buyer, seller = context(row)
        require(sdk.verify_order_message(message, kind, source, buyer, seller) and
                message['reply'] == reply and message['amount'] == amount and message['item'] == item,
                '订单消息签字、用途、锁款、最终金额或原单不符')
        latest = self.store.device(buyer, seller)
        require(message['device'] >= latest if registering else message['device'] == latest,
                '设备已停用或未登记，请先向本卖家交接最新设备凭证')

    def register_device(self, source, message):
        message = deepcopy(message)
        with self.store.writer():
            row = self._read(source)
            self._message(row, message, 'device', registering=True)
            _, buyer, seller = context(row)
            require(message['device'] > 0, '需要新设备凭证')
            if message['device'] > self.store.device(buyer, seller):
                self.store.register(buyer, seller, message)
            return dict(device=message['device'])

    def _active_ack(self, row):
        return bool(row.get('ack') and row['ack']['device'] == self.store.device(context(row)[1], self.owner))

    def _freeze(self, row):
        source, buyer, seller = context(row)
        require(self.wallet and row['phase'] in ('OPEN', 'FROZEN') and row['best']
                and not row.get('refundOnly'), '未收单、已结账或仅退款，不能冻结')
        best = row['best']
        row['phase'] = 'FROZEN'
        row['freeze'] = sdk.order_message(self.wallet, 'freeze', source, buyer, seller,
                                          **terms(best['plan'], best['buyer']))
        row['progress'].update(state='WAIT_ACK', paused=True, notice=WAIT)

    def freeze(self, source):
        with self.store.writer():
            row = self._read(source)
            self._settleable(source, row)
            require(row['phase'] in ('OPEN', 'FROZEN'), '已经结账')
            if not row.get('freeze'):
                self._freeze(row)
                self.store.save(source, row)
            return self._view(row)

    def freeze_request(self, source):
        with self.store.writer():
            row = self._read(source)
            require(row['phase'] == 'FROZEN' and row.get('freeze') and not row.get('refundOnly'),
                    '没有待确认的冻结消息')
            self._settleable(source, row)
            return row['freeze']

    def _verify_ack(self, row, message):
        request, best = row.get('freeze'), row['best']
        require(request and sdk.verify_order_message(request, 'freeze', *context(row)),
                '缺少卖家原冻结消息，禁止补签')
        binding = terms(best['plan'], best['buyer'])
        require(all(request[k] == v for k, v in binding.items()), '冻结金额或原付款单已经变化')
        self._message(row, message, 'ack', reply=sdk.order_digest(request), **binding)

    def acknowledge(self, source, message, higher=None):
        message, higher = deepcopy((message, higher))
        with self.store.writer():
            row = self._read(source)
            require(not row.get('refundOnly') and row.get('freeze') and message,
                    '已进入仅退款或未冻结')
            if row.get('ack') == message or row.get('higher') == message:
                require(message['device'] == self.store.device(context(row)[1], self.owner),
                        '旧设备已经停用')
                return self._view(row)
            require(row['phase'] == 'FROZEN' and (not row.get('ack') or
                    (higher is None and row['ack']['device'] < self.store.device(context(row)[1], self.owner))),
                    '已确认或结账，禁止改变')
            self._settleable(source, row)
            if higher is not None:
                require(set(higher) == {'plan', 'share', 'transaction', 'message'}
                        and higher['transaction'] is None, '请提供买家已签的更高付款原单')
                plan, share = higher['plan'], higher['share']
                sdk.quote(plan)
                binding = terms(plan, share)
                self._message(row, message, 'higher', reply=sdk.order_digest(row['freeze']), **binding)
                self._message(row, higher['message'], 'payment', **binding)
                require(plan['kind'] == 'cumulative' and plan['source'] == source
                        and plan['seller'] == self.owner and plan['rate'] == self.rate
                        and binding['amount'] > self._view(row)['highest']
                        and sdk.verify_share(plan, share)
                        and sdk.public_address(share['publicKey']) == context(row)[1],
                        '更高付款原单、签字人、费率或金额不符')
                row['best'] = dict(plan=plan, buyer=share, approvedRate=self.rate, device=higher['message'])
                row['higher'] = message
                self._freeze(row)
            else:
                self._verify_ack(row, message)
                row['ack'] = message
                row['progress'].update(state='ACKED', paused=True, notice='已收到买家冻结确认，尚未到账。暂停交付。')
            self.store.save(source, row)
            return self._view(row)

    def refund_message(self, source):
        with self.store.writer():
            row = self._read(source)
            require(row.get('refundOnly') and row.get('refundMessage'), '缺少卖家原仅退款通知')
            return row['refundMessage']

    def confirm_refund(self, source, message):
        message = deepcopy(message)
        with self.store.writer():
            row = self._read(source)
            require(row.get('refundOnly') and row.get('refundMessage'), '没有仅退款通知')
            require(message, '缺少买家的仅退款确认')
            if row.get('refundAck') != message:
                self._message(row, message, 'refund-ack', reply=sdk.order_digest(row['refundMessage']))
                row['refundAck'] = message
                self._refund_state(row)
                self.store.save(source, row)
            return self._view(row)

    @staticmethod
    def _refund_state(row):
        agreed = bool(row.get('refundAck') or row.get('refundRequest'))
        row['progress'].update(refundAgreed=agreed, paused=True)
        if row['progress']['state'] not in ('REFUNDED', 'CHECK_REQUIRED', 'SPENT_UNKNOWN'):
            row['progress'].update(state='REFUND_ONLY', notice=(
                '双方已同意仅退款。停止交付，等待买家到期提交原退款单，尚未确认到账。' if agreed
                else '等待对方确认仅退款。停止交付，请交接原仅退款消息。'))

    def refund_copy(self, source):
        with self.store.writer():
            row = self.store.refund_record(source)
            require(row['owner'] == self.owner, '卖家不符')
            self._verify_refund(row)
            return row['refund']

    @staticmethod
    def _verify_refund(row):
        packet = row['refund']
        plan = packet['plan']
        require(plan.get('kind') == 'refund' and plan['buyer'] == row['lock']['source']['address']
                and plan['source']['address'] == sdk.joint_address(plan['buyer'], row['owner'])
                and sdk.verify_transaction(plan, packet['shares'], packet['transaction']), '缺少原始完整退款单')
