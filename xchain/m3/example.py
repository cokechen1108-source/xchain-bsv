"""External calling example. Only the public M3 SDK is imported."""
from xchain.m3 import sdk


def publish_sample(data_dir, port, database, wallet, txid, vout, namespace, text, rate, approve):
    """Use a caller-owned local test wallet and a confirmed single-key output."""
    rpc = sdk.LocalNode(data_dir, port)
    with sdk.Client(rpc, database) as client:
        source = client.source(wallet.address, txid, vout)
        record = dict(namespace=namespace, type='notice', ref='', content={'text':text})
        quote = sdk.quote_record(source, record, rate)
        # Pass only immutable strings and integers to the calling UI.
        if approve(namespace, text, txid, vout, quote['fee'], quote['change']) is not True:
            return None
        return client.publish(wallet, source, record, rate)['txid']


def read_after_confirmation(data_dir, port, database, address, namespace):
    with sdk.Client(sdk.LocalNode(data_dir, port), database) as client:
        state = client.sync()
        return dict(tip=state['tip'], custom=client.history(namespace=namespace),
                    identity=client.identities(address), all_related=client.history(address=address),
                    honest=client.reviews(address,'honest'), allegations=client.reviews(address,'fraud'))
