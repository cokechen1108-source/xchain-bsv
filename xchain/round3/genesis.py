"""Closed-field genesis preparation. No RPC, funds, signatures or CPU mining.
The serve subcommand is for the future operator only. A seal is written
only for the actual full target. Run from the repository root with -m.
"""
import argparse
import getpass
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import struct
import time

from ..m2.mining.light import hash256, require, target
from ..m2.mining.stratum import interface
from ..round4.field import check_time
from ..review1.ops.start import clock_options, verify_clock
from ..round6.time_wait import completed

BITS = 0x1a0290ef
DIFFICULTY = 262144
SHARE = target(0x1d00ffff)//DIFFICULTY
LABEL = b'xChain PQ V4 | closed | 2026-12-29'


def coinbase_parts():
    # Identical to ClosedGenesis in src/chainparams.cpp. Script pushes
    # 486604799, CScriptNum(4), the fixed timestamp label, then 8 nonce bytes.
    script = bytes.fromhex('04ffff001d0104')+bytes([len(LABEL)])+LABEL+b'\x08'
    prefix = (struct.pack('<IB',1,1)+bytes(32)+b'\xff'*4+bytes([len(script)+8])+script)
    suffix = b'\xff'*4+b'\x01'+bytes(8)+b'\x01\x6a'+bytes(4)
    return prefix, suffix


def header(stamp,nonce,extra):
    require(len(extra)==8, 'extra nonce length')
    left,right = coinbase_parts()
    root = hash256(left+extra+right)
    return struct.pack('<I32s32sIII',1,bytes(32),root,stamp,BITS,nonce)


def verify(seal):
    require(re.fullmatch('[0-9a-f]{96}',seal), '创世证明长度或编码不正确')
    stamp,nonce=int(seal[:8],16),int(seal[8:16],16)
    digest=hash256(header(stamp,nonce,bytes.fromhex(seal[16:32])))
    require(digest[::-1].hex()==seal[32:] and int.from_bytes(digest,'little')<=target(BITS),
            '创世哈希或工作量不正确')
    return seal[32:]


def job(extra1, stamp):
    left,right=coinbase_parts()
    return [extra1.hex(), '00'*32, left.hex(), right.hex(), [], '00000001',
            f'{BITS:08x}', f'{stamp:08x}', True]


def send(conn, msg):
    conn.sendall(json.dumps(msg,separators=(',',':')).encode()+b'\n')


def session(conn, worker, password, start, timeout, output):
    extra1=secrets.token_bytes(4)
    stamp=int(time.time())
    task=job(extra1,stamp)
    subscribed=authorized=False
    seen=set()
    with conn.makefile('rb') as reader:
        while time.monotonic()-start<timeout:
            line=reader.readline(4097)
            if not line:
                return False
            require(len(line)<=4096 and line.endswith(b'\n'), '消息过长')
            req=json.loads(line)
            require(type(req) is dict,'消息格式错误')
            args=req.get('params',[])
            method=req.get('method')
            rid=req.get('id')
            require(isinstance(args,list) and type(rid) in (str,int), '消息字段错误')
            result,error,issue=True,None,False
            if method=='mining.configure':
                result={k:False for k in args[0] if type(k) is str} if args and type(args[0]) is list else {}
            elif method=='mining.subscribe' and not subscribed:
                subscribed=True
                result=[[['mining.set_difficulty',task[0]],['mining.notify',task[0]]],
                        extra1.hex(),4]
            elif method=='mining.authorize' and subscribed and not authorized:
                authorized=(len(args)==2 and args[0]==worker and isinstance(args[1],str)
                            and hmac.compare_digest(args[1],password))
                result=issue=authorized
            elif method=='mining.extranonce.subscribe' and subscribed:
                pass
            elif method=='mining.submit' and authorized:
                require(len(args)==5 and args[0]==worker and
                        all(type(v) is str and re.fullmatch('[0-9a-fA-F]{8}',v) for v in args[2:]),
                        '提交字段错误')
                _,wid,e2,ts,number=args
                t,n=int(ts,16),int(number,16)
                extra=extra1+bytes.fromhex(e2)
                digest=hash256(header(t,n,extra))
                value=int.from_bytes(digest,'little')
                try:
                    check_time(t, 0)
                except ValueError as exc:
                    error=[21,str(exc),None]
                if wid!=task[0] or t<stamp:
                    error=[21,'stale',None]
                if error is not None:
                    send(conn,dict(id=rid,result=False,error=error))
                    continue
                if digest in seen:
                    error=[22,'duplicate',None]
                elif value>SHARE:
                    error=[23,'low share',None]
                elif value<=target(BITS):
                    seal=f'{t:08x}{n:08x}'+extra.hex()+digest[::-1].hex()
                    verify(seal)
                    check_time(t, 0)  # Recheck immediately before creating the file.
                    with output.open('x') as f:
                        f.write(seal+'\n')
                        f.flush()
                        os.fsync(f.fileno())
                    send(conn,dict(id=rid,result=True,error=None))
                    return True
                else:
                    require(len(seen)<4096,'请重新连接矿机')
                    seen.add(digest)
                    print('accepted partial share',len(seen),flush=True)
                result=error is None
            else:
                result,error=False,[20,'unsupported',None]
            send(conn,dict(id=rid,result=result,error=error))
            if method=='mining.authorize' and not authorized:
                return False
            if issue:
                send(conn,dict(id=None,method='mining.set_difficulty',params=[DIFFICULTY]))
                send(conn,dict(id=None,method='mining.notify',params=task))
    return False


