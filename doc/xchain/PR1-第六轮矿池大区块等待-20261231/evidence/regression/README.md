# 第六轮 · 原有矿池、现场、启动及钱包转发回归

**私链未验收，禁止合并。** 涉及资金、钥匙、签字、脚本、防拥堵上限及创世身份的内容均需独立专家审查。本组只用本机回环、临时测试身份和测试币。真实封闭网、真实矿机、生产通道、跨机及满 1G 区块均没有数据。模拟指纹仅用于原有纯模拟用例，未用于启动封闭网。未调用独立旧钱包仓库。

## 实测记录

[9 次命令退出记录](exit.jsonl)均为 0。代码版本见[两处源文件指纹](sources.sha256)。沿用第五轮 macOS 节点，SHA-256 为 `6d01042f882538bcc97aa8a713d6037c2af1cf51cb8be8d7909651b27db9ca6e`。

| 记录 | 结果 |
| --- | --- |
| [快测](fast-limits.txt)、[压测](load-limits.txt)、[封闭模拟](field-limits.txt) | 原有矿池大小检查各 5 项全部通过。 |
| [现场及启动](field-ops.txt) | 55 项通过。含模拟矿机、启动门槛、凭据文件和专用账号、时间、创世指纹、日志、查账与备份检查。 |
| [起链时间窗口](pool-window.jsonl) | 7 组模拟样本均按原规则放行或拒绝。 |
| [快测三节点](check-pool-0.jsonl)、[压测三节点](check-pool-1.jsonl) | 三节点均只有本机对端，连接数 1、2、1。模拟矿工正常取任务、提交并拒绝错误请求，未成熟奖励不可用，500 次确认后收录支付，核对轻验证、重组与重启高度 507。 |
| [转发配置](channel.txt) | 1 项含 6 种账号与来源组合，按预期仅允许指定目标。只做本地配置求值，未启动远程登录服务。 |
| [钱包转发演练](gateway.jsonl) | 快测节点、查账代理及网关仅监听本机回环，节点无对端。测试交易入池后收录于 505 高度，看到 1 次确认。未授权、参数无效、管理及超量请求按预期被拒。节点退出码为 0，四个端口均关闭。 |

**首次情况。** 正式测试 9 次调用首次均通过。两组矿池节点各输出一次自动把外连数从 8 调低至 0 的提示，未影响本机拓扑和断言。准备阶段只读搜索因短暂遗漏检索工具路径未运行，补齐路径后复查成功。

**复验。** 原有用例无失败重跑。收尾核对两份源码指纹未变，相关程序已退出，临时区无残留进程号文件或凭据文件。单测只保留用例名及汇总，矿池保留结构化事件，网关保留汇总事件。逐条请求、交互输出及模拟身份材料不列入证据。

## 复测命令

在当前链仓库根目录，使用已核对指纹的本机程序 `DAEMON`、本地依赖前缀 `XCHAIN_DEPS` 和独立全新、权限 0700 的绝对目录 `LAB`。本机快测演练端口 39672、39673、39568 和 39772 应事先空闲。不得复用正式节点或钱包。测试平台为 macOS，Python 3.9.6。返回值和证据按上表核对。

```sh
set -eu
umask 077
unset XCHAIN_BENCH8336 XCHAIN_FIELD_GENESIS PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1 PATH="$XCHAIN_DEPS/bin:$PATH" TMPDIR="$LAB/tmp"
mkdir "$TMPDIR"
mock_hash="$(printf '%064d' 1)"
python3 -B -m unittest -v xchain.review5.pool.test_limits
XCHAIN_BENCH8336=1 python3 -B -m unittest -v xchain.review5.pool.test_limits
XCHAIN_FIELD_GENESIS="$mock_hash" python3 -B -m unittest -v xchain.review5.pool.test_limits
XCHAIN_FIELD_GENESIS="$mock_hash" python3 -B -m unittest -v xchain.review1.ops.test_start xchain.round3.test_genesis xchain.round4.field_tests xchain.round5.clock_tests xchain.round5.identity_tests xchain.round6.time_tests xchain.round3.field.test_field xchain.review3.ops.test_field
XCHAIN_FIELD_GENESIS="$mock_hash" python3 -B -m xchain.round6.pool_window
python3 -B -m xchain.review1.ops.test_channel
for bench in 0 1; do
  XCHAIN_BENCH8336="$bench" python3 -B xchain/m2/mining/check_pool.py --daemon "$DAEMON" --scratch "$LAB"
done
python3 -B -m xchain.review1.ops.exercise --daemon "$DAEMON" --scratch "$LAB"
```
