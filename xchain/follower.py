"""Read-only v2 follower. Import only signed descriptors tied to local node blocks."""
import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import stat

import identity as x


def reader(root, port):
    """Restrict the client to local cookie-authenticated chain reads."""
    root = Path(root)
    x.need(root.is_absolute() and root.resolve() == root and root.is_dir() and
           root.stat().st_uid == os.getuid() and not stat.S_IMODE(root.stat().st_mode) & 0o077,
           'private_node_directory')
    marker = root/('.'+x.NETWORK)
    x.need(not marker.is_symlink() and marker.read_text().strip() == x.GENESIS, 'chain_marker')
    cookie = root/x.NETWORK/'.cookie'
    x.need(cookie.resolve() == cookie and cookie.is_file() and 1024 <= port <= 65535, 'node_cookie')
    auth = 'Basic ' + base64.b64encode(cookie.read_bytes().strip()).decode('ascii')

    def call(method, *params):
        x.need(method in ('getblockchaininfo','getblockhash','getblock','getbestblockhash'), 'read_only')
        req = json.dumps(dict(id=1, method=method, params=params))
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        try:
            conn.request('POST','/',req,{'Authorization':auth,'Content-Type':'application/json'})
            response = conn.getresponse()
            x.need(response.status == 200, 'node_unavailable')
            reply = json.loads(response.read())
            x.need(reply['id'] == 1 and not reply.get('error'), 'node_reply')
            return reply['result']
        finally:
            conn.close()
    return call


def anchors(index):
    rows = {}
    for height, block in enumerate(index.blocks, index.start+1):
        for tx in block['txs']:
            try:
                for script in x.descriptors(tx):
                    rows.setdefault(script[-32:].hex(), (script, tx['inputs'], height))
            except x.Invalid:
                continue  # malformed anchors confer no authority
    return rows


def bundle(index, after=0):
    """No wallet data, witness, state table or downloaded content is exported."""
    x.number(after, 0, index.height)
    signed = []
    for ref, (script, inputs, height) in anchors(index).items():
        if height <= after or ref not in index.documents:
            continue
        doc = index.documents[ref]
        try:
            x.authenticate(script, doc, inputs, height)
        except x.Invalid:
            continue
        signed.append(doc)
    packet = x.canon(dict(version=1, network=x.NETWORK, genesis=x.GENESIS, documents=signed))
    x.need(len(packet) <= 16*1024*1024 and len(signed)<=1024, 'split_export_by_height')
    return packet


def import_packet(index, packet):
    """Verify the complete batch before allowing it to change the local index."""
    x.need(isinstance(packet, bytes) and len(packet)<=16*1024*1024,'packet_size')
    obj = json.loads(packet)
    x.schema(obj, 'version', 'network', 'genesis', 'documents')
    x.need(obj['network']==x.NETWORK and obj['genesis']==x.GENESIS and
           x.number(obj['version'])==1 and x.canon(obj)==packet,'packet_domain')
    docs = obj['documents']
    x.need(type(docs) is list and len(docs)<=1024, 'packet_count')
    verified = x.Index().supply(*docs)
    x.need(len(verified.documents)==len(docs), 'duplicate_descriptor')
    points = anchors(index)
    for ref, doc in verified.documents.items():
        x.need(ref in points, 'not_on_active_chain')
        script, inputs, height = points[ref]
        x.authenticate(script, doc, inputs, height)
    index.supply(*verified.documents.values())
    return len(docs)


def update(rpc, previous=None, packets=()):
    # Previous is a locally created, private journal. Never load a remote state
    # snapshot as a shortcut around node validation; only import packets.
    if previous is None:
        idx = x.Index()
    else:
        path = Path(previous)
        x.need(not path.is_symlink() and path.is_file() and path.stat().st_uid==os.getuid()
               and not path.stat().st_mode & 0o022, 'untrusted_journal')
        data = json.loads(path.read_bytes())
        x.need(data['origin']==x.GENESIS and data['start']==0, 'unknown_checkpoint')
        expected = data['blocks'][-1]['hash'] if data['blocks'] else x.GENESIS
        idx = x.Index.load(path,expected)
    stats = x.sync(idx,rpc)
    stats['imported'] = sum(import_packet(idx,p) for p in packets)
    x.need(rpc('getbestblockhash') == idx.tip, 'head_changed')
    stats.update(fingerprint=idx.fingerprint(), missing=len(idx.missing),unknown=len(idx.unknown),
                 accounts=len(idx.state['accounts']),orders=len(idx.state['orders']))
    return idx, stats


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data',required=True,type=Path)
    ap.add_argument('--rpcport',required=True,type=int)
    ap.add_argument('--previous',type=Path)
    ap.add_argument('--packet',action='append',default=[],type=Path)
    ap.add_argument('--save',required=True,type=Path)
    ap.add_argument('--export',type=Path)
    ap.add_argument('--after',type=int,default=0)
    args = ap.parse_args()
    for dest in (args.save,args.export):
        if dest is not None:
            x.need(not dest.exists() and not dest.is_symlink() and
                   args.data.resolve() not in dest.resolve().parents,'choose_new_path_outside_node')
    def read(path):
        with path.open('rb') as stream:
            return stream.read(16*1024*1024+1)
    idx, stats = update(reader(args.data,args.rpcport),args.previous,map(read,args.packet))
    if args.export:
        packet = bundle(idx,args.after)
        with args.export.open('xb') as f:
            f.write(packet)
    idx.save(args.save)
    print(json.dumps(stats,sort_keys=True))


if __name__=='__main__':
    main()
