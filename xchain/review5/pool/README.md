# 第五轮矿池大小检查与复测

**私链未验收，禁止合并。** 资金、钥匙、签字、脚本、防拥堵上限和创世身份需独立专家审查。

## 生成任务时检查什么

[原版模板](../../../src/rpc/mining.cpp)的 `sizelimit` 来自网络默认值。私链按[网络参数](../../../src/chainparams.cpp)和[策略常量](../../../src/policy/policy.h)填写 128,000,000 字节。只改启动配置，旧矿池仍会按该值拒绝大任务。

[本地矿池](../../m2/mining/stratum.py)每次构造有效候选任务都通过原节点连接调用 [`getinfo`](../../../src/rpc/misc.cpp)。使用本次读取的两个上限，按[组装器](../../../src/mining/assembler.cpp)的余量规则取 `min(maxblocksize - 1000, maxminedblocksize)`。两个值都是 1,000,000,000 时检查边界为 999,999,000 字节。若打包上限更小，则受打包值约束。只对接收上限扣一次，不重复扣减。边界检查包含区块头、交易数量编码、完整奖励交易和全部候选交易。临界值可通过，超过一个字节就停止。节点选择的交易可能更少，不能由配置推断实际填充能力。

读取失败或返回值不合法就不生成新任务，不退回模板默认值。仍核对交易编号、前序依赖、目标、奖励和费用。原版返回值、组装器、验签限制、任务时效和对外接口均未改。现场入口继续使用原有本机回环连接和同一矿池类，未增加任何可供矿工调用的管理接口。覆盖的模拟场景用合成指纹，不启动真实封闭网。真实封闭网和真矿机结果没有数据。

## 命令

从当前仓库根目录运行。准备本机已有 OpenSSL 依赖前缀 `XCHAIN_DEPS`、已核验的快测程序 `DAEMON` 和仅当前用户可读写的空临时目录 `LAB`，均使用绝对路径。不得借用正式节点和钱包。不要关闭 Python 断言。

```sh
set -eu
umask 077
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS PYTHONOPTIMIZE
export PATH="$XCHAIN_DEPS/bin:$PATH" TMPDIR="$LAB/tmp"
mkdir "$TMPDIR"
for mode in fast load field; do
  (
    case "$mode" in
      load) export XCHAIN_BENCH8336=1 ;;
      field) export XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)" ;;
    esac
    python3 -B -m unittest -v xchain.review5.pool.test_limits
  )
done
(
  # 合成指纹仅用于模拟。子进程内没有真实封闭网节点。
  export XCHAIN_FIELD_GENESIS="$(printf '%064d' 1)"
  python3 -B -m unittest -v xchain.review1.ops.test_start xchain.round3.test_genesis xchain.round4.field_tests xchain.round5.clock_tests xchain.round5.identity_tests xchain.round6.time_tests xchain.round3.field.test_field xchain.review3.ops.test_field
  python3 -B -m xchain.round6.pool_window
)
for bench in 0 1; do
  XCHAIN_BENCH8336="$bench" python3 -B xchain/m2/mining/check_pool.py --daemon "$DAEMON" --scratch "$LAB"
done
```

新增单元测试使用微型合成交易和模拟节点返回，核对默认值偏小、偏大、配置缺失、返回异常、两种上限各自触边及交易数量编码从 1 字节变为 3 字节。现场和启动回归包括模拟矿机、本机口令与权限、对时、创世检查和原有首块时间窗口。旧现场模拟应答仅补上本机实际限额的两个字段。

`check_pool.py` 使用本机三节点、软件矿池和模拟矿工，覆盖任务授权、提交拒绝、奖励成熟、交易收录和分叉后的重新确认。大区块组装、传播和节点资源另由第五轮大区块验收记录，不能将小样测试视作满 1G 实测。
