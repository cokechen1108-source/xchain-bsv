"""Local test reward. Signing requires a private terminal and one explicit approval."""
import argparse
from contextlib import closing
from decimal import Decimal
from getpass import getpass
import json
import os
from pathlib import Path
import sys

from .common import check, guard, light, local_args, local_node, private_folder, save
from ...m2 import sdk
from ...m3.chain import _transaction


def open_vault(folder):
    private_folder(folder)
    path = folder/'encrypted.json'
    check(path.is_file() and not path.is_symlink() and not path.stat().st_mode & 0o077,
          '请核对本机加密备份权限')
    return sdk.restore_wallet(json.loads(path.read_text()), getpass('本机测试钱包口令 '))


def create(folder):
    folder.mkdir(mode=0o700)
    password = getpass('全新隔离测试钱包口令（至少 12 位） ')
    check(password == getpass('再输入一次 '), '两次口令不同')
    with closing(sdk.create_wallet()) as wallet:
        save(folder/'encrypted.json', sdk.backup_wallet(wallet, password))
        with closing(open_vault(folder)) as restored:
            check(wallet.address == restored.address, '本机加密备份复验失败')
        print(wallet.address)


def units(coin):
    value = Decimal(str(coin['value']))*100_000_000
    check(value > 0 and int(value) == value, '节点金额精度异常')
    return int(value)


def funding(rpc, height, owner):
    check(height >= 5, '前四块无奖励')
    block = rpc('getblockhash', height)
    reward = rpc('getblock', block, 1)['tx'][0]
    out = rpc('gettxout', reward, 0, True)
    check(out and out['coinbase'] and out['confirmations'] >= 100 and
          out['bestblock'] == rpc('getbestblockhash') and
          out['scriptPubKey']['hex'] == sdk.lock_hex(owner) and
          block == rpc('getblockhash', height), '奖励未成熟、已花费、链头变化或地址不符')
    return dict(address=owner, txid=reward, vout=0, value=units(out))


def pay(rpc, folder, height, to, amount, rate, receipt):
    check(not receipt.exists(), '请为凭据选择新文件')
    private_folder(receipt.parent)
    with closing(open_vault(folder)) as wallet:
        check(to != wallet.address and len(sdk.members(to)) == 1, '请用另一测试钱包的单签地址')
        source = funding(rpc, height, wallet.address)
        plan = sdk.payment(source, to, amount, rate)
        price = sdk.quote(plan)
        quote = dict(source=source, height=height, outputs=plan['outputs'], **price)
        print('单位为最小单位，费率按每 1000 字节计。请逐项确认来源、收款、找零和费用。')
        print(json.dumps(quote, indent=2))
        check(input('输入 PAY 确认本次测试支出 ') == 'PAY', '已取消')
        check(funding(rpc, height, wallet.address) == source, '签字前来源发生变化')
        # Exclusive durable reservation survives a lost RPC response. Never retry
        # by signing again. Keep this directory private, including signed bytes.
        reservation = folder/(source['txid']+'.reserved')
        save(reservation, quote)
        tx = sdk.combine(plan, [sdk.sign_plan(wallet, plan)])
        save(folder/(source['txid']+'.signed'), tx)
    save(receipt, dict(genesis=light.GENESIS, txid=tx['txid'], **quote))
    check(funding(rpc, height, source['address']) == source, '广播前来源发生变化')
    check(rpc('sendrawtransaction', tx['hex']) == tx['txid'], '提交结果异常，停机人工核账')
    print('本机节点已接收，尚需自然出块确认', tx['txid'])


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
    check(height >= 5 and mined-height >= 100, '支出区块或奖励成熟度异常')
    block = rpc('getblockhash', mined)
    raw = next(bytes.fromhex(t['hex']) for t in rpc('getblock', block, 2)['tx'] if t['txid'] == txid)
    prev, pays = _transaction(raw)
    check(light.txid(raw) == txid and len(prev) == 1 and prev[0][:2] ==
          (bytes.fromhex(source['txid'])[::-1], 0), '确认交易的来源不符')
    reward_block = rpc('getblockhash', height)
    cb = rpc('getblock', reward_block, 2)['tx'][0]
    cb_raw = bytes.fromhex(cb['hex'])
    check(light.txid(cb_raw) == source['txid'] == cb['txid'] and source['vout'] == 0 and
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
        result = verify(local_node(args), json.loads(args.receipt.read_text()),
                        args.role, args.address_file.read_text().strip())
        save(args.out, dict(role=args.role, **result))
        print(json.dumps(result))
        return
    check(sys.stdin.isatty(), '请在本机交互终端操作')
    if args.action == 'new':
        create(args.vault)
    else:
        pay(local_node(args), args.vault, args.height, args.to, args.amount, args.rate, args.receipt)


if __name__ == '__main__':
    main()
