"""Test-side buyer. Production checkout never synthesizes acknowledgments."""
from xchain.m2 import sdk


def message(buyer, plan, share, kind, reply='', device=0):
    target = plan['outputs'][-1 if plan['kind'] == 'proportional' else 0]
    return sdk.order_message(buyer, kind, plan['source'], buyer.address, target['address'],
                             amount=target['value'], item=sdk.order_digest([plan, share]),
                             reply=reply, device=device)


def offer(buyer, plan, share):
    return message(buyer, plan, share, 'payment')


def ack(service, source, buyer, plan, share):
    request = service.freeze_request(source)
    return service.acknowledge(source, message(buyer, plan, share, 'ack', sdk.order_digest(request)))


def finish_freeze(service, source, buyer):
    service.freeze(source)
    best = service.store.read(source)['best']
    return ack(service, source, buyer, best['plan'], best['buyer'])
