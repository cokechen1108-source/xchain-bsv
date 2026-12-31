"""Local test reward. Signing requires a private terminal and one explicit approval."""
import argparse
from contextlib import closing, contextmanager
import fcntl
from decimal import Decimal
from getpass import getpass
import json
import os
from pathlib import Path
import secrets
import signal
import sys
from functools import wraps
import traceback
from ...m2.mining.standard import check_outputs

from .common import check, guard, light, local_args, local_node, private_folder, save
from ...m2 import sdk
from ...m3.chain import _transaction, read_block
from .blocks import FieldBlocks
from ...round4 import backup
from ...round6 import backup as history


@contextmanager
def locked(folder):
    private_folder(folder)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


def load(folder, password):
    state = backup.read(folder/'encrypted.json', password, 'local')
    # A reservation without a durable signature may mean a crash. Do not
    # silently lose it by exporting an older, incomplete state.
    names = {path.name for path in folder.glob('*.reserved')}
    check(names == {txid+'.reserved' for txid in state['records']},
          '签字记录和本机来源登记不一致，停止签字与导出，请人工核账，勿删除登记。')
    return state


def terminal_input(prompt, seconds=600):
    # Only arm a process-local timer while waiting for a person, never across file writes.
    def expire(*_):
        raise TimeoutError('等候确认超时，钱包已锁定，请重新解锁。')
    if not sys.stdin.isatty():
        return input(prompt)
    previous = signal.signal(signal.SIGALRM, expire)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        return input(prompt)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def private_command(func):
    # A one-shot command has no unlocked session. Do not retain frame locals in failures.
    @wraps(func)
    def run(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except BaseException as exc:
            traceback.clear_frames(exc.__traceback__)
            raise
    return run


@private_command
def open_vault(folder):
    with locked(folder):
        password = getpass('本机测试钱包口令 ')
        state = load(folder, password)
        owner = sdk.restore_wallet(state['seed'], password)
        try:
            with history.locked_history(owner, state) as (confirmed, _):
                check(confirmed, history.UNKNOWN)
            return owner
        except Exception:
            owner.close()
            raise


@private_command
def create(folder):
    folder.mkdir(mode=0o700)
    password = getpass('全新隔离测试钱包口令（至少 12 位） ')
    check(password == getpass('再输入一次 '), '两次口令不同')
    with closing(sdk.create_wallet()) as wallet:
        state = dict(seed=sdk.backup_wallet(wallet, password), records={})
        save(folder/'encrypted.json', backup.seal(state, password, 'local'))
        with history.locked_history(wallet, state) as (_, write):
            write('active')
        with closing(open_vault(folder)) as restored:
            check(wallet.address == restored.address, '本机加密备份复验失败')
        print(wallet.address)


@private_command
def export_full(folder, path):
    with locked(folder):
        password = getpass('本机测试钱包口令 ')
        state = load(folder, password)
        with closing(sdk.restore_wallet(state['seed'], password)) as owner, \
             history.locked_history(owner,state) as (confirmed,_):
            check(confirmed, history.UNKNOWN)
            save(path, backup.seal(state, password, 'export', initial=not state['records']))
            check(backup.read(path, password, 'export') == state, '完整备份复验失败')
            count, head = history.receipt(state)
            if count == 0:
                print('已认证零条签字记录。请独立保存地址，在另一台机器只读核对，切勿启用第二份签字副本。')
            print('完整备份已复验，最新签字序号', count, '历史指纹', head)
            print('请独立留存本回执并作废旧备份，不得从待恢复文件反推序号。')


@private_command
def restore_full(folder, path):
    password = getpass('完整备份口令 ')
    state = backup.read(path, password, 'export')
    with closing(sdk.restore_wallet(state['seed'], password)) as owner, \
         history.locked_history(owner, state) as (confirmed, write):
        def owner_of(row):
            address = row['quote']['source']['address']
            # Compare legacy metadata only after authenticated decryption.
            return sdk.read_legacy_address(address) if address.startswith('xcpq1:') else address
        check(all(owner_of(row) == owner.address
                  for row in state['records'].values()), '记录不属于该钱包')
        if not state['records']:
            state['unverifiedInitial'] = True
        folder.mkdir(mode=0o700)
        with locked(folder) as fd:
            for txid in state['records']:
                save(folder/(txid+'.reserved'), dict(reserved=True))
            os.fsync(fd)
            save(folder/'encrypted.json', backup.seal(state, password, 'local'))
            os.fsync(fd)
            check(load(folder, password) == state, '恢复记录复验失败')
            if not confirmed:
                write('readonly')
            if state.get('unverifiedInitial'):
                confirmed = False
                print('零条记录的恢复副本只读。核对双方地址、最新独立回执并停用原签字副本后方可确认。')
            if not confirmed:
                print(history.UNKNOWN)
        print('已恢复签字记录数', len(state['records']), '可签字' if confirmed else '只读')
        print(owner.address)


@private_command
def confirm_latest(folder):
    with locked(folder) as fd:
        password = getpass('本机测试钱包口令 ')
        state = load(folder, password)
        with closing(sdk.restore_wallet(state['seed'], password)) as owner, \
             history.locked_history(owner,state) as (confirmed,write):
            check(not confirmed, '本机已确认该记录，无需再次确认。')
            if state.get('unverifiedInitial'):
                check(terminal_input('请从独立记录输入本钱包的完整收款地址 ') == owner.address,
                      '地址核对不符，保持只读。')
            history.confirm(state, write, read=terminal_input)
            if state.pop('unverifiedInitial', False):
                temp = folder/('pending-' + secrets.token_hex(16))
                save(temp, backup.seal(state, password, 'local'))
                os.replace(temp, folder/'encrypted.json')
                os.fsync(fd)
                check(load(folder, password) == state, '核对结果写入失败，停止操作')
            print('已记录人工核对。每次签字后须立即导出最新完整备份，作废旧备份。')


def units(coin):
    value = Decimal(str(coin['value']))*100_000_000
    check(value > 0 and int(value) == value, '节点金额精度异常')
    return int(value)


def funding(rpc, height, owner):
    check(height >= 5, '前四块无奖励')
    block = rpc('getblockhash', height)
    reward = rpc('getblock', block, 1)['tx'][0]
    out = rpc('gettxout', reward, 0, True)
    check(out and out['coinbase'] and out['confirmations'] >= 500 and
          out['bestblock'] == rpc('getbestblockhash') and
          out['scriptPubKey']['hex'] == sdk.lock_hex(owner) and
          block == rpc('getblockhash', height), '奖励未成熟、已花费、链头变化或地址不符')
    return dict(address=owner, txid=reward, vout=0, value=units(out))


@private_command
def pay(rpc, folder, height, to, amount, rate, receipt):
    check(not receipt.exists(), '请为凭据选择新文件')
    private_folder(receipt.parent)
    with locked(folder) as fd:
        password = getpass('本机测试钱包口令 ')
        state = load(folder, password)
        with closing(sdk.restore_wallet(state['seed'], password)) as wallet, \
             history.locked_history(wallet, state) as (confirmed, write):
            check(confirmed, history.UNKNOWN)
            quote, tx = sign_reward(rpc, folder, height, to, amount, rate, fd, state, wallet, write)
            temp = folder/('pending-' + secrets.token_hex(16))
            save(temp, backup.seal(state, password, 'local'))
            os.replace(temp, folder/'encrypted.json')
            os.fsync(fd)
            check(load(folder, password) == state, '签字记录未准确保存，停止广播')
            write('active')
            print('已签字，序号', len(state['records']), '请立即导出最新完整备份并作废旧备份。')
    source = quote['source']
    save(receipt, dict(genesis=light.GENESIS, txid=tx['txid'], **quote))
    check(funding(rpc, height, source['address']) == source, '广播前来源发生变化')
    check(rpc('sendrawtransaction', tx['hex']) == tx['txid'], '提交结果异常，停机人工核账')
    print('本机节点已接收，尚需自然出块确认', tx['txid'])


def sign_reward(rpc, folder, height, to, amount, rate, fd, state, wallet, write):
    check(to != wallet.address and len(sdk.members(to)) == 1, '请用另一测试钱包的单签地址')
    source = funding(rpc, height, wallet.address)
    if source['txid'] in state['records']:
        raise FileExistsError('该来源已有签字记录，拒绝重复签字，请核对原交易。')
    plan = sdk.payment(source, to, amount, rate)
    price = sdk.quote(plan)
    quote = dict(source=source, height=height, outputs=plan['outputs'], **price)
    print('单位为最小单位，费率按每 1000 字节计。请逐项确认来源、收款、找零和费用。')
    print(json.dumps(quote, indent=2))
    minimum = sdk.node_rate(rpc)
    cost = sdk.fee_check(price['bytes'], price['fee'], minimum)
    print(cost['message'])
    prompt = '输入 PAY 接受未必打包的风险并继续，其余取消 ' if cost['low'] else '输入 PAY 确认本次测试支出 '
    check(terminal_input(prompt) == 'PAY', '已取消')
    check(sdk.node_rate(rpc) == minimum, '打包门槛发生变化，请重新核对')
    check(funding(rpc, height, wallet.address) == source, '签字前来源发生变化')
    # Exclusive durable reservation survives a lost RPC response. Never retry
    # by signing again. Keep this directory private, including signed bytes.
    reservation = folder/(source['txid']+'.reserved')
    write('pending')
    save(reservation, dict(reserved=True))
    os.fsync(fd)
    tx = sdk.combine(plan, [sdk.sign_plan(wallet, plan)])
    check_outputs(bytes.fromhex(tx['hex']))
    state['records'][source['txid']] = dict(quote=quote, signed=tx)
    return quote, tx


def _wallet_node(args):
    return FieldBlocks(args.data, args.rpcport, lambda: local_node(args))


def _confirmed(rpc, height, block, txid=None):
    if isinstance(rpc, FieldBlocks):
        actual, items = read_block(rpc, height, rpc('getblockhash', height-1))
        check(actual == block, '读取期间主链发生变化')
    else:
        # Existing in-memory adapters provide decoded records.
        items = [(t['txid'], bytes.fromhex(t['hex'])) for t in rpc('getblock', block, 2)['tx']]
    if txid is None:
        return items[0]
    return next(item for item in items if item[0] == txid)


def verify(rpc, receipt, role, local_address):
    check(receipt['genesis'] == light.GENESIS, '凭据网络不符')
    txid, source, height = receipt['txid'], receipt['source'], receipt['height']
    dest = receipt['outputs'][0]
    check(role in ('A','B') and len(sdk.members(local_address)) == 1 and
          local_address == (dest['address'] if role == 'B' else source['address']),
          '本机独立保存的公开地址与凭据角色不符')
    tip = rpc('getbestblockhash')
    output = rpc('gettxout', txid, 0, True)
    check(output and not output['coinbase'] and output['confirmations'] > 0 and
          output['bestblock'] == tip, '请等待自然确认，或核对已花费与重组情况')
    mined = rpc('getblockcount') - output['confirmations'] + 1
    check(height >= 5 and mined-height >= 500, '支出区块或奖励成熟度异常')
    block = rpc('getblockhash', mined)
    _, raw = _confirmed(rpc, mined, block, txid)
    prev, pays = _transaction(raw)
    check(light.txid(raw) == txid and len(prev) == 1 and prev[0][:2] ==
          (bytes.fromhex(source['txid'])[::-1], 0), '确认交易的来源不符')
    reward_block = rpc('getblockhash', height)
    cb_id, cb_raw = _confirmed(rpc, height, reward_block)
    check(light.txid(cb_raw) == source['txid'] == cb_id and source['vout'] == 0 and
          light.outputs(cb_raw)[0] == (source['value'], bytes.fromhex(sdk.lock_hex(source['address']))),
          '奖励交易不符')
    expected = sdk.payment(source, dest['address'], dest['value'], receipt['rate'])
    check(dest['address'] != source['address'] and len(sdk.members(dest['address'])) == 1
          and expected['outputs'] == receipt['outputs'] and
          pays == [(v['value'], bytes.fromhex(sdk.lock_hex(v['address']))) for v in expected['outputs']]
          and pays[0] == (units(output), bytes.fromhex(output['scriptPubKey']['hex'])) and
          len(raw) == receipt['bytes'] == sdk.quote(expected)['bytes'] and
          source['value'] - sum(v for v, _ in pays) == receipt['fee'] == sdk.quote(expected)['fee'],
          '收款、找零或手续费不符')
    check(rpc('getbestblockhash') == tip, '核账期间链头变化，请重新核对')
    return dict(genesis=light.GENESIS, reward=reward_block, reward_height=height, block=block,
                height=mined, txid=txid, amount=dest['value'], fee=receipt['fee'],
                confirmations=output['confirmations'], payer=source['address'],
                recipient=dest['address'], checked_address=local_address)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    new = commands.add_parser('new')
    new.add_argument('--vault', type=Path, required=True)
    commands.add_parser('confirm-latest').add_argument('--vault', type=Path, required=True)
    for action in ('export', 'restore'):
        cmd = commands.add_parser(action)
        cmd.add_argument('--vault', type=Path, required=True)
        cmd.add_argument('--backup', type=Path, required=True)
    send = commands.add_parser('pay')
    local_args(send)
    send.add_argument('--vault', type=Path, required=True)
    send.add_argument('--height', type=int, required=True)
    send.add_argument('--to', required=True)
    send.add_argument('--amount', type=int, required=True)
    send.add_argument('--rate', type=int, required=True)
    send.add_argument('--receipt', type=Path, required=True)
    verify_cmd = commands.add_parser('verify')
    local_args(verify_cmd)
    verify_cmd.add_argument('--role', choices=('A', 'B'), required=True)
    verify_cmd.add_argument('--address-file', type=Path, required=True)
    verify_cmd.add_argument('--receipt', type=Path, required=True)
    verify_cmd.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    guard()
    check((sdk.network, sdk.genesis) == (light.CHAIN, light.GENESIS), 'SDK 网络不符')
    if args.action == 'verify':
        check(args.address_file.is_file() and not args.address_file.is_symlink()
              and args.address_file.stat().st_uid == os.getuid(), '请指定本人持有的本机地址文件')
        result = verify(_wallet_node(args), json.loads(args.receipt.read_text()),
                        args.role, args.address_file.read_text().strip())
        save(args.out, dict(role=args.role, **result))
        print(json.dumps(result))
        return
    check(sys.stdin.isatty(), '请在本机交互终端操作')
    if args.action == 'new':
        create(args.vault)
    elif args.action == 'confirm-latest':
        confirm_latest(args.vault)
    elif args.action == 'export':
        export_full(args.vault, args.backup)
    elif args.action == 'restore':
        restore_full(args.vault, args.backup)
    else:
        pay(_wallet_node(args), args.vault, args.height, args.to, args.amount, args.rate, args.receipt)


if __name__ == '__main__':
    main()
