"""Separate old network isolation from same-network historical file formats."""
import argparse
from contextlib import closing, redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from unittest.mock import patch

from ..m2 import sdk
from ..round6 import sdk_versions
from accept import FIRST_REWARD, REWARD, coinbase, mine, node, reject, txid

ROOT = Path(__file__).resolve().parents[2]
FIFTH = sdk_versions.BASE
SIXTH = 'f0a33d0613256e688f3005f8f5ed41aafcba2e51'
THIRD = 'e7afdba7bcc4a82c9e4db4e7dba98ed071fa5c31'
OLD_FAST = 'xchain-pq-fast-v3'
OLD_HASH = '12c005dcf35279c1142671e6d71ea8401604b4891f470848478647ed33d47f58'


def source(commit, name):
    return subprocess.check_output(['git', 'show', f'{commit}:xchain/{name}'], cwd=ROOT)


def current_fixture(data):
    # Only for positive same-network tests of historical transaction/backup
    # formats. Never applied to a backup, signed transaction, or production file.
    for old, new in ((OLD_FAST, sdk.network), (OLD_HASH, sdk.genesis)):
        assert data.count(old.encode()) == 1
        data = data.replace(old.encode(), new.encode())
    return data


def bundle(entry, destination):
    modules = Path(os.environ['NODE_MODULES'])
    subprocess.run([modules/'esbuild/bin/esbuild', entry, '--bundle', '--platform=node',
                    '--format=esm', '--log-level=error', '--outfile='+str(destination)],
                   env=dict(os.environ, NODE_PATH=str(modules)), check=True)


def writer(tmp, commit):
    # The cross-network test uses unmodified source at SIXTH.
    for name in ('m2/sdk/sdk.mjs', 'pr1/wallet/journal.mjs', 'pr1/wallet/storage.mjs',
                 'm3/sdk.mjs'):
        data = source(commit, name)
        if commit == FIFTH and name == 'm2/sdk/sdk.mjs':
            data = current_fixture(data)
        path = tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    entry = tmp/'export.mjs'
    entry.write_text("export * from './m2/sdk/sdk.mjs'\n"
                     "export * from './pr1/wallet/journal.mjs'\n"
                     "export * as record from './m3/sdk.mjs'\n")
    bundle(entry, tmp/'writer.mjs')
    return tmp/'writer.mjs'