def serve(options):
    # No default external interface, worker, credential or output. No existing
    # seal may be replaced. Restrict the service to one explicit LAN peer.
    addr=interface(options.pqlan)
    remote=ipaddress.IPv4Address(options.miner)
    require(remote in addr.network and remote not in (addr.ip,addr.network.network_address,
            addr.network.broadcast_address) and not addr.ip.is_loopback, '需要同一封闭网的两台设备')
    require(1024<=options.port<=65535 and 1<=options.seconds<=3600, '端口或时限错误')
    require(re.fullmatch('[A-Za-z0-9_.-]{1,64}',options.worker), '矿工编号错误')
    path=options.out
    require(path.is_absolute() and not path.exists() and not path.is_symlink() and
            path.parent.is_dir() and not path.parent.is_symlink() and
            path.parent.stat().st_uid==os.getuid() and not path.parent.stat().st_mode & 0o077,
            '请使用自己的独立 0700 目录和新的证明文件名')
    password=getpass.getpass('本次创世矿工临时口令，不回显 ')
    require(password.isascii() and password.isprintable() and 16<=len(password)<=128,'临时口令无效')
    verify_clock(options)
    start=time.monotonic()
    with socket.socket() as listener:
        listener.bind((str(addr.ip),options.port))
        listener.listen(1)
        listener.settimeout(1)
        print('等待指定矿机提交有效创世工作量',flush=True)
        while time.monotonic()-start<options.seconds and not path.exists():
            try:
                client,peer=listener.accept()
            except socket.timeout:
                continue
            with client:
                if peer[0]!=str(remote):
                    continue
                client.settimeout(60)
                try:
                    if session(client,options.worker,password,start,options.seconds,path):
                        break
                except (OSError,ValueError,TypeError,RecursionError):
                    print('连接中断或提交无效，未更改已有证明',flush=True)
    require(path.is_file(),'未取得目标工作量，请停机检查，禁止启动节点')
    digest = verify(path.read_text().strip())
    completed()
    verify_clock(options)
    print(digest)


if __name__=='__main__':
    os.umask(0o077)
    cli=argparse.ArgumentParser()
    commands=cli.add_subparsers(dest='action',required=True)
    check=commands.add_parser('verify')
    check.add_argument('seal',type=Path)
    check.add_argument('--fresh', action='store_true', help='首次起链时检查创世时间窗口')
    start=commands.add_parser('serve')
    clock_options(start)
    start.set_defaults(role='A')
    for arg in ('miner','worker'):
        start.add_argument('--'+arg,required=True)
    start.add_argument('--port',type=int,default=3332)
    start.add_argument('--seconds',type=int,default=1800)
    start.add_argument('--out',type=Path,required=True)
    options=cli.parse_args()
    if options.action=='verify':
        seal=options.seal.read_text().strip()
        digest=verify(seal)
        if options.fresh:
            check_time(int(seal[:8],16), 0)
        print(digest)
    else:
        serve(options)
