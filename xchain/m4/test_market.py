"""Offline checks for the five public listing fields and the supported launcher modes."""
from contextlib import closing, redirect_stderr
from io import StringIO
import json
import sys
from unittest.mock import patch

from xchain.m2 import sdk
from xchain.m3 import sdk as records
from xchain.m4.market import listing, read_listing
from xchain.review8.wall import launch


def refused(call, error=ValueError):
    try:
        call()
    except error:
        return
    raise AssertionError('unexpectedly accepted')


def check_launcher():
    parser = launch.parser()
    for mode in ('wallet', 'seller'):
        assert parser.parse_args([mode]).mode == mode
    base = ['--chrome', 'test', '--extension', 'test', '--profile', 'test', '--check']
    for network in (launch.FAST, launch.FIELD):
        args = parser.parse_args(['browser', *base, '--network', network, '--data', 'test', '--port', '1'])
        assert args.check and args.network == network
    with redirect_stderr(StringIO()):
        refused(lambda: parser.parse_args(['demo', *base, '--web', 'test', '--daemon', 'test',
                                           '--scratch', 'test']), SystemExit)
    assert 'xchain.m4.r8.session' not in sys.modules


def check_listing(seller):
    fields = dict(description='离线合成商品', price=10, fingerprint='ab' * 32, path='store://seller/example')
    source = dict(address=seller.address, txid='01' * 32, vout=0, value=20_000_000)
    request = listing(**fields)
    assert request['content'] == dict(fields, token='')
    for token in ('', 'public-sample'):
        offer = listing(**fields, public_token=token)
        tx = records.build_record(seller, source, offer, 1000)
        envelope = tx['envelope']
        assert set(envelope) == {'version', 'namespace', 'type', 'ref', 'content', 'auth'}
        assert records.verify_transaction(source, envelope, 1000, tx['hex'])
        assert read_listing(source, envelope) == dict(fields, token=token)
    refused(lambda: read_listing(dict(source, vout=1), envelope))
    refused(lambda: read_listing(source, dict(envelope, content=dict(envelope['content'], price=20))))
    for key in ('token', 'private_token', 'buyer', 'sample', 'cipher', 'keyHash'):
        refused(lambda: listing(**fields, **{key: 'not-for-publication'}), TypeError)
    for change in (dict(price=9), dict(price=True), dict(price=1.2), dict(fingerprint='bad'),
                   dict(description='  '), dict(description='文' * 3000), dict(path=''),
                   dict(path='store://account@host/file'), dict(path='file?token=private'),
                   dict(path='file#private'), dict(public_token={'nested': 'invalid'})):
        refused(lambda: listing(**dict(fields, **change)))
    # XCAI remains open to other applications. A valid signature alone cannot
    # make a historical or expanded record an accepted current-market listing.
    for change in (dict(namespace='r8.data'), dict(type='deliver'), dict(ref='02' * 32),
                   dict(content=fields), dict(content=dict(request['content'], seller='extra')),
                   dict(content=dict(request['content'], price=9))):
        foreign = records.build_record(seller, source, dict(request, **change), 1000)['envelope']
        assert records.verify_record(source, foreign)
        refused(lambda: read_listing(source, foreign))


if __name__ == '__main__':
    if not __debug__ or sdk.network != launch.FAST:
        raise SystemExit('Use isolated fast-v4 fixtures with assertions enabled')
    with patch('socket.socket', side_effect=AssertionError('offline only')), closing(sdk.create_wallet()) as seller:
        check_listing(seller)
        check_launcher()
    print(json.dumps(dict(passed=True, network=sdk.network, fields=5, envelopeFields=6,
                          privateTokenOmitted=True, publicTokenRoundTrip=True, wrongSourceRejected=True,
                          invalidOrLegacyRejected=True, demoRemoved=True, broadcast=False)))