def domains(tmp, daemon):
    previous = writer(tmp, SIXTH)
    bundle(Path(__file__).with_name('legacy_domains.mjs'), tmp/'run.mjs')
    with subprocess.Popen(['node', tmp/'run.mjs', previous], text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        a, b, joint = json.loads(proc.stdout.readline())
        assert sdk.joint_address(a,b) == joint
        lock = bytes.fromhex(sdk.lock_hex(a))
        src = dict(address=a, txid=txid(coinbase(FIRST_REWARD,lock)), vout=0, value=REWARD)
        assert sdk.payment(src, b, 900001, 137)['outputs'][0]['address'] == b
        print(json.dumps(src), file=proc.stdin, flush=True)
        result = json.loads(proc.stdout.readline())
        assert proc.wait(timeout=20) == 0
    wire = bytes.fromhex(result.pop('wire'))
    assert result['oldGenesis'] == OLD_HASH and result['currentGenesis'] == sdk.genesis
    with node(daemon, tmp/'chain') as rpc:
        for _ in range(FIRST_REWARD + 499):
            mine(rpc,lock)
        coin = rpc('gettxout', src['txid'], 0, False)
        assert coin['confirmations'] == 500 and coin['scriptPubKey']['hex'] == lock.hex()
        with redirect_stdout(io.StringIO()) as log:
            reject(rpc,lock,wire,'signed-by-v3-sdk','pq-signature')
        assert rpc('gettxout', src['txid'], 0, False) == coin
        result.update(rejection=json.loads(log.getvalue()), unspent=True, confirmations=500,
                      daemon=sha256(daemon.read_bytes()).hexdigest(), previous_sdk=SIXTH,
                      oldAddressAcceptedInPython=True, passed=True)
    return result


def versions(tmp, daemon):
    # Keep every assertion in the original two-node test. Adapt only its
    # temporary fifth-round generator, before any wallet or signature exists.
    original_build = sdk_versions.build
    def fixture(folder):
        original_build(folder)
        path = folder/'old.mjs'
        path.write_bytes(current_fixture(path.read_bytes()))
    with patch.object(sdk_versions, 'build', fixture):
        result = sdk_versions.check_versions(tmp,daemon)
    return dict(result, generator_overrides=['network', 'genesis'], same_network_fixture=True)


def workers(tmp, daemon):
    extension = tmp/'extension'
    subprocess.run(['node',ROOT/'xchain/m4/wallet/build.mjs',
                    os.environ['NODE_MODULES'],extension],check=True,stdout=subprocess.DEVNULL)
    bundle(ROOT/'xchain/m4/wallet/test_worker.mjs',tmp/'worker.mjs')
    fifth = json.loads(subprocess.check_output(['node', tmp/'worker.mjs', extension, writer(tmp,FIFTH)]))
    assert fifth['passed'] and fifth['legacyV2']['exactBytes'] and fifth['latestRestored']==101
    # Third-round journal imports the current SDK and storage, as in round six.
    third = source(THIRD,'pr1/wallet/journal.mjs')
    folder = ROOT/'xchain/pr1/wallet'
    modules = Path(os.environ['NODE_MODULES'])
    subprocess.run([modules/'esbuild/bin/esbuild','--bundle','--platform=node','--format=esm',
                    '--log-level=error','--outfile='+str(tmp/'third.mjs')],cwd=folder,input=third,
                   check=True,env=dict(os.environ,NODE_PATH=str(modules)))
    bundle(folder/'test_previous.mjs',tmp/'previous.mjs')
    old = json.loads(subprocess.check_output(['node',tmp/'previous.mjs',tmp/'third.mjs']))
    assert old['passed'] and old['network']==sdk.network
    return dict(fifth=FIFTH, third=THIRD, network=sdk.network, generator_overrides=['network','genesis'],
                same_network_fixture=True, worker=fifth, previous=old, passed=True)


def field(tmp, daemon):
    # Load a private copy of the unmodified v3 writer modules, with a
    # synthetic genesis identical on both sides to isolate the network name.
    from ..round3.field import wallet
    from ..round6 import backup
    assert sdk.network == 'xchain-pq-v4' and sdk.genesis == '1'.zfill(64)
    for name in ('m2/pq_network.py','m2/sdk/__init__.py','m2/sdk/sdk.py','m2/sdk/_openssl.py',
                 'm2/mining/light.py','m3/chain.py','round3/field/wallet.py',
                 'round3/field/common.py','round4/backup.py','round6/backup.py'):
        path = tmp/'sixth'/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(source(SIXTH,name))
    sys.path.insert(0,str(tmp))
    try:
        from sixth.round3.field import wallet as old
    finally:
        sys.path.pop(0)
    assert old.sdk.network == 'xchain-pq-v3' and old.sdk.genesis == sdk.genesis
    password = secrets.token_hex(24)
    vault, archive = tmp/'old', tmp/'backup.json'
    def offline(method, raw):
        assert method == 'sendrawtransaction'
        return txid(bytes.fromhex(raw))
    with redirect_stdout(io.StringIO()), patch.object(old.history,'registry',return_value=tmp/'v3'), \
            patch.object(backup,'registry',return_value=tmp/'v4'), \
            patch.object(old,'getpass',return_value=password), patch.object(wallet,'getpass',return_value=password):
        old.create(vault)
        with closing(old.open_vault(vault)) as owner, closing(old.sdk.create_wallet()) as destination:
            src = dict(address=owner.address,txid='01'*32,vout=0,value=REWARD)
            to = destination.address
            assert sdk.lock_hex(to)==old.sdk.lock_hex(to)
            assert sdk.payment(src,to,1000000,1000)['outputs'][0]['address']==to
        with patch.object(old,'funding',return_value=src), patch('builtins.input',return_value='PAY'):
            old.pay(offline,vault,6,to,1000000,1000,tmp/'receipt')
        old.export_full(vault,archive)
        before = sha256(archive.read_bytes()).digest()
        old.restore_full(tmp/'v3-control',archive)
        assert len(old.load(tmp/'v3-control',password)['records'])==1
        try:
            wallet.restore_full(tmp/'target',archive)
        except ValueError as exc:
            refusal = str(exc)
            assert refusal == wallet.backup.INVALID
        else:
            raise AssertionError('v3 field backup restored under v4')
        assert not (tmp/'target').exists() and not (tmp/'v4').exists()
        assert sha256(archive.read_bytes()).digest()==before
    return dict(previous=SIXTH, source=old.sdk.network, target=sdk.network, synthetic_genesis=True,
                oldAddressAccepted=True, oldBackupRestoresInOldWallet=True, refused=refusal,
                oldArchiveUnchanged=True, newWalletCreated=False, node=False, passed=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('enable test assertions')
    cases = {case.__name__:case for case in (domains,versions,workers,field)}
    cli = argparse.ArgumentParser()
    cli.add_argument('case',choices=cases)
    cli.add_argument('--scratch',type=Path,required=True)
    cli.add_argument('--daemon',type=Path)
    args = cli.parse_args()
    if args.case != 'field':
        assert sdk.network == 'xchain-pq-fast-v4' and sdk.genesis != OLD_HASH
    if args.case in ('domains','versions') and not args.daemon:
        cli.error('test daemon required')
    with tempfile.TemporaryDirectory(dir=args.scratch) as path:
        print(json.dumps(cases[args.case](Path(path).resolve(),args.daemon),
                         ensure_ascii=False, indent=2))
