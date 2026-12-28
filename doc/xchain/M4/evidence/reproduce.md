# 本机复核步骤

> 仓库复测请先读[阶段索引](../../README.md)。命令从本阶段报告所在目录执行，源码用对应阶段的独立副本。补丁与压缩包仅为原验收包的复核方式，仓库用户可跳过。

先做不启动浏览器、不生成新订单的核对。需要重新跑订单时，使用全新临时目录、测试币与合成文件，不能在上一笔付款状态不明时再点一次付款。资金、密钥、签名、脚本和防堵预算均需独立专家审查。

## 附录 A　已有数据

1. 在本阶段报告所在目录执行。将 `KIT` 设为源码仓库根目录的绝对路径。下面只读取样本，不启动节点。

```sh
set -eu
: "${KIT:?}"
python3 -B "$KIT/xchain/m4/load/verify.py" "$PWD/evidence/load"
```

2. 比较 [重算值](load/verified.json) 与程序输出。每笔只计一次，确认以两个节点都读回为准。对照[原始事件](r8/browser.json)中 `approval` 的 `preparation_ms` 和 `popup_wait_ms`，分别表示操作开始至观察到签字请求、观察到请求至确认按钮可用。观察过程有轮询开销。核对 `negative-package`、`download`、`final` 与[重建结果](r8/replay.json)。
3. 文件树见 [snapshot.json](snapshot.json)。本地验证在独立临时索引和对象目录执行。从原版快照重放累计补丁，或先还原已核对的 M3 树再重放增量补丁。两条路径均用 `git apply --cached --check --whitespace=error`、`git apply --cached --whitespace=error` 和 `git write-tree` 核对。不要对正在使用的工作区重复应用补丁。真实暂存区及 HEAD 无变化。

## 附录 B　使用新数据复跑

在独立源码副本中使用 `xchain/m4/README.md` 附录 A 重新构建并运行自动验收。使用同一版本的 M2 节点、依赖和本机测试版 Chrome，先释放两个演示端口。只在新的临时配置内测试。原始版本与哈希在 `r8/browser.json` 的 `versions` 事件中。若需持续负载复测，另建新的临时目录，依照 `xchain/m4/load/README.md` 执行。不可与浏览器测试共用节点或数据目录。

自动验收正常退出后才做下一步。在本次**全新**复跑的源码根目录下使用下列命令，沿用自动验收的 `LAB`、`DAEMON` 与 `XCHAIN_DEPS`。脚本只用于协议规定的两笔合成样本，重启本次测试的第二个节点，创建空索引，与原索引逐项比较并输出证据。不要指向历史库或真实节点。

```sh
set -eu
umask 077
: "${LAB:?}" "${DAEMON:?}" "${XCHAIN_DEPS:?}"
export S="$LAB" DAEMON XCHAIN_DEPS
/usr/bin/python3 -B - <<'PY'
from pathlib import Path
import os,json,tempfile,hashlib,sys
from xchain.m3 import sdk
from xchain.m3.envelope import canonical
sys.path.insert(0,'xchain/m1')
from accept import node
S=Path(os.environ['S'])
e=S/'evidence'
data=json.loads((e/'browser.json').read_text())
events=[v for v in data if v['event']=='final'][0]
assert data[-1].get('passed')
matches=[]
for directory in S.glob('browser-*/chain'):
 if (directory/'r8.sqlite').is_file():
  with sdk.Client(None,directory/'r8.sqlite') as c:
   if c.snapshot()['tip']==events['tip']: matches.append(directory)
assert len(matches)==1
chain=matches[0]
with sdk.Client(None,chain/'r8.sqlite') as c:
 old=c.snapshot()
assert old['height']==115 and len(old['records'])==11
db=Path(tempfile.mkdtemp(prefix='check-index-',dir=S))/'rebuild.sqlite'
with node(os.environ['DAEMON'],chain/'right') as rpc,sdk.Client(rpc,db) as fresh:
 assert rpc('getconnectioncount')==0 and rpc('getbestblockhash')==old['tip']
 result=fresh.sync()
 now=fresh.snapshot()
 assert old==now and result['added']==116 and not result['rejected']
 assert len(now['payments'])==15
 records={item['txid']:item for item in now['records']}
 orders=[]
 for n in (1,2):
  items={r['step']:r for r in events['transactions'] if r['round']==n}
  label='honest' if n==1 else 'fraud'
  review=records[items[label]['txid']]
  listing=records[items['catalog']['txid']]
  contents=listing['content']
  verified=rpc('gettxout',items['pay']['txid'],0,False)
  order=review['details']
  assert verified['confirmations']>0 and order['amount']==contents['price']==900001
  assert review['author']==contents['buyer']==order['buyer']
  assert listing['author']==order['subject']==order['seller']
  assert order['payment_txid']==items['pay']['txid']
  assert order['data_hash']==contents['hash']==hashlib.sha256((chain.parent/f'synthetic-{n}.bin').read_bytes()).hexdigest()
  assert order['promise_txid']==items['promise']['txid'] and order['paid_txid']==items['paid']['txid']
  assert ('delivery_txid' in order)==(n==1)
  assert fresh.source(order['seller'],items['pay']['txid'],0)['value']==900001
  orders.append(dict(number=n,txid=order['payment_txid'],rating_type=label,review=review['txid'],data_sha256=contents['hash'],seller_received=order['amount'],confirmations=verified['confirmations'],delivery_confirmed='delivery_txid' in order))
 result.update(orders=orders,matched=True,other_node_restart=True,logical_sha256=hashlib.sha256(canonical(now)).hexdigest(),tables={t:len(now[t]) for t in ('records','blocks','payments','participants','rejected')})
assert not (e/'replay.json').exists()
(e/'replay.json').write_text(json.dumps(result,indent=2)+'\n')
print(chain.parent.name, result['height'],result['matched'],result['tables'],result['logical_sha256'])
PY
```

每轮生成新身份和随机密钥，交易号、区块摘要、密文和计时随之变化。只在同一轮内比较原索引与重建结果。独立跨机验收、真实矿机和生产负载没有数据。
