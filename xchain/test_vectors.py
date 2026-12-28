"""Pinned NIST ACVP-Server public sigVer test group 1. Only public test values are read."""
import hashlib, json, subprocess, sys
from pathlib import Path
from pq import Key,verify
from tx import Tx,Source,p2pk,lock
# https://github.com/usnistgov/ACVP-Server/tree/3adf0837732eab0f801b387692b2db2166687208/gen-val/json-files/ML-DSA-sigVer-FIPS204
def load(path,sha):
    data=path.read_bytes()
    assert hashlib.sha256(data).hexdigest()==sha
    return json.loads(data)['testGroups'][0]
def main(directory,noble):
    group=load(directory/'prompt.json','c079f98addbde09bb8a577fa37683fa592a32e82ea116f1de21c91eda8c8c9bb')
    ans=load(directory/'expectedResults.json','09404115e6ae01df4d7da39d26923f5e7d0f4f4aa8337968e06151ec322e4013')
    assert group['parameterSet']=='ML-DSA-44' and group['preHash']=='pure'
    tests=group['tests']
    expected={v['tcId']:v['testPassed'] for v in ans['tests']}
    key=Key()
    msg=Tx([Source('12'*32,0,2000,p2pk(key.public))],[(1000,lock(p2pk(key.public)))],99).message()
    data=dict(tests=tests,pub=key.public.hex(),msg=msg.hex(),sig=key.sign(msg).hex())
    other=json.loads(subprocess.check_output(['node',str(Path(__file__).with_name('interop.mjs')),str(noble.resolve())],input=json.dumps(data).encode()))
    assert len(other['results'])==len(tests)==len(expected)
    for q,wallet in zip(tests,other['results']):
        actual=verify(*(bytes.fromhex(q[k]) for k in ('pk','message','signature','context')))
        assert actual==wallet==expected[q['tcId']],q['tcId']
    pub,sig=map(bytes.fromhex,[other['pub'],other['sig']])
    assert verify(pub,msg,sig) and not verify(pub,msg.replace(b'local-v2',b'local-v3'),sig)
    print(json.dumps(dict(group=1,tested=len(tests),positive=sum(expected.values()),negative=len(tests)-sum(expected.values()),openssl_to_noble=True,noble_to_openssl=True,wrong_domain_rejected=True)))
if __name__=='__main__': main(Path(sys.argv[1]),Path(sys.argv[2]))
