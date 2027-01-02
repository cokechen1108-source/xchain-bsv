# 第六轮交易版本、地址与旧交易核验

私链未验收，禁止合并。资金、签名、交易可塑性和脚本需独立专家审查。仅用于隔离测试。

## 先确认，再签字

共签一方可以在父交易尚未确认时重签自己的部分。签名带随机数，交易内容和收款人可以相同，但交易号会不同。Chronicle 对版本大于 1 的普通脚本采用较宽的防篡改检查。使用版本 1 不能消除重签导致的交易号变化。应以本机可信节点的主链为准，等父交易上链且达到业务要求的确认数，再签依赖它的子交易或按交易号做不可逆交付。入池回执和待广播原文都不算确认。

| 生成位置 | 第五轮 → 本轮 | 范围 |
|---|---|---|
| [M1 signed_tx](../m1/accept.py) | 2 → 1 | 隔离节点测试、签名授权、验签预算、压测等调用此独立编码器 |
| [M2 Python](../m2/sdk/sdk.py) 的 _tx 和 [JS](../m2/sdk/sdk.mjs) 的 tx | 2 → 1 | SDK、扩展和现场钱包的直付、共同锁定、放款、平分，R8 支付及测试工具 |
| [M3 Python](../m3/sdk.py) 的 _format 和 [JS](../m3/sdk.mjs) 的 layout | 2 → 1 | XCAI 记录及信用、R8 记录。信封仍为原六字段，信封版本与交易版本各自独立 |
| [创世构造](../round3/genesis.py)、[节点测试奖励](../m1/accept.py)、[矿池奖励](../m2/mining/stratum.py) | 1 → 1 | 未改奖励交易版本 |

原签字的版本 2 交易仍可确认。断线取回只读原文，绝不转换交易版本、调整输出、重新签字或重做付款。恢复旧地址时仅在已认证历史记录和旧交易原文核对路径读取原前缀，核对原收款锁和费用，签字摘要按原版本验证。解析新付款和共签请求不允许旧开头，也不接受旧份额拼入新版本。不同节点软件的旧链数据是否可延续另依网络标识决定。

## 应用流程核对

- [钱包输入检查](../pr1/wallet/journal.mjs)查询来源确认数。[R8](../m4/r8/session.py) 通过索引的 source 读取已确认来源，提交后等待两端区块一致再更新记录。现场钱包只花核对成熟度后的奖励。
- [M3 Python](../m3/sdk.py) 和 [JS](../m3/sdk.mjs) 的 publish 查询包含交易池的未花费输出并核对金额和脚本，但未自行检查确认数。直接传入交易池中的来源，存在签出依赖未确认父交易的子交易的可能。业务引用 ref 或正文里的交易号也需要调用方另行检查。M2 离线签字接口、M3 离线构造接口本身不能确认链上状态。本轮按约定只列出，不改变既有流程。
- 验签上限、交易依赖链和合成签字日志等隔离测试会使用人造输入或事先构造依赖交易。这些夹具不用于业务交付。

## 三个网络

| 网络 | 单签 | 共同签字 |
|---|---|---|
| xchain-pq-v4 | `xccl1:` | `xccl2:` |
| xchain-pq-fast-v4 | `xcft1:` | `xcft2:` |
| xchain-pq-load-v4 | `xcld1:` | `xcld2:` |

Python 按进程选定网络，JS 扩展仍固定快测网，不能由页面切换。矿池只允许本网络单签地址。旧的 `xcpq1:`、`xcpq2:` 不再用于付款。不要自行换开头，应向收款人重新核对。旧曲线前缀未改，xChain 抗量子付款、钱包和矿池不使用旧曲线地址。前缀参与地址校验码计算，不进入锁定脚本。前缀不能替代网络名、创世指纹和签名域校验。

## 本地复验

只用已备好的离线依赖、临时钱包与同机回环节点。在仓库根目录设置 NODE_MODULES、XCHAIN_DEPS、DAEMON 和独立临时目录 LAB 后执行。[同网历史格式复验](../round7/legacy.md)先将临时旧生成器指向 v4，再签合成样本。真实旧网签名另做拒绝测试，不能拿到新网使用。地址测试在矿池检查完地址时截停，没有开放服务或启动真实封闭链。

```bash
set -eu
unset XCHAIN_FIELD_GENESIS XCHAIN_BENCH8336
export NODE_PATH="$NODE_MODULES"
python3 -B -m xchain.round6.sdk_networks
python3 -B -m xchain.round7.legacy versions --daemon "$DAEMON" --scratch "$LAB"
python3 -B xchain/m2/tests/sdk_node.py --daemon "$DAEMON" --scratch "$LAB"
python3 -B xchain/m2/sdk/check_interop.py --scratch "$LAB"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/m3/tests/test_js.mjs --bundle --platform=node --format=esm --outfile="$LAB/m3.mjs"
node "$LAB/m3.mjs"
"$NODE_MODULES/esbuild/bin/esbuild" xchain/round3/r8/test_recovery.mjs --bundle --platform=node --format=esm --outfile="$LAB/r8.mjs"
node "$LAB/r8.mjs"
```
