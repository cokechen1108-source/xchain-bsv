# 买家钱包第三轮操作说明

**私链未验收，禁止合并。资金、钥匙、签字、脚本、恢复和创世身份均需独立专家审查。** 只允许隔离环境、全新浏览器资料与测试币。封闭网实机结果为「没有数据」。下面的模拟验证无法证明封闭网身份。

## 从备份恢复

1. 保存原设备和浏览器资料。签字后更新加密备份，把本次独立回执和密码分开放好。未保存双方退款单前，不要广播锁款，卖家失联可能导致资金卡住。旧版下载文件可能包含锁款原文，不要外传。
2. 每笔退款单验签并保存后，立即另存整笔订单包和完整退款单。所有退款单保存后，从原设备重新导出完整备份和对应回执。只保留一个可签字副本。
3. 新设备恢复后先只读。手工对照独立保存的最新序号、全部 64 位历史指纹，再启用签字。一次导出只能配自己的回执。备份与回执一起回退仍可能无法识别，不能确认最新时保持只读。
4. 每次签字、冻结或切换退款状态后，保存新的加密备份，另存当次独立回执，旧备份作废。中断时也能备份。本人加密备份包含未封存的锁款原文，严禁把它交给对方或网页。核验并保存双方完整退款单后，才能另行导出订单包。恢复后先只读，核对回执、完整历史并停用旧机后再启用。缺原文的旧订单可另补已核验原包，缺件范围继续受限。详见[备份和换机](../../round6/backup.md)与[中断核账](../../review2/buyer/README.md)。
5. 通过「查看已签记录」取回其他已封存、原来源仍未花费的完整订单包。若锁款已确认且共同输出仍可用，则选择「完整退款单」。只使用原单，不能重签。恢复副本启用后不要再在旧副本签字。

## 报价与暂停线

锁款前的确认页显示卖家可签的累计净额、有找零范围、无找零全额及间隙。共同锁款 10,000,000、每千字节费率 1,000 时，有找零范围为 10 到 9,992,365，无找零全额为 9,992,421，中间 55 个金额不可签。手续费仍按原费率计算，每个非零输出至少 10。钱包提示最接近的可签金额，由买家自行决定。已有付款时，新累计净额还须高于前次。

预计高度、余量和暂停线由买家核对。余量默认 6，暂停线默认 30，仍可配置。最早可退款块为预计高度加余量再加 37，签字后固定。以预计下一块为 H，满 6 次确认在 H+5。这时距离退款须至少达到暂停线且大于 6。否则停止一起签、保存退款和提交锁款。锁款已发出但实际进块迟到时，暂停新交付与累计付款，继续跟踪原锁款，保留原退款单。**提前发出不等于保证到账。**

退款请求顶层带本单 `pause`，卖家记入订单。重复请求不得改变，旧请求缺失按 30。旧钱包已记录的暂停线在取回请求时随单导出。暂停线是双方核对的订单参数，不写入链上交易。请通过可信渠道核对，不能凭签字证明传递中没有被改动。

## 选网

快测默认使用 `xchain-pq-fast-v4`。封闭网 `xchain-pq-v4` 必须按[现场手册](../../round3/field/README.md)另行核实创世证明，不能信任单个节点自报的哈希。无证明时不要运行下列封闭网操作。两版扩展均在构建时固定网络和创世指纹。缺少、格式错误、全零、超过封闭网目标或与压测配置混用均拒绝。构建检查不能代替独立核实证明。

在仓库根目录，先把已核实的封闭网指纹设为环境变量。用全新目录和浏览器资料，核对钱包页顶端完整指纹。禁止把快测钱包用于封闭网，也不要跨网使用交易包、目录及备份。只读代理必须使用同一身份配置，并由现场专用低权限账号运行。下例中的 DATA 为专用节点数据目录的绝对路径，PORT 为本机管理端口，EXT_ID 为加载的扩展编号。

```sh
set -eu
umask 077
unset XCHAIN_BENCH8336
: "${XCHAIN_FIELD_GENESIS:?必须先独立核实创世证明}"
export XCHAIN_FIELD_GENESIS
for v in m2 m4; do
  node "xchain/$v/wallet/build.mjs" "$NODE_MODULES" "$LAB/$v-closed" --network xchain-pq-v4
done
python3 -B - "$DATA" "$PORT" "$EXT_ID" <<'PY'
import signal, sys
from pathlib import Path
from xchain.m2 import sdk
from xchain.pr1.wallet.guard import guard
from xchain.review1.orders.network import check_domain
from xchain.round3.field.common import loopback
check_domain('xchain-pq-v4')
rpc = loopback(Path(sys.argv[1]), int(sys.argv[2]), sdk.network, sdk.genesis)
with guard(rpc, sys.argv[3], network='xchain-pq-v4'):
    signal.pause()
PY
```

切回快测前须停止代理，取消两个环境变量，重新选择快测扩展和它的独立目录。网页不能指定节点或创世身份。订单也可从[现有网页接口](../../review1/wallet/web-orders.md)发起。卖家和提交工具见[共签流程](../../review1/wallet/README.md)。

## 离线复验

使用 Node 22、已安装的 M2 依赖、Python 3.9 以上、Playwright、Chrome for Testing、cryptography、OpenSSL 及本机快测节点。设置 NODE_MODULES、CHROME、DAEMON、XCHAIN_DEPS、SCRATCH 的绝对路径。在仓库根目录运行。只读代理独占 127.0.0.1 的 39568 端口，各浏览器测试须串行。旧版兼容、浏览器回归和跨页备份按[第二轮复验](../../review2/buyer/README.md)另开目录执行。下列模拟指纹只用于内存测试，不能启动封闭网节点。

```sh
set -eu
umask 077
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export NODE_PATH="$NODE_MODULES" NODE_MODULES CHROME DAEMON XCHAIN_DEPS
export LAB="$(mktemp -d "$SCRATCH/buyer3-XXXXXXXX")"
export TMPDIR="$LAB/tmp" E="$LAB/evidence"
mkdir "$TMPDIR" "$E"
python3 -B -m xchain.review3.wallet.network > "$E/network.json"
python3 -B -m xchain.review3.wallet.quotes > "$E/quotes.json"
python3 -B xchain/m2/sdk/check_interop.py --scratch "$LAB/sdk" > "$E/interop.json"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/review1/wallet/faults.mjs --bundle \
  --format=esm --platform=node --log-level=error --outfile="$LAB/faults.mjs"
node "$LAB/faults.mjs" > "$E/faults.mjs.json"
for v in m2 m4; do
  export VARIANT="$v"
  node "xchain/$v/wallet/build.mjs" "$NODE_MODULES" "$LAB/$v"
  python3 -B -m xchain.review3.wallet.browser > "$E/$v-fast-check.json"
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" node "xchain/$v/wallet/build.mjs" \
    "$NODE_MODULES" "$LAB/$v-field" --network xchain-pq-v4
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 2)" node "xchain/$v/wallet/build.mjs" \
    "$NODE_MODULES" "$LAB/$v-other" --network xchain-pq-v4
  XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" python3 -B -m xchain.review3.wallet.browser \
    > "$E/$v-field-check.json"
done
```

快测从高度 508 到 522 逐块核对浏览器签字和保存。放行时实际提交并于第六次确认签累计付款，拒绝时检查无新增签署。另将一笔已提交锁款延至 517 入块，检查原退款在 551 确认。模拟封闭网用真实扩展和实际签字，仅节点响应与提交由内存模拟。报价复验比较两端的实际签单和费用。所有输出只记录公开测试编号、摘要和断言结果，不分发原文、口令、浏览器资料、节点目录或备份。
