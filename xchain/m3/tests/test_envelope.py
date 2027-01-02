"""Round trips, strict encoding and binding, without contacting a node."""
import json
import struct
import unittest
from copy import deepcopy
from unittest.mock import Mock

from .. import sdk
from ..envelope import AuthorMismatch, authenticate, canonical, encode_script, parse_script


class EnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.w = sdk.create_wallet()
        self.addCleanup(self.w.close)
        self.src = dict(txid='ab'*32, vout=13, value=5_000_000, address=self.w.address)
        self.rec = dict(namespace='lab.any-2', type='demo', ref='',
                        content={'z': ['中文\n☕', -4, {}], 'a': {'a': 'é'}})
        self.tx = sdk.build_record(self.w, self.src, self.rec, 137)
        self.env = self.tx['envelope']
        self.raw = encode_script(self.env)

    def parse(self, data):
        return parse_script(data, self.src['txid'], self.src['vout'], self.src['address'])

    def test_mandatory_first_input_owner_inside_envelope(self):
        other = sdk.create_wallet()
        self.addCleanup(other.close)
        point = (self.src['txid'], self.src['vout'])
        for func, record in ((authenticate, self.env), (parse_script, self.raw)):
            with self.assertRaises(TypeError):
                func(record, *point)
            for wrong in (other.address, None, ''):
                with self.assertRaises(AuthorMismatch):
                    func(record, *point, wrong)
        self.assertEqual(authenticate(self.env, *point, self.src['address']), self.w.address)

    def test_only_sign_v1_and_reject_small_change(self):
        self.assertTrue(self.tx['hex'].startswith('01000000'))
        with self.assertRaises(TypeError):
            sdk.build_record(self.w, self.src, self.rec, 137, wire_version=2)
        with self.assertRaises(ValueError):
            sdk.build_record(self.w, self.src, dict(self.rec, version=2), 137)
        for n in range(1, 10):
            with self.assertRaisesRegex(ValueError, 'DUST'):
                sdk.build_record(self.w, dict(self.src, value=self.tx['fee']+n), self.rec, 137)
        ok = dict(self.src, value=self.tx['fee']+10)
        self.assertEqual(sdk.quote_record(ok, self.rec, 137)['change'], 10)

    def test_six_fields_and_exact_wire(self):
        self.assertEqual(self.parse(self.raw), self.env)
        self.assertEqual(set(self.env), {'version','namespace','type','ref','content','auth'})
        self.assertEqual(self.raw[5:9], b'XCAI')
        self.assertEqual(self.raw[9:], canonical(self.env))
        self.assertEqual(len(bytes.fromhex(self.tx['hex'])), self.tx['bytes'])
        self.assertTrue(sdk.verify_transaction(self.src, self.env, 137, self.tx['hex']))
        self.assertEqual(sdk.quote_record(self.src, self.rec, 137)['fee'], self.tx['fee'])
        self.rec['content']['z'][0] = 'changed'
        self.assertEqual(self.raw, encode_script(self.env))

    def test_every_field_authenticated(self):
        for key, bad in dict(version=2, namespace='company', type='post', ref='cd'*32,
                             content={'a':'changed'}, auth={'signature':'00'*2420}).items():
            with self.subTest(field=key):
                self.assertFalse(sdk.verify_record(self.src, dict(self.env, **{key:bad})))
        for k in ('signature','publicKey'):
            damaged = deepcopy(self.env)
            original = damaged['auth'][k]
            damaged['auth'][k] = ('1' if original[0]=='0' else '0') + original[1:]
            self.assertFalse(sdk.verify_record(self.src, damaged))
        self.assertFalse(sdk.verify_record(self.src, dict(self.env, expiry=1)))

    def test_outpoint_transaction_and_author_binding(self):
        foreign = sdk.create_wallet()
        self.addCleanup(foreign.close)
        for override in (dict(txid='00'*32),dict(vout=14),dict(address=foreign.address)):
            self.assertFalse(sdk.verify_record(dict(self.src,**override), self.env))
        self.assertFalse(sdk.verify_transaction(dict(self.src,value=99999), self.env,137,self.tx['hex']))
        self.assertFalse(sdk.verify_transaction(self.src,self.env,137,self.tx['hex']+'00'))
        self.assertFalse(sdk.verify_transaction(self.src,self.env,1000,self.tx['hex']))
        with self.assertRaises(ValueError):
            sdk.build_record(foreign, self.src, self.rec, 137)

    def test_noncanonical_frames_never_indexed(self):
        def push(raw):
            return b'\x00\x6a\x4d'+struct.pack('<H',len(raw))+raw
        body = canonical(self.env)
        for candidate in (self.raw+b'\x00', self.raw[1:], self.raw[:-1], b'\x00'*4+self.raw,
                          push(b'XCAI'+bytes(4)+body), push(b'XCAI'+body+b'\n'),
                          push(b'XCAI{"version":1,'+body[1:]), push(b'XCAI\xff'),
                          push(b'XCAI'+json.dumps(self.env).encode()),
                          push(b'XCAI'+body.replace(b'"version":1',b'"version":1.0')),
                          push(b'XCAI'+b'['*2000+b']'*2000)):
            with self.assertRaises(ValueError):
                self.parse(candidate)

    def test_size_types_labels_and_quote(self):
        exact = dict(self.rec, content={'a':'a'*8184})
        self.assertEqual(len(canonical(exact['content'])),8192)
        fee = sdk.quote_record(self.src,exact,1)['fee']
        self.assertEqual(sdk.build_record(self.w,self.src,exact,1)['fee'], fee)
        for bad in (None, {}, {'a':'a'*8185}, {'a':True}, {'a':2**53}, {'a':1.2},
                    {'a':None}, {'a':'\ud800'}, {'1bad':7}, {'a':[[[[[[[[9]]]]]]]]}):
            with self.assertRaises(ValueError):
                sdk.quote_record(self.src, dict(self.rec,content=bad), 1)
        for bad in (dict(namespace='XCAI'),dict(namespace='a\n'),dict(type=''),dict(ref='123'),
                    dict(type='a'*65),dict(more=4)):
            with self.assertRaises(ValueError):
                sdk.quote_record(self.src, dict(self.rec,**bad), 1)
        with self.assertRaises(ValueError):
            sdk.quote_record(dict(self.src,value=fee),exact,1)

    def test_publish_stops_before_broadcast(self):
        from ...m2 import sdk as pq
        for answers in ([{'chain':'wrong'}], [{'chain':pq.network},'0'*64],
                        [{'chain':pq.network},pq.genesis,None],
                        [{'chain':pq.network},pq.genesis,
                         {'scriptPubKey':{'hex':pq.lock_hex(self.w.address)},'value':1}]):
            rpc = Mock(side_effect=answers)
            with self.assertRaises(ValueError):
                sdk.publish(rpc,self.w,self.src,self.rec,1)
            self.assertNotIn('sendrawtransaction',[r.args[0] for r in rpc.call_args_list])

    def test_source_callback_cannot_rewrite_the_record(self):
        from ...m2 import sdk as pq
        from ...m2.mining.light import outputs, txid
        submitted = []

        def rpc(method, *args):
            if method == 'getblockchaininfo':
                self.rec['content']['a'] = 'unapproved change'
                return dict(chain=pq.network)
            if method == 'getblockhash':
                return pq.genesis
            if method == 'gettxout':
                return dict(scriptPubKey=dict(hex=pq.lock_hex(self.w.address)),value=0.05)
            self.assertEqual(method,'sendrawtransaction')
            raw = bytes.fromhex(args[0])
            submitted.append(self.parse(outputs(raw)[1][1]))
            return txid(raw)

        sdk.publish(rpc,self.w,self.src,self.rec,137)
        self.assertEqual(len(submitted),1)
        self.assertEqual(submitted[0]['content'], self.env['content'])
